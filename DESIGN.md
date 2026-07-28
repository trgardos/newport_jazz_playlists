# Newport Jazz 2026 → "Top N" Playlist Generator

**Status:** Design proposal, for review
**Date:** 2026-07-28

## 1. Question asked

> Programmatically build a playlist of the *N* most popular songs (N configurable, e.g. 5) for
> each artist on the 2026 Newport Jazz Festival lineup (https://newportjazz.org/lineup),
> ideally on Apple Music.

## 2. Answer

**Yes — and Apple Music is now the *right* platform for this, not a consolation prize.**

This is the opposite of the answer you'd have gotten a year ago. As of **March 9, 2026**, Spotify
removed both the `popularity` field and the `GET /artists/{id}/top-tracks` endpoint from
Developer-Mode integrations. Spotify's own migration guide says popularity "is no longer
available" and advises developers to "consider alternative sorting criteria or remove this
feature." **On Spotify today, "the N most popular songs by an artist" is not a computable
quantity** for a personal-scale app.

Apple Music still exposes exactly the primitive we need:

```
GET /v1/catalog/us/artists/{id}?views=top-songs
```

`top-songs` is a documented, allowed value of the `views` parameter on the catalog artist
endpoint (verified against Apple's machine-readable docs), and catalog reads require **only a
developer token** — no user authorization.

### The one real prerequisite

Apple Music API access requires an **active Apple Developer Program membership (~$99/year)** to
mint the MusicKit private key. There is no free tier. This is the single gating decision on this
project; see §7.

## 3. What the three moving parts actually cost us

| Step | Endpoint | Auth needed | Risk |
|---|---|---|---|
| Get the lineup | scrape `newportjazz.org/lineup` | none | **High** — see §4 |
| Resolve artist → Apple ID | `GET /v1/catalog/us/search?types=artists` | developer token | Medium — fuzzy matching |
| Rank songs | `GET /v1/catalog/us/artists/{id}?views=top-songs` | developer token | Low |
| Create playlist | `POST /v1/me/library/playlists` | **music user token** | Medium — browser step |

Only the last step needs the user token, and `POST /v1/me/library/playlists` accepts an optional
`tracks` relationship in the request body, so the playlist can be created and populated in a
single call.

## 4. The hard part is the scrape, not the API

I fetched and inspected the raw HTML. **The lineup is published as images.** Artist names are
baked into JPEG files; they exist nowhere as text:

```html
<a href="https://www.kamasiwashington.com/" target="_blank">
  <img src=".../lineup-sonnymilestrane.jpg" alt="" title="lineup-sonnymilestrane" />
</a>
```

Every `alt` attribute on the lineup is empty. `grep -c "Kamasi Washington"` on the page returns
**0**. The only machine-readable signals are:

1. the outbound `href` to the artist's own site (49 of 51 acts have one), and
2. the image filename slug (all 51).

Note in the example above that these two signals *disagree*: the link points at Kamasi
Washington, but the slug says `sonnymilestrane` — it's a Sonny/Miles/Trane tribute set. Neither
signal is the act's billed name.

> **Caveat on any automated read of this page:** a naive fetch-and-summarize of this URL will
> appear to return a clean artist list, but those names are *inferred from the URLs*, not read
> from the page. Spot-checking, that inference is wrong or imprecise for several acts
> (e.g. `tiafuller.com` → `lineup-fullersound`, `charliehunter.com` → `lineup-charlieella`,
> `samfribush.com` → `lineup-FonvillexFribush`). Treating that output as ground truth would
> silently seed the playlist with the wrong artists.

### Proposed handling: curated roster + scraper as drift detector

Rather than pretend the scrape is reliable, invert the relationship:

- **`artists.yaml` is the source of truth**, checked into the repo. One entry per act, with the
  billed name, an optional explicit Apple Music artist ID, and an optional `members` list for
  collective/tribute acts.
- **The scraper's job is to detect drift**, not to name artists. It extracts the set of
  `(href, image-slug)` pairs and fails loudly if that set no longer matches `artists.yaml` —
  which is exactly what you want when the festival adds or drops an act ("Artists & Schedule
  subject to change").
- **Seeding `artists.yaml` is a one-time manual pass.** ✅ *Done* — transcribed from the official
  by-days poster (`NJF2026-BYDAYS-1080x1350-2.jpg`), which carries all 51 acts with day
  groupings. 51 poster acts matched 51 scraped image slugs exactly.

Reading the poster confirmed the concern above: several billed names differ materially from what
the URLs implied — **"Sonny Miles on a Trane" feat. Kamasi Washington & Chief Adjuah** (not
"Kamasi Washington"), **Jonathan Batiste Trios**, **Flea and the Honora Band**, **John Scofield &
Dave Holland**, **Charlie Hunter & Ella Feingold**, **Tia Fuller feat. Shamie Fuller Royston –
"Fuller Sound"**, **Atomic Habitz feat. Marcus King, Chris Dave & MonoNeon**.

Ambiguous acts identified that will need a hand-written `apple_id` or a `resolve`/`fallback`
expansion (all now carry explicit fields in `artists.yaml`):

| Slug | Handling in `artists.yaml` |
|---|---|
| `sonnymilestrane` | tribute set, no catalog entity → `resolve: [Kamasi Washington, Chief Adjuah]` |
| `fullersound` | band name ≠ leader → `resolve: [Tia Fuller]` |
| `charlieella` | duo → `resolve: [Charlie Hunter, Ella Feingold]` |
| `scofieldholland` | duo, no link → `resolve: [John Scofield, Dave Holland]` |
| `atomichabitz` | new supergroup, may not exist in catalog → `fallback: [Marcus King, MonoNeon]` |
| `FonvillexFribush` | duo billing → `fallback: [Sam Fribush]` |
| `chiefadjuah` | back catalog sits under → `fallback: [Christian Scott aTunde Adjuah]` |
| `natesmith` | a country artist of the same name dominates search → needs `apple_id` pin |
| `gena`, `celeste`, `SML`, `Concurrence`, `olivejones` | single-word names, ambiguous → need `apple_id` pins |

For acts with no single catalog entity, `resolve: [Artist A, Artist B]` resolves each member
separately and interleaves their top songs. `fallback` is tried only when every `resolve` name
misses, so a missing supergroup degrades to its members rather than to nothing.

## 5. Architecture

```
newport_jazz_playlists/
├── artists.yaml              # curated roster (source of truth)
├── src/
│   ├── scrape.py             # lineup → (href, slug) set; drift check vs artists.yaml
│   ├── apple/
│   │   ├── devtoken.py       # ES256 JWT from .p8  (developer token)
│   │   ├── catalog.py        # search + top-songs
│   │   └── library.py        # create playlist
│   ├── auth_server.py        # one-shot localhost page for MusicKit JS user token
│   └── build.py              # orchestration
└── .env                      # TEAM_ID, KEY_ID, path to .p8  (gitignored)
```

**Language:** Python. No SDK needed — this is four HTTP calls; `httpx` + `PyJWT[crypto]` covers it.

### Developer token
ES256 JWT signed with the `.p8` private key. Claims: `iss` (Team ID), `iat`, `exp` (max 6 months),
plus `kid` (Key ID) in the header. Cacheable to disk; regenerate on expiry.

### Music user token — the browser step
Apple has no server-to-server OAuth equivalent. The user token can only be minted by MusicKit in
a browser (or a native Apple-platform app). Plan:

1. `build.py` starts a local HTTP server on `127.0.0.1:8888` and opens a browser.
2. The page loads MusicKit JS, calls `MusicKit.configure({developerToken})` then `music.authorize()`.
3. Apple's sign-in sheet appears; on success the page POSTs the token back to the local server.
4. Token is cached to `~/.newport_jazz/user_token` (it is long-lived; invalidated by password
   change). Subsequent runs skip the browser entirely.

This is a once-per-machine interaction, not once-per-run.

### Ranking and selection
`views=top-songs` returns songs already ordered by Apple's popularity ranking. Take the first
*N*. I could not confirm the bracketed per-view limit syntax (`limit[views:top-songs]=N`) in
Apple's published docs, so the implementation will **fetch the default view and slice to N
client-side** — correct regardless, and N is small (~5). If the bracketed form works empirically
we can adopt it as an optimization.

### Config
```yaml
songs_per_artist: 5           # the configurable N
storefront: us
playlist_name: "Newport Jazz 2026 — Top {n}"
group_by: none                # none | day  → one playlist, or one per festival day
```

Ordering within the playlist: grouped by artist, artists in lineup order. Dedupe by ISRC so a
song appearing under two acts isn't added twice.

## 6. Failure modes worth designing for

- **Artist not found in catalog.** Several acts here are genuinely small (Olive Jones, Concurrence,
  Gena). Fail *visibly*: emit a report of unresolved acts rather than silently shipping a short
  playlist.
- **Wrong artist matched.** Search for "Gena" or "Celeste" will return multiple hits. Mitigation:
  require a genre overlap or a manual `apple_artist_id` pin; log every match with its score so a
  human can audit the run.
- **Thin catalog.** An artist may have fewer than N songs. Take what exists; note it.
- **Rate limits.** ~51 artists × 2 calls is trivial; add a modest retry/backoff and be done.
- **Playlist write failure.** Apple notes "there may be a delay before a new resource appears in a
  user's library" — don't treat read-after-write absence as failure.

## 7. Decision needed before implementation

**Do you have (or want to buy) an Apple Developer Program membership?**

- **Yes →** build as designed above. Best result: real popularity ranking, playlist lands in
  Apple Music.
- **No →** the honest options degrade:
  - **Deezer** — free API registration, `GET /artist/{id}/top` still exists, OAuth supports
    playlist writes. Gets you a genuinely popularity-ranked playlist, on a service you may not use.
  - **Spotify** — free, but **cannot rank by popularity** post-March 2026. The best available
    proxy is a heuristic (e.g. songs from the artist's most recent or most-featured albums),
    which is not what you asked for. Dev Mode also requires the app owner to hold Spotify Premium
    and caps at 5 users / 1 client ID.
  - **Export-only** — resolve everything against the Apple catalog with a developer token you
    don't have… not possible. Alternative: produce a ranked M3U/CSV and import via a third-party
    transfer tool. Lowest fidelity, zero cost.

My recommendation: **Apple Music**, assuming the ~$99/yr is acceptable. It's the only option
that satisfies the actual requirement — *most popular* — on the service you actually want.

## 8. Proposed build order

1. ✅ **Done** — `scrape.py` + hand-seeded `artists.yaml` (51 acts, 26 tests passing).
   Drift detection verified against the live page and against simulated add/remove/relink.
2. ✅ **Code done** — `devtoken.py` (ES256 minting + caching), `catalog.py` (search, top-songs),
   `verify_setup.py` (live smoke test), 42 tests passing. Awaiting a MusicKit `.p8` to run
   against the live API; see README §Setup.
3. ✅ **Code done** — `matching.py` (scoring + ambiguity detection), `resolve.py` (orchestration,
   round-robin song selection, ISRC dedupe, review report). 84 tests passing; dry-run over the
   full 51-act roster with a stubbed catalog produces 250 songs, 0 duplicates, and a 7-act review
   queue. Awaiting a `.p8` to run live.
4. MusicKit JS auth page + local token capture. *(next, once step 2/3 verify live)*
5. Playlist creation; run end-to-end with N=5.

**Selection semantics settled in step 3:** *N is per act, not per resolved artist.* A duo billing
like *John Scofield & Dave Holland* round-robins across both members to N total, so it doesn't get
twice the playlist real estate of a solo act. Dedupe is global and keyed on ISRC — which matters
concretely here, since Chief Adjuah plays Friday under his own name and again Saturday inside the
*"Sonny Miles on a Trane"* tribute set.

**§7 resolved:** Apple Developer Program enrolled — building on Apple Music as designed, as a
local Python CLI (explicitly *not* an iOS app).

## References

- [Apple Music API — Get a Catalog Artist](https://developer.apple.com/documentation/applemusicapi/get-a-catalog-artist) (`views` allowed values incl. `top-songs`)
- [Apple Music API — Create a New Library Playlist](https://developer.apple.com/documentation/applemusicapi/create-a-new-library-playlist) (requires music user token; optional `tracks` relationship)
- [MusicKit](https://developer.apple.com/musickit)
- [Spotify Web API Changelog — February 2026](https://developer.spotify.com/documentation/web-api/references/changes/february-2026) (`popularity` removed from track and artist; search `limit` max 50→10)
- [Spotify — February 2026 Dev Mode Migration Guide](https://developer.spotify.com/documentation/web-api/tutorials/february-2026-migration-guide)
- [Spotify — Quota Modes](https://developer.spotify.com/documentation/web-api/concepts/quota-modes)
- [Newport Jazz 2026 Lineup](https://newportjazz.org/lineup)
