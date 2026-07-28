"""Detect drift between the published lineup and our curated roster.

This deliberately does NOT try to read artist names off the page. It can't:
newportjazz.org publishes the lineup as JPEGs with empty alt text, so no billed
name appears as text anywhere in the HTML. Names live in artists.yaml, where a
human put them after reading the poster.

What the page *does* expose reliably is one image per act (`lineup-<slug>.jpg`)
and, for most acts, an outbound link. Those two signals are enough to answer the
only question worth asking automatically: "has the lineup changed since a human
last looked at it?"

Exit codes: 0 in sync, 1 drift detected, 2 fetch failure.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

import yaml

LINEUP_URL = "https://newportjazz.org/lineup"
ROSTER = Path(__file__).resolve().parent.parent / "artists.yaml"

# WordPress appends a responsive-size suffix (-480x107) and dedup counters (-1)
# to uploaded filenames. Neither is part of the identity of the act.
_SIZE_SUFFIX = re.compile(r"-\d+x\d+$")
_DEDUP_SUFFIX = re.compile(r"-\d+$")

USER_AGENT = "newport-jazz-playlists/0.1 (+lineup drift check)"


@dataclass(frozen=True)
class ScrapedAct:
    slug: str
    url: str | None


class LineupParser(HTMLParser):
    """Collect `lineup-*` images and the <a> they're nested in, if any."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._href_stack: list[str | None] = []
        self.acts: dict[str, str | None] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "a":
            self._href_stack.append(a.get("href"))
        elif tag == "img":
            slug = _slug_from_src(a.get("src") or "")
            if slug is None:
                return
            href = self._href_stack[-1] if self._href_stack else None
            # First sighting wins, but let a later one supply a link the first lacked.
            if slug not in self.acts or (self.acts[slug] is None and href):
                self.acts[slug] = href

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._href_stack:
            self._href_stack.pop()


def _slug_from_src(src: str) -> str | None:
    """`.../uploads/lineup-corywong-1.jpg` -> `corywong`. None if not an act image."""
    stem = src.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    if not stem.startswith("lineup-"):
        return None
    stem = _SIZE_SUFFIX.sub("", stem[len("lineup-") :])
    return _DEDUP_SUFFIX.sub("", stem)


def _normalize_url(url: str | None) -> str | None:
    """Trailing-slash and scheme noise shouldn't read as a lineup change."""
    if not url:
        return None
    return re.sub(r"^https?://", "", url.strip()).rstrip("/").lower()


def fetch(source: str | None) -> str:
    if source:
        return Path(source).read_text(encoding="utf-8", errors="replace")
    req = urllib.request.Request(LINEUP_URL, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")


def scrape(html: str) -> list[ScrapedAct]:
    parser = LineupParser()
    parser.feed(html)
    return [ScrapedAct(slug, url) for slug, url in parser.acts.items()]


def load_roster(path: Path) -> list[dict]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data["artists"]


def diff(scraped: list[ScrapedAct], roster: list[dict]) -> dict:
    live = {a.slug: a.url for a in scraped}
    known = {a["slug"]: a for a in roster}

    added = sorted(set(live) - set(known))
    removed = sorted(set(known) - set(live))
    relinked = sorted(
        slug
        for slug in set(live) & set(known)
        if _normalize_url(live[slug]) != _normalize_url(known[slug].get("url"))
    )
    return {
        "scraped_count": len(live),
        "roster_count": len(known),
        "added": [{"slug": s, "url": live[s]} for s in added],
        "removed": [{"slug": s, "name": known[s]["name"]} for s in removed],
        "relinked": [
            {"slug": s, "was": known[s].get("url"), "now": live[s]} for s in relinked
        ],
    }


def report(d: dict) -> bool:
    """Print a human summary. Returns True if in sync."""
    clean = not (d["added"] or d["removed"] or d["relinked"])
    print(f"lineup page: {d['scraped_count']} acts    artists.yaml: {d['roster_count']} acts")

    if clean:
        print("\n✓ in sync — no lineup changes detected")
        return True

    if d["added"]:
        print(f"\n! {len(d['added'])} act(s) ADDED to the lineup:")
        for a in d["added"]:
            print(f"    {a['slug']:<28} {a['url'] or '(no link)'}")
        print("  -> read the poster for the billed name, then add to artists.yaml")

    if d["removed"]:
        print(f"\n! {len(d['removed'])} act(s) REMOVED from the lineup:")
        for a in d["removed"]:
            print(f"    {a['slug']:<28} {a['name']}")
        print("  -> drop from artists.yaml, or keep if you still want them in the playlist")

    if d["relinked"]:
        print(f"\n· {len(d['relinked'])} act(s) changed link:")
        for a in d["relinked"]:
            print(f"    {a['slug']:<28} {a['was'] or '(none)'} -> {a['now'] or '(none)'}")
        print("  -> usually cosmetic; may signal a rebilled act worth re-reading")

    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--html", help="read from a local HTML file instead of the network")
    ap.add_argument("--json", action="store_true", help="emit the diff as JSON")
    ap.add_argument(
        "--roster", type=Path, default=ROSTER, help=f"roster path (default: {ROSTER.name})"
    )
    args = ap.parse_args()

    try:
        html = fetch(args.html)
    except (urllib.error.URLError, OSError) as e:
        print(f"could not fetch lineup: {e}", file=sys.stderr)
        return 2

    d = diff(scrape(html), load_roster(args.roster))

    if args.json:
        print(json.dumps(d, indent=2))
        return 0 if not (d["added"] or d["removed"] or d["relinked"]) else 1

    return 0 if report(d) else 1


if __name__ == "__main__":
    raise SystemExit(main())
