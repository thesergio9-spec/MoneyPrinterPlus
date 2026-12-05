"""Headless FFmpeg video composition service with optional Exynos VA-API HW encoding."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from typing import Iterable

VIDEO_EXTENSIONS = (".mp4", ".mov", ".mkv", ".webm", ".avi")
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
SUBTITLE_STYLE = (
    "FontSize=10,Bold=1,PrimaryColour=&H00FFFFFF,"
    "OutlineColour=&H00000000,BorderStyle=1,Outline=1.2,Alignment=2,MarginV=45,MarginL=25,MarginR=25"
)

TVA_SOCKET_PATH = "/var/tva_sock/termux-va.sock"
TVA_MESA_LIB = "/opt/tva_mesa/usr/lib/aarch64-linux-gnu"
TVA_MESA_DRI = "/opt/tva_mesa/usr/lib/aarch64-linux-gnu/dri"
TVA_SHIM_SO = "/opt/tva_mesa/usr/lib/aarch64-linux-gnu/libtva_drm_shim_wayland.so"
TVA_DRV_SO = "/opt/tva_mesa/usr/lib/aarch64-linux-gnu/dri/termuxva_drv_video.so"


def hw_vaapi_available() -> bool:
    """Return True if termux-va Exynos VA-API hardware encoder is ready."""
    if os.environ.get("MPP_DISABLE_HW_ENCODE") == "1":
        return False
    return (
        os.path.exists(TVA_SOCKET_PATH)
        and os.path.exists("/dev/mali0")
        and os.path.exists(TVA_SHIM_SO)
        and os.path.exists(TVA_DRV_SO)
    )


def _hw_vaapi_env() -> dict[str, str]:
    env = os.environ.copy()
    existing_ld = env.get("LD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = f"{TVA_MESA_LIB}:{existing_ld}" if existing_ld else TVA_MESA_LIB
    env["LIBVA_DRIVERS_PATH"] = TVA_MESA_DRI
    env["LD_PRELOAD"] = TVA_SHIM_SO
    env["MESA_LOADER_DRIVER_OVERRIDE"] = "llvmpipe"
    env["LIBVA_DRIVER_NAME"] = "termuxva"
    env["TERMUX_VA_BRIDGE"] = "1"
    env["TERMUX_VA_GPU_BACKEND"] = "sw"
    env["TERMUX_VA_SOCKET"] = TVA_SOCKET_PATH
    return env


def _run_cmd(cmd: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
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
    return [
        os.path.abspath(os.path.join(source, name))
        for name in sorted(os.listdir(source))
        if name.lower().endswith(supported)
    ]


def _escape_filter_path(path: str) -> str:
    return path.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def _normalize_clip_exact(
    src_path: str,
    dst_path: str,
    width: int,
    height: int,
    fps: int,
    target_duration: float,
) -> float:
    vf_base = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},fps={fps},setsar=1,eq=contrast=1.03:saturation=1.06"
    )
    is_image = src_path.lower().endswith(IMAGE_EXTENSIONS)
    if is_image:
        pre_args = ["-loop", "1", "-t", f"{target_duration:.3f}", "-i", src_path]
    else:
        raw_dur = get_media_duration(src_path)
        if 0 < raw_dur < target_duration:
            pre_args = ["-stream_loop", "-1", "-i", src_path]
        else:
            pre_args = ["-i", src_path]

    if hw_vaapi_available():
        hw_cmd = [
            "ffmpeg",
            "-y",
            "-vaapi_device",
            "/dev/mali0",
            *pre_args,
            "-t",
            f"{target_duration:.3f}",
            "-an",
            "-vf",
            f"{vf_base},format=nv12,hwupload",
            "-c:v",
            "h264_vaapi",
            "-b:v",
            "5M",
            dst_path,
        ]
        try:
            _run_cmd(hw_cmd, env=_hw_vaapi_env())
            actual = get_media_duration(dst_path)
            return actual if actual > 0 else target_duration
        except Exception:
            pass

    sw_cmd = [
        "ffmpeg",
        "-y",
        *pre_args,
        "-t",
        f"{target_duration:.3f}",
        "-an",
        "-vf",
        f"{vf_base},format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        dst_path,
    ]
    _run_cmd(sw_cmd)
    actual = get_media_duration(dst_path)
    return actual if actual > 0 else target_duration


def _finalize_mux(
    concat_video_path: str,
    audio_path: str,
    output_path: str,
    target_dur: float,
    subtitle_path: str | None,
    bg_music: str | None,
    bg_volume: float,
    fonts_dir: str | None,
    tmpdir: str,
) -> str:
    mixed_audio_path = os.path.join(tmpdir, "mixed_audio.m4a")
    if bg_music and os.path.exists(bg_music):
        fade_start = max(0.2, target_dur - 0.45)
        duck_filter = (
            f"[0:a]volume=1.0,asplit=2[voice][sc];"
            f"[1:a]volume={bg_volume:.3f}[bgm];"
            f"[bgm][sc]sidechaincompress=threshold=0.03:ratio=4:attack=20:release=250[ducked];"
            f"[voice][ducked]amix=inputs=2:duration=first:dropout_transition=2,"
            f"afade=t=out:st={fade_start:.3f}:d=0.4[aout]"
        )
        try:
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
                    duck_filter,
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
        except Exception:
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
        is_ass = subtitle_path.lower().endswith(".ass")
        local_sub = os.path.join(tmpdir, "subs.ass" if is_ass else "subs.srt")
        shutil.copyfile(subtitle_path, local_sub)
        if is_ass:
            sub_filter = f"ass='{_escape_filter_path(local_sub)}'"
        else:
            sub_filter = f"subtitles='{_escape_filter_path(local_sub)}'"
            if fonts_dir and os.path.isdir(fonts_dir):
                sub_filter += f":fontsdir='{_escape_filter_path(fonts_dir)}'"
            sub_filter += f":force_style='{SUBTITLE_STYLE}'"

        rendered_hw = False
        if hw_vaapi_available():
            hw_cmd = [
                "ffmpeg",
                "-y",
                "-vaapi_device",
                "/dev/mali0",
                "-i",
                concat_video_path,
                "-i",
                audio_input,
                "-vf",
                f"{sub_filter},format=nv12,hwupload",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-t",
                f"{target_dur:.3f}",
                "-c:v",
                "h264_vaapi",
                "-b:v",
                "5M",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                output_path,
            ]
            try:
                _run_cmd(hw_cmd, env=_hw_vaapi_env())
                rendered_hw = True
            except Exception:
                rendered_hw = False

        if not rendered_hw:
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
            dur = _normalize_clip_exact(src, norm_path, width, height, fps, 5.0)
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

        return _finalize_mux(
            concat_video_path,
            audio_path,
            output_path,
            target_dur,
            subtitle_path,
            bg_music,
            bg_volume,
            fonts_dir,
            tmpdir,
        )


def compose_scenes_video(
    scene_clips: list[tuple[str, float]],
    audio_path: str,
    output_path: str,
    subtitle_path: str | None = None,
    size: str = "1080x1920",
    fps: int = 30,
    bg_music: str | None = None,
    bg_volume: float = 0.15,
    fonts_dir: str | None = None,
) -> str:
    """Compose final MP4 matching each scene clip to its exact narration duration."""
    if not scene_clips:
        raise ValueError("La lista de escenas/clips está vacía.")
    if not os.path.exists(audio_path):
        raise FileNotFoundError(f"Audio no encontrado: {audio_path}")

    width_s, height_s = size.lower().split("x", 1)
    width, height = int(width_s), int(height_s)
    audio_dur = get_media_duration(audio_path)
    target_dur = audio_dur + 0.2

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="mpp_scenes_") as tmpdir:
        concat_entries: list[str] = []
        for idx, (clip_path, scene_dur) in enumerate(scene_clips):
            if not os.path.exists(clip_path):
                raise FileNotFoundError(f"Clip de escena no encontrado: {clip_path}")
            norm_path = os.path.join(tmpdir, f"scene_{idx:03d}.mp4")
            dur = max(0.5, float(scene_dur))
            if idx == len(scene_clips) - 1:
                dur += 0.2
            _normalize_clip_exact(clip_path, norm_path, width, height, fps, dur)
            concat_entries.append(f"file '{norm_path}'")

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
                "-c",
                "copy",
                concat_video_path,
            ]
        )

        return _finalize_mux(
            concat_video_path,
            audio_path,
            output_path,
            target_dur,
            subtitle_path,
            bg_music,
            bg_volume,
            fonts_dir,
            tmpdir,
        )
