import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from matching import (  # noqa: E402
    MIN_PLAUSIBLE,
    best_match,
    confidence,
    normalize,
    score_name,
)


@dataclass(frozen=True)
class FakeArtist:
    id: str
    name: str
    genres: tuple = ()


class TestNormalize:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("Herbie Hancock", "herbie hancock"),
            ("HERBIE HANCOCK", "herbie hancock"),
            ("Gary Clark Jr.", "gary clark jr"),
            ("The Bad Plus", "bad plus"),
            ("Nduduzo  Makhathini", "nduduzo makhathini"),
        ],
    )
    def test_cases(self, raw, expected):
        assert normalize(raw) == expected

    def test_strips_accents(self):
        # "Angine de Poitrine" and similar acts may be listed with diacritics.
        assert normalize("Café Tacvba") == normalize("Cafe Tacvba")

    def test_article_stripped_only_at_start(self):
        assert normalize("The Dip") == "dip"
        assert "the" in normalize("Songs for the Dip")


class TestScoreName:
    def test_exact_match_scores_one(self):
        assert score_name("Thundercat", "Thundercat") == 1.0

    def test_case_and_punctuation_insensitive(self):
        assert score_name("Gary Clark Jr.", "gary clark jr") == 1.0

    def test_substring_scores_below_exact(self):
        s = score_name("Charles Lloyd", "Charles Lloyd New Quartet")
        assert MIN_PLAUSIBLE <= s < 1.0

    def test_token_overlap_scores_below_substring(self):
        partial = score_name("Linda May Han Oh", "Linda Oh Trio")
        contains = score_name("Charles Lloyd", "Charles Lloyd New Quartet")
        assert partial < contains

    def test_unrelated_names_score_low(self):
        assert score_name("Herbie Hancock", "Taylor Swift") < MIN_PLAUSIBLE

    def test_empty_is_zero(self):
        assert score_name("", "Herbie Hancock") == 0.0


class TestBestMatch:
    def test_picks_the_exact_match_over_near_misses(self):
        candidates = [
            FakeArtist("1", "Herbie Hancock Trio"),
            FakeArtist("2", "Herbie Hancock"),
        ]
        assert best_match("Herbie Hancock", candidates).best.id == "2"

    def test_no_candidates(self):
        m = best_match("Nobody", [])
        assert m.best is None and not m.plausible

    def test_rejects_implausible_results_rather_than_reaching(self):
        # Apple returns *something* for almost any string; a bad best is worse
        # than an honest miss.
        m = best_match("Fonville x Fribush", [FakeArtist("1", "Taylor Swift")])
        assert m.best is None
        assert confidence(m) == "none"

    def test_flags_ambiguity_when_two_candidates_tie(self):
        """The case that motivated this: single-word names with several
        exact catalog matches. An exact score alone would read as certainty."""
        m = best_match("Celeste", [FakeArtist("1", "Celeste"), FakeArtist("2", "Celeste")])
        assert m.best is not None
        assert m.ambiguous
        assert confidence(m) == "ambiguous"

    def test_clear_winner_is_not_flagged_ambiguous(self):
        m = best_match(
            "Snarky Puppy",
            [FakeArtist("1", "Snarky Puppy"), FakeArtist("2", "Something Else Entirely")],
        )
        assert not m.ambiguous
        assert confidence(m) == "high"

    def test_genre_breaks_a_tie_toward_jazz(self):
        candidates = [
            FakeArtist("country", "Nate Smith", ("Country",)),
            FakeArtist("drummer", "Nate Smith", ("Jazz",)),
        ]
        assert best_match("Nate Smith", candidates).best.id == "drummer"

    def test_genre_never_outranks_a_better_name_match(self):
        # A jazz artist with a worse name match must not win.
        candidates = [
            FakeArtist("jazz", "Nate Smithson", ("Jazz",)),
            FakeArtist("exact", "Nate Smith", ("Country",)),
        ]
        assert best_match("Nate Smith", candidates).best.id == "exact"

    def test_genre_tiebreak_still_reports_ambiguity(self):
        """Nudging Nate Smith toward the drummer must not hide the doubt."""
        candidates = [
            FakeArtist("country", "Nate Smith", ("Country",)),
            FakeArtist("drummer", "Nate Smith", ("Jazz",)),
        ]
        assert best_match("Nate Smith", candidates).ambiguous

    def test_runners_up_are_reported_for_review(self):
        candidates = [
            FakeArtist("1", "Marquis Hill"),
            FakeArtist("2", "Marquis Hill Blacktet"),
        ]
        assert best_match("Marquis Hill", candidates).runners_up


class TestConfidence:
    def test_buckets(self):
        assert confidence(best_match("SML", [FakeArtist("1", "SML")])) == "high"
        assert confidence(best_match("X", [])) == "none"

    def test_substring_match_is_medium(self):
        m = best_match("Charles Lloyd", [FakeArtist("1", "Charles Lloyd New Quartet")])
        assert confidence(m) == "medium"
