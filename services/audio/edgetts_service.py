"""Free Edge TTS service with synchronized SRT subtitle generation."""

from __future__ import annotations

import asyncio
import os
import subprocess
from typing import Any

import edge_tts


def _probe_audio_duration(audio_path: str) -> float:
    """Return audio duration in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        audio_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    try:
        return max(0.5, float(res.stdout.strip()))
    except (TypeError, ValueError):
        return 5.0


def _format_srt_timestamp(seconds: float) -> str:
    """Format seconds as SRT timestamp HH:MM:SS,mmm."""
    total_ms = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _build_fallback_srt(text: str, duration_sec: float) -> str:
    """Build a simple evenly timed SRT when boundary events are unavailable."""
    words = text.strip().split()
    if not words:
        return ""
    chunk_size = 7
    chunks = [" ".join(words[i : i + chunk_size]) for i in range(0, len(words), chunk_size)]
    per_chunk = duration_sec / max(1, len(chunks))
    lines: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        start = (idx - 1) * per_chunk
        end = min(duration_sec, idx * per_chunk)
        lines.append(f"{idx}\n{_format_srt_timestamp(start)} --> {_format_srt_timestamp(end)}\n{chunk}\n")
    return "\n".join(lines)


class EdgeTTSAudioService:
    """Synthesize speech and SRT subtitles via Microsoft Edge TTS."""

    def __init__(self, voice: str = "es-MX-JorgeNeural", rate: str = "+0%") -> None:
        self.voice = voice or "es-MX-JorgeNeural"
        self.rate = rate or "+0%"

    async def _synthesize_async(
        self,
        text: str,
        audio_path: str,
        subtitle_path: str | None = None,
    ) -> tuple[str, str | None]:
        communicate = edge_tts.Communicate(text, self.voice, rate=self.rate)
        submaker = edge_tts.SubMaker()
        has_feed = hasattr(submaker, "feed")
        has_create_sub = hasattr(submaker, "create_sub")

        os.makedirs(os.path.dirname(os.path.abspath(audio_path)), exist_ok=True)
        with open(audio_path, "wb") as audio_file:
            async for chunk in communicate.stream():
                chunk_type = chunk.get("type")
                if chunk_type == "audio":
                    audio_file.write(chunk["data"])
                elif chunk_type in ("WordBoundary", "SentenceBoundary"):
                    if has_feed:
                        submaker.feed(chunk)
                    elif has_create_sub:
                        submaker.create_sub((chunk["offset"], chunk["duration"]), chunk["text"])

        if subtitle_path:
            os.makedirs(os.path.dirname(os.path.abspath(subtitle_path)), exist_ok=True)
            srt_content = ""
            if hasattr(submaker, "get_srt"):
                srt_content = submaker.get_srt() or ""
            elif hasattr(submaker, "generate_subs"):
                srt_content = submaker.generate_subs() or ""

            if not srt_content.strip():
                duration = _probe_audio_duration(audio_path)
                srt_content = _build_fallback_srt(text, duration)

            with open(subtitle_path, "w", encoding="utf-8") as srt_file:
                srt_file.write(srt_content)

        return audio_path, subtitle_path

    def synthesize(
        self,
        text: str,
        audio_path: str,
        subtitle_path: str | None = None,
    ) -> tuple[str, str | None]:
        """Generate MP3 audio and optional SRT subtitle file synchronously."""
        return asyncio.run(self._synthesize_async(text, audio_path, subtitle_path))


async def _list_voices_async(lang_prefix: str | None = None) -> list[dict[str, Any]]:
    voices = await edge_tts.list_voices()
    if lang_prefix:
        prefix = lang_prefix.lower()
        voices = [v for v in voices if v.get("Locale", "").lower().startswith(prefix)]
    return [
        {
            "ShortName": v.get("ShortName"),
            "Locale": v.get("Locale"),
            "Gender": v.get("Gender"),
            "FriendlyName": v.get("FriendlyName"),
        }
        for v in voices
    ]


def list_voices(lang_prefix: str | None = None) -> list[dict[str, Any]]:
    """Return available Edge TTS voices optionally filtered by locale prefix."""
    return asyncio.run(_list_voices_async(lang_prefix))
