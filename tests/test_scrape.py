import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from scrape import ScrapedAct, _normalize_url, _slug_from_src, diff, scrape  # noqa: E402

BASE = "https://newportjazz.org/wp-content/uploads/"


class TestSlugFromSrc:
    def test_plain(self):
        assert _slug_from_src(BASE + "lineup-vulfpeck.jpg") == "vulfpeck"

    def test_strips_wordpress_dedup_counter(self):
        assert _slug_from_src(BASE + "lineup-corywong-1.jpg") == "corywong"

    def test_strips_responsive_size_suffix(self):
        assert _slug_from_src(BASE + "lineup-herbie-480x107.jpg") == "herbie"

    def test_preserves_case(self):
        # The page mixes conventions (lineup-herbie vs lineup-MohiniDey); slugs
        # are keys, so case must round-trip exactly.
        assert _slug_from_src(BASE + "lineup-MohiniDey.jpg") == "MohiniDey"

    @pytest.mark.parametrize(
        "src",
        [
            BASE + "date-sat-2.jpg",  # day header art
            BASE + "friday-1.jpg",  # ticket-bundle art
            BASE + "NJF2026-BYDAYS-1080x1350-2.jpg",  # the poster itself
            "",
        ],
    )
    def test_ignores_non_act_images(self, src):
        assert _slug_from_src(src) is None


class TestScrape:
    def test_associates_wrapping_anchor(self):
        html = f'<a href="https://x.com" target="_blank"><img src="{BASE}lineup-a.jpg"></a>'
        assert scrape(html) == [ScrapedAct("a", "https://x.com")]

    def test_unlinked_act_yields_none(self):
        # Atomic Habitz and John Scofield & Dave Holland ship with no link.
        html = f'<div><img src="{BASE}lineup-a.jpg"></div>'
        assert scrape(html) == [ScrapedAct("a", None)]

    def test_anchor_does_not_leak_past_its_close(self):
        html = (
            f'<a href="https://x.com"><img src="{BASE}lineup-a.jpg"></a>'
            f'<img src="{BASE}lineup-b.jpg">'
        )
        assert scrape(html) == [ScrapedAct("a", "https://x.com"), ScrapedAct("b", None)]

    def test_later_sighting_supplies_missing_link(self):
        # WordPress emits the same act twice (mobile + desktop modules); only
        # one copy may carry the anchor.
        html = (
            f'<img src="{BASE}lineup-a.jpg">'
            f'<a href="https://x.com"><img src="{BASE}lineup-a-1.jpg"></a>'
        )
        assert scrape(html) == [ScrapedAct("a", "https://x.com")]

    def test_first_link_wins_over_later_duplicate(self):
        html = (
            f'<a href="https://first.com"><img src="{BASE}lineup-a.jpg"></a>'
            f'<a href="https://second.com"><img src="{BASE}lineup-a.jpg"></a>'
        )
        assert scrape(html) == [ScrapedAct("a", "https://first.com")]


class TestNormalizeUrl:
    @pytest.mark.parametrize(
        "a,b",
        [
            ("https://x.com", "https://x.com/"),
            ("http://x.com", "https://x.com"),
            ("https://X.com", "https://x.com"),
        ],
    )
    def test_cosmetic_variants_compare_equal(self, a, b):
        assert _normalize_url(a) == _normalize_url(b)

    def test_real_change_compares_unequal(self):
        assert _normalize_url("https://x.com") != _normalize_url("https://y.com")

    def test_none_and_empty(self):
        assert _normalize_url(None) is None
        assert _normalize_url("") is None


class TestDiff:
    ROSTER = [
        {"slug": "a", "name": "Act A", "url": "https://a.com"},
        {"slug": "b", "name": "Act B", "url": None},
    ]

    def test_in_sync(self):
        d = diff([ScrapedAct("a", "https://a.com/"), ScrapedAct("b", None)], self.ROSTER)
        assert (d["added"], d["removed"], d["relinked"]) == ([], [], [])

    def test_added(self):
        scraped = [ScrapedAct("a", "https://a.com"), ScrapedAct("b", None), ScrapedAct("c", None)]
        assert diff(scraped, self.ROSTER)["added"] == [{"slug": "c", "url": None}]

    def test_removed_reports_the_human_readable_name(self):
        d = diff([ScrapedAct("a", "https://a.com")], self.ROSTER)
        assert d["removed"] == [{"slug": "b", "name": "Act B"}]

    def test_relinked(self):
        d = diff([ScrapedAct("a", "https://new.com"), ScrapedAct("b", None)], self.ROSTER)
        assert d["relinked"] == [
            {"slug": "a", "was": "https://a.com", "now": "https://new.com"}
        ]


class TestRosterIntegrity:
    """The roster is hand-maintained, so guard the invariants a typo would break."""

    @staticmethod
    def _roster():
        import yaml

        path = Path(__file__).resolve().parent.parent / "artists.yaml"
        return yaml.safe_load(path.read_text())["artists"]

    def test_slugs_unique(self):
        slugs = [a["slug"] for a in self._roster()]
        assert len(slugs) == len(set(slugs))

    def test_every_act_has_name_and_valid_day(self):
        for a in self._roster():
            assert a["name"].strip(), a["slug"]
            assert a["day"] in {"friday", "saturday", "sunday"}, a["slug"]

    def test_resolve_is_a_nonempty_list_when_present(self):
        for a in self._roster():
            if "resolve" in a:
                assert isinstance(a["resolve"], list) and a["resolve"], a["slug"]

    def test_collective_acts_declare_how_to_resolve_them(self):
        """Billed names containing feat./&/with aren't catalog entities."""
        for a in self._roster():
            name = a["name"]
            if any(t in name for t in (" feat. ", " with ", " & ", " + ")):
                assert "resolve" in a, f"{a['slug']} ({name}) needs an explicit resolve"
