"""Test helpers: a fake fetcher and a tiny HTML page builder."""

from __future__ import annotations

import json
from typing import Any

from confagg.http import Page


class FakeFetcher:
    """Serve pages from a dict. Unknown URLs behave like a dead host (None)."""

    def __init__(self, pages: dict[str, str | dict | list] | None = None) -> None:
        self.pages = pages or {}
        self.requested: list[str] = []

    def get(self, url: str) -> Page | None:
        self.requested.append(url)
        for key in (url, url.rstrip("/"), url.rstrip("/") + "/"):
            if key in self.pages:
                body = self.pages[key]
                text = body if isinstance(body, str) else json.dumps(body)
                return Page(url=url, status=200, text=text)
        return None

    def get_json(self, url: str) -> Any | None:
        page = self.get(url)
        return json.loads(page.text) if page else None


def html_page(title: str, body: str) -> str:
    return f"<html><head><title>{title}</title></head><body>{body}</body></html>"
