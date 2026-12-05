"""Direct, Streamlit-free Pixabay video search client with bilingual and tag relevance scoring."""

from __future__ import annotations

import os
import re
from typing import Any

import requests

PIXABAY_VIDEOS_API = "https://pixabay.com/api/videos/"
STOPWORDS = {
    "the", "and", "for", "with", "from", "into", "over", "under",
    "del", "los", "las", "una", "uno", "con", "por", "para", "sin",
}


class PixabayDirectService:
    """Fetch individual stock video clips from Pixabay into an isolated folder."""

    def __init__(self, api_key: str, output_dir: str) -> None:
        self.api_key = (api_key or "").strip()
        self.output_dir = os.path.abspath(output_dir)
        os.makedirs(self.output_dir, exist_ok=True)
        self.headers = {"User-Agent": "MoneyPrinterPlus-CLI/1.0"}

    def _search(self, query: str, lang: str = "en", per_page: int = 15) -> list[dict[str, Any]]:
        if not self.api_key or not query.strip():
            return []
        params = {
            "key": self.api_key,
            "q": query.strip(),
            "lang": lang,
            "per_page": per_page,
            "safesearch": "true",
        }
        resp = requests.get(PIXABAY_VIDEOS_API, params=params, headers=self.headers, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        return data.get("hits") or []

    @staticmethod
    def _score_hit(hit: dict[str, Any], query: str) -> int:
        tags_text = str(hit.get("tags") or "").lower()
        tag_tokens = set(re.findall(r"[a-záéíóúüñ0-9]+", tags_text))
        q_tokens = [
            tok
            for tok in re.findall(r"[a-záéíóúüñ0-9]+", query.lower())
            if len(tok) >= 3 and tok not in STOPWORDS
        ]
        if not q_tokens:
            return 1
        score = 0
        for tok in q_tokens:
            if tok in tag_tokens or tok in tags_text:
                score += 1
        if score > 0:
            vids = hit.get("videos") or {}
            for qname in ("medium", "small", "large", "tiny"):
                v = vids.get(qname) or {}
                if int(v.get("height") or 0) > int(v.get("width") or 0):
                    score += 5
                    break
        return score

    @staticmethod
    def _pick_variant(videos_dict: dict[str, Any]) -> str | None:
        for quality in ("medium", "small", "large", "tiny"):
            entry = videos_dict.get(quality) or {}
            url = entry.get("url")
            if url and int(entry.get("height") or 0) > int(entry.get("width") or 0):
                return url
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
        keywords_es: str = "",
        fallback_keywords: str = "",
    ) -> tuple[str | None, int | None]:
        """Search Pixabay in EN/ES with tag relevance filtering and download 1 unique clip."""
        excluded = exclude_ids if exclude_ids is not None else set()
        candidates: list[tuple[str, str]] = []
        if query.strip():
            candidates.append((query.strip(), "en"))
        if keywords_es.strip():
            candidates.append((keywords_es.strip(), "es"))
        if query.strip():
            candidates.append((query.strip(), "es"))
        if fallback_keywords.strip():
            candidates.append((fallback_keywords.strip(), "en"))

        for q, lang in candidates:
            try:
                hits = self._search(q, lang=lang)
            except Exception:
                continue

            scored: list[tuple[int, dict[str, Any]]] = []
            for hit in hits:
                vid_id = int(hit.get("id") or 0)
                if not vid_id or vid_id in excluded:
                    continue
                sc = self._score_hit(hit, q)
                if sc > 0:
                    scored.append((sc, hit))

            scored.sort(key=lambda item: item[0], reverse=True)
            for _, hit in scored:
                vid_id = int(hit.get("id") or 0)
                url = self._pick_variant(hit.get("videos") or {})
                if not url:
                    continue
                try:
                    path = self._download(url, vid_id)
                    return path, vid_id
                except Exception:
                    continue

        return None, None
