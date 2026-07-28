"""Read-only Apple Music catalog access.

Everything here needs only a developer token — no user authorization. That's
the property that makes this project viable: the ranking data we depend on is
public catalog data.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

API_ROOT = "https://api.music.apple.com/v1"


class CatalogError(RuntimeError):
    pass


@dataclass(frozen=True)
class Artist:
    id: str
    name: str
    genres: tuple[str, ...]
    url: str | None

    @classmethod
    def from_json(cls, d: dict) -> "Artist":
        attrs = d.get("attributes", {})
        return cls(
            id=d["id"],
            name=attrs.get("name", ""),
            genres=tuple(attrs.get("genreNames", [])),
            url=attrs.get("url"),
        )


@dataclass(frozen=True)
class Song:
    id: str
    name: str
    artist_name: str
    album_name: str
    isrc: str | None
    url: str | None

    @classmethod
    def from_json(cls, d: dict) -> "Song":
        attrs = d.get("attributes", {})
        return cls(
            id=d["id"],
            name=attrs.get("name", ""),
            artist_name=attrs.get("artistName", ""),
            album_name=attrs.get("albumName", ""),
            isrc=attrs.get("isrc"),
            url=attrs.get("url"),
        )


class Catalog:
    def __init__(self, developer_token: str, storefront: str = "us", timeout: float = 30.0):
        self.storefront = storefront
        self._client = httpx.Client(
            base_url=API_ROOT,
            headers={"Authorization": f"Bearer {developer_token}"},
            timeout=timeout,
        )

    def __enter__(self) -> "Catalog":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _get(self, path: str, params: dict | None = None) -> dict:
        resp = self._client.get(path, params=params or {})

        if resp.status_code == 401:
            raise CatalogError(
                "401 Unauthorized — the developer token was rejected.\n"
                "Check that APPLE_TEAM_ID and APPLE_KEY_ID match the .p8, and that the\n"
                "key has MusicKit enabled in the Apple Developer portal."
            )
        if resp.status_code == 403:
            raise CatalogError(
                "403 Forbidden — token is valid but lacks access to this resource.\n"
                "Confirm your membership is active and a Media ID exists."
            )
        if resp.status_code == 429:
            raise CatalogError("429 Rate limited — slow down and retry.")
        if resp.status_code >= 400:
            raise CatalogError(f"{resp.status_code} from {path}: {resp.text[:400]}")

        return resp.json()

    def search_artists(self, term: str, limit: int = 5) -> list[Artist]:
        body = self._get(
            f"/catalog/{self.storefront}/search",
            {"term": term, "types": "artists", "limit": limit},
        )
        data = body.get("results", {}).get("artists", {}).get("data", [])
        return [Artist.from_json(a) for a in data]

    def get_artist(self, artist_id: str) -> Artist:
        body = self._get(f"/catalog/{self.storefront}/artists/{artist_id}")
        return Artist.from_json(body["data"][0])

    def top_songs(self, artist_id: str, limit: int | None = None) -> list[Song]:
        """Songs in Apple's popularity order. `limit` slices client-side.

        Apple's docs don't specify a per-view limit parameter for this endpoint,
        so we take the default page and slice. `n` is small (~5) and the default
        page is comfortably larger, so this costs nothing.
        """
        body = self._get(
            f"/catalog/{self.storefront}/artists/{artist_id}", {"views": "top-songs"}
        )
        view = body["data"][0].get("views", {}).get("top-songs", {})
        songs = [Song.from_json(s) for s in view.get("data", [])]
        return songs[:limit] if limit else songs
