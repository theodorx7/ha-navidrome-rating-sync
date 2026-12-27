import hashlib
import json
import os
import urllib.parse
from dataclasses import dataclass

import urllib3


@dataclass
class Song:
    id: str
    title: str | None = None
    artist: str | None = None
    path: str | None = None
    starred: str | None = None
    user_rating: int | None = None


class SubsonicError(Exception):
    """Subsonic API error with the code and message from the server response."""

    def __init__(self, code: int | None, message: str | None):
        self.code = code
        self.message = message
        super().__init__(f"Subsonic API error {code}: {message}")


class SubsonicClient:
    """Minimal Subsonic/OpenSubsonic REST API client."""

    API_VERSION = "1.16.1"
    APP_NAME = "Rating Sync"
    USER_AGENT = "Service"
    # This is how Navidrome displays the client in the list of players: "Rating Sync [Service]"
    PLAYER_NAME = f"{APP_NAME} [{USER_AGENT}]"
    TIMEOUT = urllib3.Timeout(connect=30, read=60)

    def __init__(self, base_url: str, username: str, password: str, port: int):
        self._rest_url = f"{base_url}:{port}/rest"
        self._username = username
        self._password = password
        self._http = urllib3.PoolManager()

    def cleanup(self) -> None:
        """It closes connections in the pool."""
        self._http.clear()

    def _call(self, method: str, params: dict | None = None) -> dict:
        salt = os.urandom(8).hex()
        token = hashlib.md5((self._password + salt).encode("utf-8")).hexdigest()
        form = {
            "f": "json",
            "v": self.API_VERSION,
            "c": self.APP_NAME,
            "u": self._username,
            "s": salt,
            "t": token,
        }
        for key, value in (params or {}).items():
            if value is not None:
                form[key] = value

        body = urllib.parse.urlencode(form).encode("utf-8")
        url = f"{self._rest_url}/{method}.view"
        http_response = self._http.request(
            "POST",
            url,
            body=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": self.USER_AGENT,
            },
            timeout=self.TIMEOUT,
            retries=False,
        )
        if http_response.status >= 300:
            raise urllib3.exceptions.HTTPError(
                f"Subsonic HTTP error {http_response.status}: {http_response.reason}"
            )
        response = json.loads(http_response.data)["subsonic-response"]

        if response.get("status") == "failed":
            err = response.get("error") or {}
            raise SubsonicError(err.get("code"), err.get("message"))
        return response

    def ping(self) -> bool:
        return self._call("ping").get("status") == "ok"

    def search_songs(self, song_count: int, song_offset: int,
                     music_folder_id: int | None = None) -> list[Song]:
        """A page of tracks from search3 with an empty query."""
        response = self._call("search3", {
            "query": "",
            "songCount": song_count,
            "songOffset": song_offset,
            "artistCount": 0,
            "albumCount": 0,
            "musicFolderId": music_folder_id,
        })
        raw_songs = (response.get("searchResult3") or {}).get("song") or []
        return [
            Song(
                id=song["id"],
                title=song.get("title"),
                artist=song.get("artist"),
                path=song.get("path"),
                starred=song.get("starred"),
                user_rating=song.get("userRating"),
            )
            for song in raw_songs
        ]

    def star(self, song_id: str) -> None:
        self._call("star", {"id": song_id})

    def unstar(self, song_id: str) -> None:
        self._call("unstar", {"id": song_id})

    def set_rating(self, song_id: str, rating: int) -> None:
        rating = int(rating)
        if not 0 <= rating <= 5:
            raise ValueError(f"Rating must be 0..5: {rating}")
        self._call("setRating", {"id": song_id, "rating": rating})
