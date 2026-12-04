"""Direct, Streamlit-free Pixabay video search client for per-scene matching."""

from __future__ import annotations

import os
from typing import Any

import requests

PIXABAY_VIDEOS_API = "https://pixabay.com/api/videos/"


class PixabayDirectService:
    """Fetch individual stock video clips from Pixabay into an isolated folder."""

    def __init__(self, api_key: str, output_dir: str) -> None:
        self.api_key = (api_key or "").strip()
        self.output_dir = os.path.abspath(output_dir)
        os.makedirs(self.output_dir, exist_ok=True)
        self.headers = {"User-Agent": "MoneyPrinterPlus-CLI/1.0"}

    def _search(self, query: str, per_page: int = 15) -> list[dict[str, Any]]:
        if not self.api_key or not query.strip():
            return []
        params = {
            "key": self.api_key,
            "q": query.strip(),
            "per_page": per_page,
            "safesearch": "true",
        }
        resp = requests.get(PIXABAY_VIDEOS_API, params=params, headers=self.headers, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        return data.get("hits") or []

    @staticmethod
    def _pick_variant(videos_dict: dict[str, Any]) -> str | None:
        for quality in ("medium", "small", "large", "tiny"):
            entry = videos_dict.get(quality) or {}
            url = entry.get("url")
            if url:
                return url
        return None

    def _download(self, url: str, video_id: int) -> str:
        dst_path = os.path.join(self.output_dir, f"pixabay_{video_id}.mp4")
        if os.path.exists(dst_path) and os.path.getsize(dst_path) > 0:
            return dst_path
        with requests.get(url, headers=self.headers, stream=True, timeout=40) as resp:
            resp.raise_for_status()
            with open(dst_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)
        return dst_path

    def fetch_one_clip(
        self,
        query: str,
        exclude_ids: set[int] | None = None,
    ) -> tuple[str | None, int | None]:
        """Search Pixabay with progressive query simplification and download 1 unique clip."""
        excluded = exclude_ids if exclude_ids is not None else set()
        words = [w for w in query.strip().split() if w]
        if not words:
            return None, None

        queries = [" ".join(words)]
        if len(words) > 2:
            queries.append(" ".join(words[:2]))
        if len(words) > 1:
            queries.append(words[0])

        for q in queries:
            try:
                hits = self._search(q)
            except Exception:
                continue
            for hit in hits:
                vid_id = int(hit.get("id") or 0)
                if not vid_id or vid_id in excluded:
                    continue
                url = self._pick_variant(hit.get("videos") or {})
                if not url:
                    continue
                try:
                    path = self._download(url, vid_id)
                    return path, vid_id
                except Exception:
                    continue

        return None, None
