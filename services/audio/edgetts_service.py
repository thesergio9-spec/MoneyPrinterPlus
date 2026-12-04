"""Free Edge TTS service with short Reels-style SRT subtitles and scene synthesis."""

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


def _build_short_srt_cues(
    text: str,
    start_offset: float,
    duration_sec: float,
    max_words: int = 4,
) -> list[tuple[float, float, str]]:
    """Split text into short 3-5 word cues proportionally timed over duration_sec."""
    words = text.strip().split()
    if not words:
        return []

    chunks: list[str] = []
    i = 0
    while i < len(words):
        remaining = len(words) - i
        if remaining <= max_words + 1 and remaining >= 3:
            chunks.append(" ".join(words[i:]))
            break
        chunks.append(" ".join(words[i : i + max_words]))
        i += max_words

    weights = [max(1, len(c)) for c in chunks]
    total_weight = sum(weights)
    cues: list[tuple[float, float, str]] = []
    cursor = start_offset
    for idx, (chunk, w) in enumerate(zip(chunks, weights)):
        seg_dur = duration_sec * (w / total_weight)
        end = start_offset + duration_sec if idx == len(chunks) - 1 else cursor + seg_dur
        cues.append((cursor, end, chunk))
        cursor = end
    return cues


def _cues_to_srt(cues: list[tuple[float, float, str]]) -> str:
    lines: list[str] = []
    for idx, (start, end, text) in enumerate(cues, start=1):
        lines.append(f"{idx}\n{_format_srt_timestamp(start)} --> {_format_srt_timestamp(end)}\n{text}\n")
    return "\n".join(lines)


class EdgeTTSAudioService:
    """Synthesize speech and short SRT subtitles via Microsoft Edge TTS."""

    def __init__(self, voice: str = "es-MX-JorgeNeural", rate: str = "+0%") -> None:
        self.voice = voice or "es-MX-JorgeNeural"
        self.rate = rate or "+0%"

    async def _synthesize_audio_async(self, text: str, audio_path: str) -> str:
        communicate = edge_tts.Communicate(text, self.voice, rate=self.rate)
        os.makedirs(os.path.dirname(os.path.abspath(audio_path)), exist_ok=True)
        with open(audio_path, "wb") as audio_file:
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio":
                    audio_file.write(chunk["data"])
        return audio_path

    def synthesize(
        self,
        text: str,
        audio_path: str,
        subtitle_path: str | None = None,
    ) -> tuple[str, str | None]:
        """Generate MP3 audio and short 3-5 word SRT subtitle file synchronously."""
        asyncio.run(self._synthesize_audio_async(text, audio_path))
        if subtitle_path:
            os.makedirs(os.path.dirname(os.path.abspath(subtitle_path)), exist_ok=True)
            duration = _probe_audio_duration(audio_path)
            cues = _build_short_srt_cues(text, 0.0, duration, max_words=4)
            with open(subtitle_path, "w", encoding="utf-8") as srt_file:
                srt_file.write(_cues_to_srt(cues))
        return audio_path, subtitle_path

    def synthesize_scenes(
        self,
        scenes: list[dict[str, Any]],
        work_dir: str,
        prefix: str,
    ) -> tuple[str, str, list[dict[str, Any]]]:
        """Synthesize each scene, concatenate audio, and build synced short SRT."""
        os.makedirs(work_dir, exist_ok=True)
        scene_audios: list[str] = []
        scene_timings: list[dict[str, Any]] = []
        all_cues: list[tuple[float, float, str]] = []
        offset = 0.0

        for idx, scene in enumerate(scenes):
            text = str(scene.get("text") or "").strip()
            keywords = str(scene.get("keywords") or "").strip()
            keywords_es = str(scene.get("keywords_es") or "").strip()
            fallback_keywords = str(scene.get("fallback_keywords") or "").strip()
            if not text:
                continue
            part_audio = os.path.abspath(os.path.join(work_dir, f"{prefix}_scene_{idx:02d}.mp3"))
            asyncio.run(self._synthesize_audio_async(text, part_audio))
            dur = _probe_audio_duration(part_audio)
            scene_audios.append(part_audio)
            all_cues.extend(_build_short_srt_cues(text, offset, dur, max_words=4))
            scene_timings.append(
                {
                    "index": len(scene_timings),
                    "text": text,
                    "keywords": keywords,
                    "keywords_es": keywords_es,
                    "fallback_keywords": fallback_keywords,
                    "duration": dur,
                    "audio_path": part_audio,
                }
            )
            offset += dur

        if not scene_audios:
            raise ValueError("No se pudo sintetizar audio para ninguna escena.")

        concat_txt = os.path.join(work_dir, f"{prefix}_audio_concat.txt")
        with open(concat_txt, "w", encoding="utf-8") as f:
            for p in scene_audios:
                f.write(f"file '{p}'\n")

        audio_full_path = os.path.abspath(os.path.join(work_dir, f"{prefix}_audio_full.mp3"))
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_txt,
            "-c",
            "copy",
            audio_full_path,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            raise RuntimeError(f"Error concatenando audios de escenas: {res.stderr.strip()}")

        subs_full_path = os.path.abspath(os.path.join(work_dir, f"{prefix}_subs_full.srt"))
        with open(subs_full_path, "w", encoding="utf-8") as f:
            f.write(_cues_to_srt(all_cues))

        return audio_full_path, subs_full_path, scene_timings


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
