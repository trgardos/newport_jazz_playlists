import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from apple.catalog import Artist, CatalogError, Song  # noqa: E402
from resolve import (  # noqa: E402
    ActResult,
    ResolvedArtist,
    queries_for,
    resolve_act,
    select_songs,
    write_report,
)


def song(i, name, artist="A", isrc=None):
    return Song(id=str(i), name=name, artist_name=artist, album_name="Album",
                isrc=isrc, url=None)


class FakeCatalog:
    """Stands in for the live API. Records calls so tests can assert on them."""

    def __init__(self, artists=None, songs=None, fail_search=(), fail_top=()):
        self._artists = artists or {}
        self._songs = songs or {}
        self._fail_search = set(fail_search)
        self._fail_top = set(fail_top)
        self.searched: list[str] = []

    def search_artists(self, term, limit=5):
        self.searched.append(term)
        if term in self._fail_search:
            raise CatalogError("boom")
        return self._artists.get(term, [])

    def get_artist(self, artist_id):
        for artists in self._artists.values():
            for a in artists:
                if a.id == artist_id:
                    return a
        raise CatalogError(f"no artist {artist_id}")

    def top_songs(self, artist_id, limit=None):
        if artist_id in self._fail_top:
            raise CatalogError("boom")
        return self._songs.get(artist_id, [])


def resolved(artist_id, artist_name, confidence=None, score=1.0, runners_up=None):
    """A ResolvedArtist as resolve_act would produce it."""
    if confidence is None:
        confidence = "high" if artist_id else "none"
    return ResolvedArtist(
        query=artist_name or "?",
        source="resolve",
        artist_id=artist_id,
        artist_name=artist_name,
        score=score,
        confidence=confidence,
        runners_up=runners_up or [],
    )


def artist(id, name, genres=()):
    return Artist(id=id, name=name, genres=tuple(genres), url=None)


class TestQueriesFor:
    def test_defaults_to_billed_name(self):
        assert queries_for({"name": "Thundercat"}) == ["Thundercat"]

    def test_resolve_overrides_billed_name(self):
        act = {"name": '"Sonny Miles on a Trane" feat. Kamasi Washington & Chief Adjuah',
               "resolve": ["Kamasi Washington", "Chief Adjuah"]}
        assert queries_for(act) == ["Kamasi Washington", "Chief Adjuah"]


class TestResolveAct:
    def test_resolves_a_simple_act(self):
        cat = FakeCatalog({"Thundercat": [artist("1", "Thundercat")]})
        result = resolve_act(cat, {"slug": "t", "name": "Thundercat", "day": "sunday"})
        assert result.artists[0].artist_id == "1"
        assert result.artists[0].confidence == "high"

    def test_resolves_every_name_of_a_duo(self):
        cat = FakeCatalog({
            "John Scofield": [artist("1", "John Scofield")],
            "Dave Holland": [artist("2", "Dave Holland")],
        })
        act = {"slug": "sh", "name": "John Scofield & Dave Holland", "day": "saturday",
               "resolve": ["John Scofield", "Dave Holland"]}
        assert [a.artist_id for a in resolve_act(cat, act).artists] == ["1", "2"]

    def test_pinned_apple_id_skips_search_entirely(self):
        cat = FakeCatalog({"anything": [artist("999", "The Real Celeste")]})
        act = {"slug": "c", "name": "Celeste", "day": "sunday", "apple_id": "999"}
        result = resolve_act(cat, act)
        assert result.artists[0].confidence == "pinned"
        assert cat.searched == []

    def test_bad_pin_falls_back_to_search_with_a_note(self):
        cat = FakeCatalog({"Celeste": [artist("1", "Celeste")]})
        act = {"slug": "c", "name": "Celeste", "day": "sunday", "apple_id": "does-not-exist"}
        result = resolve_act(cat, act)
        assert result.artists[0].artist_id == "1"
        assert any("pinned" in n for n in result.notes)

    def test_fallback_used_only_when_primary_finds_nothing(self):
        cat = FakeCatalog({"Marcus King": [artist("2", "Marcus King")]})
        act = {"slug": "ah", "name": "Atomic Habitz", "day": "saturday",
               "resolve": ["Atomic Habitz"], "fallback": ["Marcus King"]}
        result = resolve_act(cat, act)
        assert result.artists[0].artist_id == "2"
        assert result.artists[0].source == "fallback"

    def test_fallback_skipped_when_primary_succeeds(self):
        cat = FakeCatalog({
            "Atomic Habitz": [artist("1", "Atomic Habitz")],
            "Marcus King": [artist("2", "Marcus King")],
        })
        act = {"slug": "ah", "name": "Atomic Habitz", "day": "saturday",
               "resolve": ["Atomic Habitz"], "fallback": ["Marcus King"]}
        result = resolve_act(cat, act)
        assert result.artists[0].artist_id == "1"
        assert "Marcus King" not in cat.searched

    def test_search_failure_is_recorded_not_raised(self):
        cat = FakeCatalog(fail_search={"Gena"})
        result = resolve_act(cat, {"slug": "g", "name": "Gena", "day": "friday"})
        assert result.artists[0].artist_id is None
        assert result.needs_review


class TestSelectSongs:
    def test_takes_top_n_in_order(self):
        cat = FakeCatalog(songs={"1": [song(i, f"S{i}") for i in range(10)]})
        act = ActResult("t", "T", "sunday")
        act.artists = [resolved("1", "T")]
        select_songs(cat, act, 3, set())
        assert [s["name"] for s in act.songs] == ["S0", "S1", "S2"]

    def test_interleaves_across_a_duo(self):
        cat = FakeCatalog(songs={
            "1": [song(1, "A1"), song(2, "A2")],
            "2": [song(3, "B1"), song(4, "B2")],
        })
        act = ActResult("d", "Duo", "sunday")
        act.artists = [
            resolved("1", "A"),
            resolved("2", "B"),
        ]
        select_songs(cat, act, 4, set())
        assert [s["name"] for s in act.songs] == ["A1", "B1", "A2", "B2"]

    def test_n_is_per_act_not_per_artist(self):
        cat = FakeCatalog(songs={
            "1": [song(i, f"A{i}") for i in range(10)],
            "2": [song(i + 100, f"B{i}") for i in range(10)],
        })
        act = ActResult("d", "Duo", "sunday")
        act.artists = [
            resolved("1", "A"),
            resolved("2", "B"),
        ]
        select_songs(cat, act, 5, set())
        assert len(act.songs) == 5

    def test_dedupes_across_acts_by_isrc(self):
        """Chief Adjuah plays Friday solo and Saturday in the tribute set."""
        shared = song(1, "Same Song", isrc="USABC1234567")
        cat = FakeCatalog(songs={"1": [shared, song(2, "Other", isrc="X")]})
        seen: set[str] = set()

        first = ActResult("a", "A", "friday")
        first.artists = [resolved("1", "A")]
        select_songs(cat, first, 1, seen)

        second = ActResult("b", "B", "saturday")
        second.artists = [resolved("1", "A")]
        select_songs(cat, second, 1, seen)

        assert first.songs[0]["name"] == "Same Song"
        assert second.songs[0]["name"] == "Other"

    def test_dedupes_without_isrc_using_name_and_artist(self):
        dup = song(1, "Cantaloupe Island", artist="Herbie Hancock")
        cat = FakeCatalog(songs={"1": [dup]})
        seen: set[str] = set()
        for slug in ("a", "b"):
            act = ActResult(slug, slug, "sunday")
            act.artists = [resolved("1", "H")]
            select_songs(cat, act, 1, seen)
            last = act
        assert last.songs == []

    def test_notes_a_thin_catalog(self):
        cat = FakeCatalog(songs={"1": [song(1, "Only One")]})
        act = ActResult("t", "T", "sunday")
        act.artists = [resolved("1", "T")]
        select_songs(cat, act, 5, set())
        assert any("only 1 of 5" in n for n in act.notes)

    def test_unresolved_artist_yields_no_songs_and_a_note(self):
        act = ActResult("t", "T", "sunday")
        act.artists = [resolved(None, None)]
        select_songs(FakeCatalog(), act, 5, set())
        assert act.songs == []
        assert act.needs_review

    def test_top_songs_failure_is_recorded_not_raised(self):
        cat = FakeCatalog(songs={}, fail_top={"1"})
        act = ActResult("t", "T", "sunday")
        act.artists = [resolved("1", "T")]
        select_songs(cat, act, 5, set())
        assert any("top-songs failed" in n for n in act.notes)


class TestReport:
    def test_flags_review_queue_and_writes_both_sections(self, tmp_path):
        good = ActResult("g", "Good Act", "friday")
        good.artists = [resolved("1", "Good", confidence="high", score=1.0, runners_up=[])]
        good.songs = [{"name": "S"}]

        bad = ActResult("b", "Bad Act", "friday")
        bad.artists = [resolved(None, None, confidence="none", score=0.0, runners_up=["Someone Else (0.3)"])]

        out = tmp_path / "report.md"
        write_report([good, bad], 5, out)
        text = out.read_text()

        assert "1 need review" in text
        assert "## Needs review" in text and "Bad Act" in text
        assert "## Resolved" in text and "Good Act" in text
