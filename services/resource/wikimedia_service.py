"""Wikimedia Commons media search and download service (no API key required)."""

from __future__ import annotations

import hashlib
import os
from typing import Any

import requests

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "MoneyPrinterPlus-CLI/1.0 (https://github.com/thesergio9-spec/MoneyPrinterPlus)"

VIDEO_MIME_EXT = {
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/ogg": ".ogv",
    "application/ogg": ".ogv",
}
IMAGE_MIME_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
}


class WikimediaService:
    """Fetch public-domain / CC media from Wikimedia Commons."""

    def __init__(self, output_dir: str | None = None) -> None:
        root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        self.output_dir = output_dir or os.path.join(root_dir, "resource")
        os.makedirs(self.output_dir, exist_ok=True)
        self.headers = {"User-Agent": USER_AGENT}

    def _query_commons(self, search_expr: str, limit: int = 20) -> list[dict[str, Any]]:
        params = {
            "action": "query",
            "generator": "search",
            "gsrnamespace": 6,
            "gsrsearch": search_expr,
            "gsrlimit": limit,
            "prop": "imageinfo",
            "iiprop": "url|mime|size",
            "format": "json",
        }
        resp = requests.get(COMMONS_API, params=params, headers=self.headers, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        pages = data.get("query", {}).get("pages", {})
        results: list[dict[str, Any]] = []
        for page in pages.values():
            infos = page.get("imageinfo") or []
            if infos:
                results.append(infos[0])
        return results

    def _download_file(self, url: str, ext: str) -> str:
        digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
        dst_path = os.path.join(self.output_dir, f"wikimedia_{digest}{ext}")
        if os.path.exists(dst_path) and os.path.getsize(dst_path) > 0:
            return dst_path

        with requests.get(url, headers=self.headers, stream=True, timeout=30) as resp:
            resp.raise_for_status()
            with open(dst_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)
        return dst_path

    def search_and_download(
        self,
        query: str,
        max_items: int = 4,
        max_bytes: int = 40_000_000,
    ) -> list[str]:
        """Download up to max_items videos or HD images matching query."""
        downloaded: list[str] = []
        seen_urls: set[str] = set()

        for info in self._query_commons(f"{query} filetype:video", limit=20):
            if len(downloaded) >= max_items:
                break
            url = info.get("url")
            mime = (info.get("mime") or "").lower()
            size = int(info.get("size") or 0)
            ext = VIDEO_MIME_EXT.get(mime)
            if not url or not ext or url in seen_urls or size <= 0 or size > max_bytes:
                continue
            try:
                downloaded.append(self._download_file(url, ext))
                seen_urls.add(url)
            except Exception:
                continue

        if len(downloaded) < max_items:
            for info in self._query_commons(f"{query} filetype:bitmap", limit=20):
                if len(downloaded) >= max_items:
                    break
                url = info.get("url")
                mime = (info.get("mime") or "").lower()
                size = int(info.get("size") or 0)
                width = int(info.get("width") or 0)
                ext = IMAGE_MIME_EXT.get(mime)
                if not url or not ext or url in seen_urls or width < 800 or size <= 0 or size > max_bytes:
                    continue
                try:
                    downloaded.append(self._download_file(url, ext))
                    seen_urls.add(url)
                except Exception:
                    continue

        return downloaded
