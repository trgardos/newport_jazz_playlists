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
| 3. Resolve 51 acts, review match report | next |
| 4. MusicKit JS user-token capture | not started |
| 5. Playlist creation | not started |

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

uv run pytest
```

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
