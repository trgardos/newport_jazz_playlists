"""Step 3: resolve every act to Apple Music artists and pick their top songs.

Produces two artifacts:

  .cache/selection.json   machine-readable, feeds playlist creation (step 5)
  .cache/match_report.md  human-readable, sorted worst-first for review

The report is the point. Roughly a dozen acts on this lineup cannot be resolved
by search alone with any confidence, so the deliverable is a short review queue
rather than a silent 255-song playlist that quietly contains the wrong Celeste.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml  # noqa: E402

from apple.catalog import Catalog, CatalogError, Song  # noqa: E402
from apple.devtoken import load_or_mint  # noqa: E402
from config import CACHE_DIR, REPO_ROOT, ConfigError, load_credentials  # noqa: E402
from matching import best_match, confidence, normalize  # noqa: E402

ROSTER = REPO_ROOT / "artists.yaml"
DEFAULT_N = 5
SEARCH_LIMIT = 5

# Worst first: this is a review queue, not a summary.
REVIEW_ORDER = {"none": 0, "ambiguous": 1, "low": 2, "medium": 3, "high": 4, "pinned": 5}


@dataclass
class ResolvedArtist:
    query: str
    source: str  # pinned | resolve | fallback
    artist_id: str | None = None
    artist_name: str | None = None
    genres: list[str] = field(default_factory=list)
    score: float = 0.0
    confidence: str = "none"
    runners_up: list[str] = field(default_factory=list)


@dataclass
class ActResult:
    slug: str
    name: str
    day: str
    artists: list[ResolvedArtist] = field(default_factory=list)
    songs: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def worst_confidence(self) -> str:
        if not self.artists:
            return "none"
        return min((a.confidence for a in self.artists), key=lambda c: REVIEW_ORDER[c])

    @property
    def needs_review(self) -> bool:
        return REVIEW_ORDER[self.worst_confidence] <= REVIEW_ORDER["low"] or not self.songs


def queries_for(act: dict) -> list[str]:
    """Names to search. `resolve` overrides the billed name for collective acts."""
    return list(act.get("resolve") or [act["name"]])


def resolve_artist(cat: Catalog, query: str, source: str) -> ResolvedArtist:
    try:
        candidates = cat.search_artists(query, limit=SEARCH_LIMIT)
    except CatalogError as e:
        return ResolvedArtist(query=query, source=source, confidence="none",
                              runners_up=[f"search failed: {e}"])

    match = best_match(query, candidates)
    if not match.plausible:
        return ResolvedArtist(
            query=query,
            source=source,
            score=match.score,
            confidence="none",
            runners_up=[f"{c.name} ({c.score:.2f})" for c in match.runners_up],
        )

    return ResolvedArtist(
        query=query,
        source=source,
        artist_id=match.best.id,
        artist_name=match.best.name,
        genres=list(match.best.genres),
        score=match.score,
        confidence=confidence(match),
        runners_up=[f"{c.name} ({c.score:.2f})" for c in match.runners_up],
    )


def resolve_act(cat: Catalog, act: dict) -> ActResult:
    result = ActResult(slug=act["slug"], name=act["name"], day=act["day"])

    if act.get("apple_id"):
        try:
            artist = cat.get_artist(str(act["apple_id"]))
            result.artists.append(
                ResolvedArtist(
                    query=act["name"],
                    source="pinned",
                    artist_id=artist.id,
                    artist_name=artist.name,
                    genres=list(artist.genres),
                    score=1.0,
                    confidence="pinned",
                )
            )
            return result
        except CatalogError as e:
            result.notes.append(f"pinned apple_id failed ({e}); fell back to search")

    for query in queries_for(act):
        result.artists.append(resolve_artist(cat, query, "resolve"))

    # Only reach for fallbacks if every primary query came up empty. A supergroup
    # that isn't in the catalog should degrade to its members, not to nothing.
    if not any(a.artist_id for a in result.artists) and act.get("fallback"):
        result.notes.append("primary names unresolved; used fallback")
        result.artists = [resolve_artist(cat, q, "fallback") for q in act["fallback"]]

    return result


def _dedupe_key(song: Song) -> str:
    # ISRC is the reliable identity; fall back to name+artist when absent.
    return song.isrc or f"{normalize(song.name)}|{normalize(song.artist_name)}"


def select_songs(cat: Catalog, act: ActResult, n: int, seen: set[str]) -> None:
    """Fill `act.songs` with up to n songs, round-robin across resolved artists.

    n is per *act*, not per resolved artist, so a duo billing doesn't get double
    the playlist real estate of a solo act.
    """
    pools: list[list[Song]] = []
    for resolved in act.artists:
        if not resolved.artist_id:
            continue
        try:
            pools.append(cat.top_songs(resolved.artist_id))
        except CatalogError as e:
            act.notes.append(f"top-songs failed for {resolved.artist_name}: {e}")

    if not pools:
        act.notes.append("no songs — artist unresolved")
        return

    picked: list[Song] = []
    depth = 0
    while len(picked) < n and any(depth < len(p) for p in pools):
        for pool in pools:
            if len(picked) >= n or depth >= len(pool):
                continue
            song = pool[depth]
            key = _dedupe_key(song)
            if key in seen:
                continue
            seen.add(key)
            picked.append(song)
        depth += 1

    if len(picked) < n:
        act.notes.append(f"only {len(picked)} of {n} songs available")

    act.songs = [
        {"id": s.id, "name": s.name, "artist": s.artist_name, "album": s.album_name,
         "isrc": s.isrc}
        for s in picked
    ]


def write_report(acts: list[ActResult], n: int, path: Path) -> None:
    review = sorted(
        (a for a in acts if a.needs_review),
        key=lambda a: REVIEW_ORDER[a.worst_confidence],
    )
    ok = [a for a in acts if not a.needs_review]
    total_songs = sum(len(a.songs) for a in acts)

    lines = [
        "# Artist match report",
        "",
        f"{len(acts)} acts · {total_songs} songs selected (target {n} per act) · "
        f"**{len(review)} need review**",
        "",
        "Pin a verified artist ID in `artists.yaml` as `apple_id:` to silence an entry.",
        "",
    ]

    if review:
        lines += ["## Needs review", "",
                  "| Act | Matched | Conf | Score | Songs | Other candidates |",
                  "|---|---|---|---|---|---|"]
        for a in review:
            for r in a.artists:
                lines.append(
                    f"| {a.name} | {r.artist_name or '—'} | {r.confidence} | "
                    f"{r.score:.2f} | {len(a.songs)} | "
                    f"{'; '.join(r.runners_up) or '—'} |"
                )
            for note in a.notes:
                lines.append(f"| ↳ *{note}* | | | | | |")
        lines.append("")

    if ok:
        lines += ["## Resolved", "", "| Act | Matched | Conf | Songs |", "|---|---|---|---|"]
        for a in ok:
            names = ", ".join(r.artist_name or "—" for r in a.artists)
            lines.append(f"| {a.name} | {names} | {a.worst_confidence} | {len(a.songs)} |")
        lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Resolve lineup acts to Apple Music songs")
    ap.add_argument("-n", "--songs-per-artist", type=int, default=DEFAULT_N)
    ap.add_argument("--storefront", default="us")
    ap.add_argument("--roster", type=Path, default=ROSTER)
    ap.add_argument("--out-dir", type=Path, default=CACHE_DIR)
    ap.add_argument("--only", help="resolve a single act by slug (for debugging)")
    args = ap.parse_args()

    try:
        token = load_or_mint(load_credentials())
    except ConfigError as e:
        print(f"{e}\n", file=sys.stderr)
        return 1

    roster = yaml.safe_load(args.roster.read_text(encoding="utf-8"))["artists"]
    if args.only:
        roster = [a for a in roster if a["slug"] == args.only]
        if not roster:
            print(f"no act with slug {args.only!r}", file=sys.stderr)
            return 1

    args.out_dir.mkdir(parents=True, exist_ok=True)
    acts: list[ActResult] = []
    seen: set[str] = set()

    with Catalog(token, storefront=args.storefront) as cat:
        for i, act in enumerate(roster, 1):
            result = resolve_act(cat, act)
            select_songs(cat, result, args.songs_per_artist, seen)
            acts.append(result)

            flag = " " if not result.needs_review else "!"
            matched = ", ".join(r.artist_name or "—" for r in result.artists)
            print(
                f"{flag} [{i:>2}/{len(roster)}] {result.name[:38]:<38} "
                f"-> {matched[:30]:<30} {len(result.songs)} songs",
                flush=True,
            )

    selection = args.out_dir / "selection.json"
    selection.write_text(
        json.dumps(
            {"songs_per_artist": args.songs_per_artist,
             "storefront": args.storefront,
             "acts": [asdict(a) for a in acts]},
            indent=2,
        ),
        encoding="utf-8",
    )

    report = args.out_dir / "match_report.md"
    write_report(acts, args.songs_per_artist, report)

    needs = sum(1 for a in acts if a.needs_review)
    total = sum(len(a.songs) for a in acts)
    print(f"\n{total} songs across {len(acts)} acts")
    print(f"wrote {selection.relative_to(REPO_ROOT)} and {report.relative_to(REPO_ROOT)}")
    if needs:
        print(f"\n! {needs} act(s) need review — see the report before creating a playlist")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
