"""Score Apple Music search results against a billed artist name.

Search is the weakest link in this pipeline. Apple returns plausible-looking
results for almost any string, so the job here is less "find the match" than
"notice when we probably found the wrong one." Everything below is built around
surfacing doubt rather than resolving it silently.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# Names on a jazz festival poster are not reliably jazz artists — Little Simz is
# hip hop, Gary Clark Jr. blues, Vulfpeck funk. Genre is therefore only a
# tiebreaker between otherwise-equal candidates, never evidence on its own.
JAZZ_GENRES = frozenset({"jazz", "vocal jazz", "hard bop", "bebop", "big band"})
GENRE_TIEBREAK = 0.01

EXACT = 1.0
CONTAINS = 0.75

# Below this, treat as no match at all rather than reach for a bad one.
MIN_PLAUSIBLE = 0.5
# Top two candidates within this margin means search couldn't really decide.
AMBIGUITY_MARGIN = 0.05

_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_SPACE = re.compile(r"\s+")


def normalize(name: str) -> str:
    """Casefold, strip accents and punctuation, drop a leading article."""
    decomposed = unicodedata.normalize("NFKD", name)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    cleaned = _SPACE.sub(" ", _PUNCT.sub(" ", stripped)).strip().casefold()
    return re.sub(r"^the\s+", "", cleaned)


def score_name(query: str, candidate: str) -> float:
    """0.0-1.0 similarity, biased toward exactness."""
    q, c = normalize(query), normalize(candidate)
    if not q or not c:
        return 0.0
    if q == c:
        return EXACT
    if q in c or c in q:
        return CONTAINS

    q_tokens, c_tokens = set(q.split()), set(c.split())
    if not q_tokens or not c_tokens:
        return 0.0
    overlap = len(q_tokens & c_tokens) / len(q_tokens | c_tokens)
    # Cap below CONTAINS so token soup never outranks a real substring hit.
    return overlap * 0.7


@dataclass(frozen=True)
class Candidate:
    """An artist plus why we scored them the way we did."""

    artist: object  # apple.catalog.Artist
    score: float

    @property
    def name(self) -> str:
        return getattr(self.artist, "name", "")


@dataclass(frozen=True)
class NameMatch:
    best: object | None
    score: float
    ambiguous: bool
    runners_up: tuple[Candidate, ...]

    @property
    def plausible(self) -> bool:
        return self.best is not None and self.score >= MIN_PLAUSIBLE


def _genre_adjusted(cand: Candidate) -> float:
    genres = {g.casefold() for g in getattr(cand.artist, "genres", ())}
    return cand.score + (GENRE_TIEBREAK if genres & JAZZ_GENRES else 0.0)


def best_match(query: str, artists) -> NameMatch:
    """Pick the likeliest artist for `query`, flagging when the pick is shaky.

    `ambiguous` is the important output. A single-word name like "Celeste" or
    "SML" can match several catalog artists exactly, and an exact score alone
    would read as certainty. Flagging near-ties routes those to a human instead.
    """
    if not artists:
        return NameMatch(None, 0.0, False, ())

    ranked = sorted(
        (Candidate(a, score_name(query, getattr(a, "name", ""))) for a in artists),
        key=_genre_adjusted,
        reverse=True,
    )
    top = ranked[0]

    if top.score < MIN_PLAUSIBLE:
        return NameMatch(None, top.score, False, tuple(ranked[:3]))

    ambiguous = (
        len(ranked) > 1 and (top.score - ranked[1].score) <= AMBIGUITY_MARGIN
    )
    return NameMatch(top.artist, top.score, ambiguous, tuple(ranked[1:4]))


def confidence(match: NameMatch) -> str:
    """Coarse bucket used to sort the human review queue."""
    if not match.plausible:
        return "none"
    if match.ambiguous:
        return "ambiguous"
    if match.score >= EXACT:
        return "high"
    if match.score >= CONTAINS:
        return "medium"
    return "low"
