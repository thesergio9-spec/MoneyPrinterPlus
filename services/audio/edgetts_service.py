"""Free Edge TTS service with CapCut-style word-synced ASS subtitles and scene synthesis."""

from __future__ import annotations

import asyncio
import os
import subprocess
from typing import Any

import edge_tts

ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: CapCut,Lato Black,76,&H00FFFFFF,&H0000D7FF,&H00000000,&H80000000,-1,0,0,0,100,100,1,0,1,6,2,2,60,60,360,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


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


def _format_ass_timestamp(seconds: float) -> str:
    """Format seconds as ASS timestamp H:MM:SS.cs."""
    total_cs = max(0, int(round(seconds * 100)))
    hours, rem = divmod(total_cs, 360_000)
    minutes, rem = divmod(rem, 6_000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _fallback_word_timings(text: str, duration_sec: float) -> list[tuple[str, float, float]]:
    words = text.strip().split()
    if not words:
        return []
    weights = [max(1, len(w)) for w in words]
    total_w = sum(weights)
    timings: list[tuple[str, float, float]] = []
    cursor = 0.0
    for idx, (w, wt) in enumerate(zip(words, weights)):
        dur = duration_sec * (wt / total_w)
        end = duration_sec if idx == len(words) - 1 else cursor + dur
        timings.append((w, cursor, end))
        cursor = end
    return timings


def _build_capcut_ass_events(
    word_timings: list[tuple[str, float, float]],
    offset_sec: float,
    words_per_group: int = 3,
) -> list[str]:
    """Build CapCut-style 3-word ASS Dialogue lines highlighting the active word."""
    if not word_timings:
        return []

    events: list[str] = []
    for g_start in range(0, len(word_timings), words_per_group):
        group = word_timings[g_start : g_start + words_per_group]
        for active_idx, (_, w_start, w_end) in enumerate(group):
            t0 = offset_sec + w_start
            if active_idx + 1 < len(group):
                t1 = offset_sec + group[active_idx + 1][1]
            else:
                t1 = offset_sec + w_end
            if t1 <= t0:
                t1 = t0 + 0.12

            parts: list[str] = []
            for j, (word_txt, _, _) in enumerate(group):
                clean = word_txt.replace("{", "").replace("}", "")
                if j == active_idx:
                    parts.append(r"{\c&H0000D7FF&\fscx108\fscy108}" + clean + r"{\fscx100\fscy100\c&H00FFFFFF&}")
                else:
                    parts.append(r"{\c&H00FFFFFF&}" + clean)
            line_text = " ".join(parts)
            events.append(
                f"Dialogue: 0,{_format_ass_timestamp(t0)},{_format_ass_timestamp(t1)},CapCut,,0,0,0,,{line_text}"
            )
    return events


class EdgeTTSAudioService:
    """Synthesize speech and CapCut-style ASS subtitles via Microsoft Edge TTS."""

    def __init__(self, voice: str = "es-MX-JorgeNeural", rate: str = "+8%") -> None:
        self.voice = voice or "es-MX-JorgeNeural"
        self.rate = rate or "+8%"

    async def _synthesize_audio_async(
        self,
        text: str,
        audio_path: str,
    ) -> list[tuple[str, float, float]]:
        communicate = edge_tts.Communicate(text, self.voice, rate=self.rate, boundary="WordBoundary")
        os.makedirs(os.path.dirname(os.path.abspath(audio_path)), exist_ok=True)
        word_timings: list[tuple[str, float, float]] = []
        with open(audio_path, "wb") as audio_file:
            async for chunk in communicate.stream():
                ctype = chunk.get("type")
                if ctype == "audio":
                    audio_file.write(chunk["data"])
                elif ctype == "WordBoundary":
                    word = str(chunk.get("text") or "").strip()
                    off = float(chunk.get("offset") or 0) / 10_000_000.0
                    dur = float(chunk.get("duration") or 0) / 10_000_000.0
                    if word:
                        word_timings.append((word, off, off + max(0.08, dur)))
        return word_timings

    def synthesize(
        self,
        text: str,
        audio_path: str,
        subtitle_path: str | None = None,
    ) -> tuple[str, str | None]:
        """Generate MP3 audio and CapCut-style ASS subtitle file synchronously."""
        word_timings = asyncio.run(self._synthesize_audio_async(text, audio_path))
        if subtitle_path:
            os.makedirs(os.path.dirname(os.path.abspath(subtitle_path)), exist_ok=True)
            if not word_timings:
                duration = _probe_audio_duration(audio_path)
                word_timings = _fallback_word_timings(text, duration)
            events = _build_capcut_ass_events(word_timings, 0.0, words_per_group=3)
            with open(subtitle_path, "w", encoding="utf-8") as ass_file:
                ass_file.write(ASS_HEADER + "\n".join(events) + "\n")
        return audio_path, subtitle_path

    def synthesize_scenes(
        self,
        scenes: list[dict[str, Any]],
        work_dir: str,
        prefix: str,
    ) -> tuple[str, str, list[dict[str, Any]]]:
        """Synthesize each scene, concatenate audio, and build word-synced ASS."""
        os.makedirs(work_dir, exist_ok=True)
        scene_audios: list[str] = []
        scene_timings: list[dict[str, Any]] = []
        all_events: list[str] = []
        offset = 0.0

        for idx, scene in enumerate(scenes):
            text = str(scene.get("text") or "").strip()
            keywords = str(scene.get("keywords") or "").strip()
            keywords_es = str(scene.get("keywords_es") or "").strip()
            fallback_keywords = str(scene.get("fallback_keywords") or "").strip()
            if not text:
                continue
            part_audio = os.path.abspath(os.path.join(work_dir, f"{prefix}_scene_{idx:02d}.mp3"))
            word_timings = asyncio.run(self._synthesize_audio_async(text, part_audio))
            dur = _probe_audio_duration(part_audio)
            if not word_timings:
                word_timings = _fallback_word_timings(text, dur)
            all_events.extend(_build_capcut_ass_events(word_timings, offset, words_per_group=3))
            scene_audios.append(part_audio)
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

        subs_full_path = os.path.abspath(os.path.join(work_dir, f"{prefix}_subs_full.ass"))
        with open(subs_full_path, "w", encoding="utf-8") as f:
            f.write(ASS_HEADER + "\n".join(all_events) + "\n")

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
