"""HTTP fetching with a small in-memory cache.

All network access goes through `Fetcher`, so tests can replace it with a fake.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

log = logging.getLogger(__name__)

# Say plainly that this is a bot. Some sites (e.g. fourwaves) then send pre-rendered HTML.
USER_AGENT = "Mozilla/5.0 (compatible; confagg-bot/0.1; conference date aggregator)"


@dataclass
class Page:
    url: str  # final URL after redirects
    status: int
    text: str
    content_type: str = ""

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


class FetcherProtocol(Protocol):
    def get(self, url: str) -> Page | None: ...

    def get_json(self, url: str) -> Any | None: ...


class Fetcher:
    """Fetch pages. Return None on network errors. Never raise."""

    def __init__(self, timeout: float = 20.0) -> None:
        self._client = httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
        )
        self._cache: dict[str, Page | None] = {}
        self._lock = threading.Lock()

    def get(self, url: str) -> Page | None:
        with self._lock:
            if url in self._cache:
                return self._cache[url]
        page: Page | None
        try:
            resp = self._client.get(url)
            page = Page(
                url=str(resp.url),
                status=resp.status_code,
                text=resp.text,
                content_type=resp.headers.get("content-type", ""),
            )
            if not page.ok:
                log.debug("HTTP %s for %s", resp.status_code, url)
        except httpx.HTTPError as exc:
            log.debug("Fetch failed for %s: %s", url, exc)
            page = None
        with self._lock:
            self._cache[url] = page
        return page

    def get_json(self, url: str) -> Any | None:
        page = self.get(url)
        if page is None or not page.ok:
            return None
        try:
            return json.loads(page.text)
        except ValueError:
            return None
