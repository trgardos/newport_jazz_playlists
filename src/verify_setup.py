"""Step 2 smoke test: prove the developer token works against the live catalog.

Checks, in order:
  1. credentials load
  2. token mints and signs
  3. catalog search returns results        (the resolution primitive, step 3)
  4. views=top-songs returns ranked songs  (the ranking primitive, the whole design)

Check 4 is the one that matters. The entire project rests on the assumption
that Apple will hand us a popularity-ordered song list for a developer token,
so it's worth confirming against a real artist before building anything on it.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from apple import catalog as catalog_mod  # noqa: E402
from apple.devtoken import load_or_mint, seconds_remaining  # noqa: E402
from config import ConfigError, load_credentials  # noqa: E402

PROBE_ARTIST = "Herbie Hancock"  # unambiguous, deep catalog, on the 2026 lineup


def say(msg: str = "") -> None:
    # Unbuffered: otherwise a failure on stderr prints before the step it failed on.
    print(msg, flush=True)


def fail(msg: str) -> int:
    sys.stdout.flush()
    print(f"\n   FAILED\n\n{msg}\n", file=sys.stderr, flush=True)
    return 1


def main() -> int:
    say("1. loading credentials ...")
    try:
        creds = load_credentials()
    except ConfigError as e:
        return fail(str(e))
    say(f"   team {creds.team_id}  key {creds.key_id}")
    say(f"   private key {creds.private_key_path.name}")

    say("\n2. minting developer token ...")
    try:
        token = load_or_mint(creds)
    except ConfigError as e:
        return fail(str(e))
    days = seconds_remaining(token) / 86400
    say(f"   ok — {len(token)} chars, valid {days:.0f} more days")

    with catalog_mod.Catalog(token) as cat:
        say(f"\n3. catalog search for {PROBE_ARTIST!r} ...")
        try:
            artists = cat.search_artists(PROBE_ARTIST, limit=3)
        except catalog_mod.CatalogError as e:
            return fail(str(e))

        if not artists:
            return fail("search returned no artists")
        for a in artists:
            say(f"   {a.id:<12} {a.name:<24} {', '.join(a.genres[:2])}")

        top = artists[0]
        say(f"\n4. top-songs for {top.name} (id {top.id}) ...")
        try:
            songs = cat.top_songs(top.id)
        except catalog_mod.CatalogError as e:
            return fail(str(e))

        if not songs:
            return fail(
                "views=top-songs returned an empty list.\n"
                "This would invalidate the core assumption in DESIGN.md §2."
            )

        say(f"   ok — {len(songs)} songs returned, in Apple's popularity order:")
        for i, s in enumerate(songs[:5], 1):
            say(f"     {i}. {s.name}  ({s.album_name})")

    say("\n✓ all checks passed — catalog reads work, ranking data is available")
    say("  next: step 3, resolve all 51 acts and review the match report")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
