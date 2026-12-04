"""Headless FFmpeg video composition service for CLI and agent workflows."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from typing import Iterable

VIDEO_EXTENSIONS = (".mp4", ".mov", ".mkv", ".webm", ".avi")
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")


def _run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd)}\n{res.stderr.strip()}")
    return res


def get_media_duration(path: str) -> float:
    """Return media duration in seconds via ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    try:
        return max(0.0, float(res.stdout.strip()))
    except (TypeError, ValueError):
        return 0.0


def collect_local_media(source: str) -> list[str]:
    """Collect supported video/image paths from a file or directory."""
    if os.path.isfile(source):
        return [os.path.abspath(source)]
    if not os.path.isdir(source):
        return []
    supported = VIDEO_EXTENSIONS + IMAGE_EXTENSIONS
    files = [
        os.path.abspath(os.path.join(source, name))
        for name in sorted(os.listdir(source))
        if name.lower().endswith(supported)
    ]
    return files


def _escape_filter_path(path: str) -> str:
    return path.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def _normalize_clip(
    src_path: str,
    dst_path: str,
    width: int,
    height: int,
    fps: int,
    max_duration: float = 5.0,
) -> float:
    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},fps={fps},setsar=1,format=yuv420p"
    )
    is_image = src_path.lower().endswith(IMAGE_EXTENSIONS)
    if is_image:
        clip_dur = max_duration
        cmd = [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-t",
            f"{clip_dur:.3f}",
            "-i",
            src_path,
            "-an",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            dst_path,
        ]
    else:
        raw_dur = get_media_duration(src_path)
        clip_dur = min(raw_dur, max_duration) if raw_dur > 0 else max_duration
        cmd = [
            "ffmpeg",
            "-y",
            "-t",
            f"{clip_dur:.3f}",
            "-i",
            src_path,
            "-an",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            dst_path,
        ]
    _run_cmd(cmd)
    actual = get_media_duration(dst_path)
    return actual if actual > 0 else clip_dur


def compose_video(
    video_paths: Iterable[str],
    audio_path: str,
    output_path: str,
    subtitle_path: str | None = None,
    size: str = "1080x1920",
    fps: int = 30,
    bg_music: str | None = None,
    bg_volume: float = 0.15,
    fonts_dir: str | None = None,
) -> str:
    """Compose final MP4 from clips, narration audio, optional bg music, and optional SRT."""
    sources = [os.path.abspath(p) for p in video_paths if os.path.exists(p)]
    if not sources:
        raise ValueError("No se encontraron clips o imágenes válidas para componer el video.")
    if not os.path.exists(audio_path):
        raise FileNotFoundError(f"Audio no encontrado: {audio_path}")

    width_s, height_s = size.lower().split("x", 1)
    width, height = int(width_s), int(height_s)
    audio_dur = get_media_duration(audio_path)
    if audio_dur <= 0:
        raise RuntimeError(f"No se pudo determinar la duración del audio: {audio_path}")
    target_dur = audio_dur + 0.3

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="mpp_compose_") as tmpdir:
        normalized_clips: list[tuple[str, float]] = []
        for idx, src in enumerate(sources):
            norm_path = os.path.join(tmpdir, f"norm_{idx:03d}.mp4")
            dur = _normalize_clip(src, norm_path, width, height, fps)
            normalized_clips.append((norm_path, dur))

        concat_entries: list[str] = []
        accumulated = 0.0
        idx = 0
        while accumulated < target_dur:
            clip_path, clip_dur = normalized_clips[idx % len(normalized_clips)]
            concat_entries.append(f"file '{clip_path}'")
            accumulated += max(0.5, clip_dur)
            idx += 1

        concat_list_path = os.path.join(tmpdir, "concat.txt")
        with open(concat_list_path, "w", encoding="utf-8") as f:
            f.write("\n".join(concat_entries) + "\n")

        concat_video_path = os.path.join(tmpdir, "video_track.mp4")
        _run_cmd(
            [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                concat_list_path,
                "-t",
                f"{target_dur:.3f}",
                "-c",
                "copy",
                concat_video_path,
            ]
        )

        mixed_audio_path = os.path.join(tmpdir, "mixed_audio.m4a")
        if bg_music and os.path.exists(bg_music):
            _run_cmd(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    audio_path,
                    "-stream_loop",
                    "-1",
                    "-i",
                    bg_music,
                    "-filter_complex",
                    (
                        f"[0:a]volume=1.0[voice];"
                        f"[1:a]volume={bg_volume:.3f}[bgm];"
                        f"[voice][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]"
                    ),
                    "-map",
                    "[aout]",
                    "-t",
                    f"{target_dur:.3f}",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    mixed_audio_path,
                ]
            )
            audio_input = mixed_audio_path
        else:
            audio_input = audio_path

        has_subs = bool(subtitle_path and os.path.exists(subtitle_path) and os.path.getsize(subtitle_path) > 0)
        if has_subs:
            local_srt = os.path.join(tmpdir, "subs.srt")
            shutil.copyfile(subtitle_path, local_srt)
            sub_filter = f"subtitles='{_escape_filter_path(local_srt)}'"
            if fonts_dir and os.path.isdir(fonts_dir):
                sub_filter += f":fontsdir='{_escape_filter_path(fonts_dir)}'"
            sub_filter += (
                ":force_style='FontSize=14,PrimaryColour=&H00FFFFFF,"
                "OutlineColour=&H00000000,BorderStyle=1,Outline=2,Alignment=2,MarginV=40'"
            )
            _run_cmd(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    concat_video_path,
                    "-i",
                    audio_input,
                    "-vf",
                    sub_filter,
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-t",
                    f"{target_dur:.3f}",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-shortest",
                    output_path,
                ]
            )
        else:
            _run_cmd(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    concat_video_path,
                    "-i",
                    audio_input,
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-t",
                    f"{target_dur:.3f}",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-shortest",
                    output_path,
                ]
            )

    return os.path.abspath(output_path)
