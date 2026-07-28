# Newport Jazz 2026 → Apple Music playlist

Builds a playlist of the *N* most popular songs by each act on the
[2026 Newport Jazz Festival lineup](https://newportjazz.org/lineup).

See [DESIGN.md](DESIGN.md) for why Apple Music (short version: as of March 2026
Spotify no longer exposes song popularity at all, so "most popular" isn't
computable there).

## Status

| Step | State |
|---|---|
| 1. Lineup scrape + curated roster | ✅ done |
| 2. Developer token + catalog access | ⏳ code done, needs your MusicKit key |
| 3. Resolve 51 acts, review match report | ⏳ code done, needs your MusicKit key |
| 4. MusicKit JS user-token capture | not started |
| 5. Playlist creation | not started |

**Nothing writes a playlist yet.** Steps 1–3 resolve the lineup and choose songs;
steps 4–5 are what actually create it in your library.

## Setup

Requires an active Apple Developer Program membership.

### 1. Create a MusicKit identifier and key

In the [Apple Developer portal](https://developer.apple.com/account):

1. **Certificates, Identifiers & Profiles → Identifiers → +** → choose **Media IDs**.
   Give it a description and a reverse-DNS identifier (e.g. `media.com.yourname.newportjazz`).
2. **Keys → +** → name it, tick **MusicKit**, then **Configure** and select the
   Media ID from step 1.
3. **Download the `.p8`.** Apple allows exactly one download. If you lose it you
   must revoke the key and start over.
4. Note the **Key ID** (next to the key name) and your **Team ID**
   (Account → Membership details).

### 2. Configure

```bash
cp .env.example .env
$EDITOR .env          # fill in TEAM_ID, KEY_ID, and the path to the .p8
```

Keep the `.p8` outside the repo, or rely on `.gitignore` — `*.p8` and `.env`
are both ignored.

### 3. Verify

```bash
uv run python src/verify_setup.py
```

This mints a developer token and makes two live catalog calls. Check 4 is the
important one: it confirms `views=top-songs` actually returns a ranked song
list, which is the assumption the whole design rests on.

## Usage

```bash
# Has the lineup changed since a human last read the poster?
uv run python src/scrape.py

# Resolve every act and pick its top N songs (default 5)
uv run python src/resolve.py -n 5
uv run python src/resolve.py --only celeste     # debug one act

uv run pytest
```

`resolve.py` writes two files to `.cache/`:

- **`match_report.md`** — read this. Acts are sorted worst-first, so the entries
  needing a human decision are at the top.
- **`selection.json`** — the chosen songs, which step 5 will turn into a playlist.

To fix a bad match, put the correct artist ID in `artists.yaml` as `apple_id:`
and re-run. Pinned acts skip search entirely.

### Reading the match report

`ambiguous` is the flag that matters. Several acts on this lineup have names that
match multiple catalog artists *exactly* — `Celeste`, `Gena`, `SML`, `Concurrence`,
`Olive Jones` — so a perfect score is not evidence of a correct match. `Nate Smith`
is the sharpest case: the festival's drummer competes with a much more popular
country artist of the same name. Those all surface for review rather than being
silently resolved.

## Layout

```
artists.yaml           curated roster — SOURCE OF TRUTH for artist names
src/scrape.py          lineup drift detector (does NOT read names; see below)
src/config.py          credential loading
src/apple/devtoken.py  ES256 developer token minting + caching
src/apple/catalog.py   catalog search and top-songs
src/verify_setup.py    step 2 smoke test
```

## Why `artists.yaml` is hand-maintained

newportjazz.org publishes its lineup as **JPEG images with empty alt text**.
No billed artist name appears as text anywhere in the page HTML —
`grep -c "Herbie Hancock"` on it returns 0.

The names in `artists.yaml` were transcribed from the official by-days poster.
`scrape.py` deliberately does not attempt to recover them; it tracks the one
thing the page does expose reliably (one `lineup-<slug>.jpg` per act, plus an
outbound link) and tells you when that set changes, so a human can go re-read
the poster.

Inferring names from the artist links is tempting and wrong. Saturday's
headline act links to `kamasiwashington.com` but is billed
*"Sonny Miles on a Trane" feat. Kamasi Washington & Chief Adjuah* — a tribute
set with no Apple Music entity of its own. Several other acts have the same
problem, which is what the `resolve:` and `fallback:` fields exist to handle.
