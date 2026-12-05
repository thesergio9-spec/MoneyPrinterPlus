#!/usr/bin/env python3
"""Headless CLI and agent-first entrypoint for MoneyPrinterPlus."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
from typing import Any

import yaml

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from tools.telemetry import format_telemetry_line, read_device_telemetry

CONFIG_PATH = os.path.join(ROOT_DIR, "config", "config.yml")
CONFIG_EXAMPLE_PATH = os.path.join(ROOT_DIR, "config", "config.example.yml")
WORK_DIR = os.path.join(ROOT_DIR, "work")
FINAL_DIR = os.path.join(ROOT_DIR, "final")
FONTS_DIR = os.path.join(ROOT_DIR, "fonts")

PLACEHOLDER_VALUES = {
    "",
    "API_KEY",
    "YOUR_API_KEY",
    "YOUR_SK_KEY",
    "SERVICE_REGION",
    "SPEECH_KEY",
    "ACCESS_KEY_ID",
    "ACCESS_KEY_SECRET",
    "APP_KEY",
}


def _is_configured_value(value: Any) -> bool:
    if value is None:
        return False
    text = str(value).strip()
    return bool(text) and text not in PLACEHOLDER_VALUES


def load_config() -> dict[str, Any]:
    if not os.path.exists(CONFIG_PATH) and os.path.exists(CONFIG_EXAMPLE_PATH):
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        shutil.copyfile(CONFIG_EXAMPLE_PATH, CONFIG_PATH)
    if not os.path.exists(CONFIG_PATH):
        return {}
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data


def save_config(cfg: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)


def ensure_cli_defaults(cfg: dict[str, Any]) -> dict[str, Any]:
    cli_cfg = cfg.setdefault("cli", {})
    cli_cfg.setdefault("llm_provider", "agent")
    cli_cfg.setdefault("resource_provider", "local")
    cli_cfg.setdefault("local_videos_dir", os.path.join(ROOT_DIR, "resource"))
    cli_cfg.setdefault("tts_provider", "edge-tts")
    cli_cfg.setdefault("voice", "es-MX-JorgeNeural")
    cli_cfg.setdefault("rate", "+0%")
    cli_cfg.setdefault("video_size", "1080x1920")
    cli_cfg.setdefault("fps", 30)
    cli_cfg.setdefault("subtitles", True)
    cli_cfg.setdefault("nextcloud_dir", "")
    cli_cfg.setdefault("nextcloud_user", "admin")
    default_bgm = os.path.join(ROOT_DIR, "bgmusic", "1.mp3")
    cli_cfg.setdefault("bg_music", default_bgm if os.path.exists(default_bgm) else "")
    cli_cfg.setdefault("bg_volume", 0.12)
    return cli_cfg


def run_doctor(as_json: bool) -> int:
    cfg = load_config()
    cli_cfg = ensure_cli_defaults(cfg)

    from services.video.cli_video_service import hw_vaapi_available

    checks = {
        "python3": sys.version.split()[0],
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "ffprobe": bool(shutil.which("ffprobe")),
        "edge_tts": importlib.util.find_spec("edge_tts") is not None,
        "yaml": True,
        "config_exists": os.path.exists(CONFIG_PATH),
        "hw_vaapi_ready": hw_vaapi_available(),
    }

    llm_provider = cli_cfg.get("llm_provider") or cfg.get("llm", {}).get("provider", "agent")
    resource_provider = cli_cfg.get("resource_provider") or cfg.get("resource", {}).get("provider", "local")
    tts_provider = cli_cfg.get("tts_provider", "edge-tts")

    llm_section = cfg.get("llm", {}).get(llm_provider, {}) if llm_provider != "agent" else {}
    llm_ready = (
        llm_provider == "agent"
        or llm_provider == "Ollama"
        or _is_configured_value(llm_section.get("api_key"))
    )

    local_dir = cli_cfg.get("local_videos_dir", os.path.join(ROOT_DIR, "resource"))
    pexels_ready = _is_configured_value(cfg.get("resource", {}).get("pexels", {}).get("api_key"))
    pixabay_ready = _is_configured_value(cfg.get("resource", {}).get("pixabay", {}).get("api_key"))

    if resource_provider == "pexels":
        resource_ready = pexels_ready
    elif resource_provider == "pixabay":
        resource_ready = pixabay_ready
    elif resource_provider == "wikimedia":
        resource_ready = True
    else:
        resource_ready = os.path.isdir(local_dir)

    missing_config: list[str] = []
    if not llm_ready:
        missing_config.append(f"llm.{llm_provider}.api_key")
    if resource_provider == "pexels" and not pexels_ready:
        missing_config.append("resource.pexels.api_key")
    elif resource_provider == "pixabay" and not pixabay_ready:
        missing_config.append("resource.pixabay.api_key")

    onboarding_questions = [
        {
            "id": "llm_provider",
            "question": "¿Cómo generarás los guiones? (agent = el agente escribe el guion directamente sin API key extra; o elige OpenAI / DeepSeek / Ollama)",
            "flag": "--llm-provider",
            "default": llm_provider,
            "choices": ["agent", "OpenAI", "DeepSeek", "Ollama", "Moonshot"],
        },
        {
            "id": "resource_provider",
            "question": "¿De dónde saldrán los clips de fondo? (local = carpeta local; pixabay / pexels = con API key; wikimedia = gratis sin API key, también actúa como respaldo automático)",
            "flag": "--resource-provider",
            "default": resource_provider,
            "choices": ["local", "pixabay", "pexels", "wikimedia"],
        },
        {
            "id": "voice",
            "question": "¿Qué voz gratuita de Edge TTS prefieres? (ej. es-MX-JorgeNeural, es-MX-DaliaNeural, es-ES-AlvaroNeural, es-AR-ElenaNeural)",
            "flag": "--voice",
            "default": cli_cfg.get("voice", "es-MX-JorgeNeural"),
        },
        {
            "id": "video_size",
            "question": "¿Qué formato de video quieres por defecto? (1080x1920 vertical Shorts/Reels/TikTok, o 1920x1080 horizontal)",
            "flag": "--video-size",
            "default": cli_cfg.get("video_size", "1080x1920"),
            "choices": ["1080x1920", "1920x1080", "1080x1080"],
        },
        {
            "id": "subtitles",
            "question": "¿Quieres subtítulos quemados automáticamente sobre el video?",
            "flag": "--subtitles / --no-subtitles",
            "default": bool(cli_cfg.get("subtitles", True)),
        },
    ]

    ready_to_generate = bool(
        checks["ffmpeg"]
        and checks["ffprobe"]
        and checks["edge_tts"]
        and checks["config_exists"]
        and llm_ready
        and resource_ready
    )

    payload = {
        "ok": bool(checks["ffmpeg"] and checks["ffprobe"] and checks["edge_tts"]),
        "ready_to_generate": ready_to_generate,
        "checks": checks,
        "current_config": {
            "llm_provider": llm_provider,
            "llm_configured": llm_ready,
            "resource_provider": resource_provider,
            "resource_configured": resource_ready,
            "local_videos_dir": local_dir,
            "pexels_configured": pexels_ready,
            "pixabay_configured": pixabay_ready,
            "wikimedia_fallback": True,
            "tts_provider": tts_provider,
            "voice": cli_cfg.get("voice"),
            "rate": cli_cfg.get("rate"),
            "video_size": cli_cfg.get("video_size"),
            "fps": cli_cfg.get("fps"),
            "subtitles": cli_cfg.get("subtitles"),
        },
        "missing_config": missing_config,
        "onboarding_questions": onboarding_questions,
    }

    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("=== MoneyPrinterPlus CLI Doctor ===")
        for k, v in checks.items():
            print(f"  {k}: {v}")
        print(f"  ready_to_generate: {ready_to_generate}")
        if missing_config:
            print(f"  missing_config: {', '.join(missing_config)}")
    return 0 if payload["ok"] else 1


def _prompt(label: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    ans = input(f"{label}{suffix}: ").strip()
    return ans if ans else default


def run_configure(args: argparse.Namespace) -> int:
    cfg = load_config()
    cli_cfg = ensure_cli_defaults(cfg)

    if args.interactive:
        print("=== Configuración interactiva de MoneyPrinterPlus CLI ===")
        llm_p = _prompt("Proveedor LLM (agent/OpenAI/DeepSeek/Ollama/Moonshot)", str(cli_cfg["llm_provider"]))
        cli_cfg["llm_provider"] = llm_p
        if llm_p != "agent":
            cfg.setdefault("llm", {})["provider"] = llm_p
            sec = cfg["llm"].setdefault(llm_p, {})
            if llm_p != "Ollama":
                sec["api_key"] = _prompt(f"API key para {llm_p}", str(sec.get("api_key", "")))
            if llm_p in ("DeepSeek", "Ollama", "Azure"):
                sec["base_url"] = _prompt(f"Base URL para {llm_p}", str(sec.get("base_url", "")))
            sec["model_name"] = _prompt(f"Modelo para {llm_p}", str(sec.get("model_name", "")))

        res_p = _prompt("Proveedor de clips (local/pixabay/pexels/wikimedia)", str(cli_cfg["resource_provider"]))
        cli_cfg["resource_provider"] = res_p
        if res_p in ("pexels", "pixabay"):
            cfg.setdefault("resource", {})["provider"] = res_p
        if res_p == "pexels":
            psec = cfg["resource"].setdefault("pexels", {})
            psec["api_key"] = _prompt("Pexels API key", str(psec.get("api_key", "")))
        elif res_p == "pixabay":
            psec = cfg["resource"].setdefault("pixabay", {})
            psec["api_key"] = _prompt("Pixabay API key", str(psec.get("api_key", "")))
        elif res_p == "local":
            cli_cfg["local_videos_dir"] = _prompt("Carpeta de clips locales", str(cli_cfg["local_videos_dir"]))

        cli_cfg["voice"] = _prompt("Voz Edge TTS", str(cli_cfg["voice"]))
        cli_cfg["rate"] = _prompt("Velocidad de voz (ej. +0%, +10%)", str(cli_cfg["rate"]))
        cli_cfg["video_size"] = _prompt("Resolución (1080x1920 / 1920x1080)", str(cli_cfg["video_size"]))
        sub_ans = _prompt("¿Subtítulos quemados? (si/no)", "si" if cli_cfg["subtitles"] else "no").lower()
        cli_cfg["subtitles"] = sub_ans in ("s", "si", "sí", "y", "yes", "true", "1")
    else:
        if args.llm_provider:
            cli_cfg["llm_provider"] = args.llm_provider
            if args.llm_provider != "agent":
                cfg.setdefault("llm", {})["provider"] = args.llm_provider
        active_llm = args.llm_provider or cli_cfg.get("llm_provider", "agent")
        if active_llm != "agent":
            sec = cfg.setdefault("llm", {}).setdefault(active_llm, {})
            if args.llm_api_key is not None:
                sec["api_key"] = args.llm_api_key
            if args.llm_base_url is not None:
                sec["base_url"] = args.llm_base_url
            if args.llm_model is not None:
                sec["model_name"] = args.llm_model

        if args.resource_provider:
            cli_cfg["resource_provider"] = args.resource_provider
            if args.resource_provider in ("pexels", "pixabay"):
                cfg.setdefault("resource", {})["provider"] = args.resource_provider
        if args.pexels_api_key is not None:
            cfg.setdefault("resource", {}).setdefault("pexels", {})["api_key"] = args.pexels_api_key
        if args.pixabay_api_key is not None:
            cfg.setdefault("resource", {}).setdefault("pixabay", {})["api_key"] = args.pixabay_api_key
        if args.local_videos_dir is not None:
            cli_cfg["local_videos_dir"] = os.path.abspath(args.local_videos_dir)

        if args.tts_provider:
            cli_cfg["tts_provider"] = args.tts_provider
        if args.voice:
            cli_cfg["voice"] = args.voice
        if args.rate:
            cli_cfg["rate"] = args.rate
        if args.video_size:
            cli_cfg["video_size"] = args.video_size
        if args.fps is not None:
            cli_cfg["fps"] = args.fps
        if args.subtitles is not None:
            cli_cfg["subtitles"] = args.subtitles
        if args.nextcloud_dir is not None:
            cli_cfg["nextcloud_dir"] = os.path.abspath(args.nextcloud_dir) if args.nextcloud_dir else ""
        if args.nextcloud_user is not None:
            cli_cfg["nextcloud_user"] = args.nextcloud_user

    save_config(cfg)

    result = {"ok": True, "config_path": CONFIG_PATH, "cli": cli_cfg}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Configuración guardada en {CONFIG_PATH}")
    return 0


def run_voices(args: argparse.Namespace) -> int:
    from services.audio.edgetts_service import list_voices

    voices = list_voices(args.lang)
    if args.json:
        print(json.dumps({"ok": True, "count": len(voices), "voices": voices}, ensure_ascii=False, indent=2))
    else:
        for v in voices:
            print(f"{v['ShortName']:32s} {v['Locale']:10s} {v['Gender']}")
    return 0


def run_telemetry(as_json: bool) -> int:
    telemetry = read_device_telemetry()
    if as_json:
        print(json.dumps({"ok": True, "telemetry": telemetry}, ensure_ascii=False, indent=2))
    else:
        print(format_telemetry_line(telemetry))
        for k, v in telemetry.get("sensors_c", {}).items():
            print(f"  {k}: {v} °C")
    return 0


def _generate_script_with_llm(topic: str, language: str, length_sec: int, llm_provider: str) -> tuple[str, str]:
    from services.llm.llm_provider import get_llm_provider

    llm_service = get_llm_provider(llm_provider)
    content = llm_service.generate_content(topic, llm_service.topic_prompt_template, language, length_sec)
    keywords = llm_service.generate_content(content, prompt_template=llm_service.keyword_prompt_template)
    return str(content).strip(), str(keywords).strip()


def _download_stock_clips(provider: str, keywords: str, audio_duration: float, size: str, fps: int) -> list[str]:
    import streamlit as st

    w_s, h_s = size.lower().split("x", 1)
    w_i, h_i = int(w_s), int(h_s)
    layout = "portrait" if h_i > w_i else ("landscape" if w_i > h_i else "square")
    st.session_state = {
        "video_layout": layout,
        "video_size": size,
        "video_fps": fps,
        "video_segment_min_length": 3,
        "video_segment_max_length": 8,
        "video_language": "en",
        "enable_video_transition_effect": False,
        "video_transition_effect_duration": 1,
    }

    if provider == "pexels":
        from services.resource.pexels_service import PexelsService

        svc = PexelsService()
    elif provider == "pixabay":
        from services.resource.pixabay_service import PixabayService

        svc = PixabayService()
    else:
        raise ValueError(f"Proveedor de recursos no soportado: {provider}")

    import contextlib

    with contextlib.redirect_stdout(sys.stderr):
        videos, _ = svc.handle_video_resource(keywords, audio_duration, 20, False)
    return [v for v in (videos or []) if isinstance(v, str) and os.path.exists(v)]


def _download_wikimedia_clips(keywords: str, local_dir: str | None = None) -> list[str]:
    from services.resource.wikimedia_service import WikimediaService

    svc = WikimediaService(output_dir=local_dir)
    return svc.search_and_download(keywords)



def _sync_nextcloud(final_video: str, cli_cfg: dict[str, Any]) -> tuple[str | None, bool]:
    nc_dir = (cli_cfg.get("nextcloud_dir") or "").strip()
    nc_user = (cli_cfg.get("nextcloud_user") or "admin").strip()
    if not nc_dir:
        return None, False
    try:
        import subprocess

        os.makedirs(nc_dir, exist_ok=True)
        dst_nc = os.path.join(nc_dir, os.path.basename(final_video))
        shutil.copy2(final_video, dst_nc)
        subprocess.run(["chown", "www-data:www-data", dst_nc], check=False)
        folder_name = os.path.basename(os.path.normpath(nc_dir))
        scan_path = f"/{nc_user}/files/{folder_name}"
        res = subprocess.run(
            [
                "su",
                "-s",
                "/bin/bash",
                "www-data",
                "-c",
                f"php /var/www/nextcloud/occ files:scan --path=\"{scan_path}\"",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        return dst_nc, res.returncode == 0
    except Exception:
        return None, False


def _run_generate_scenes(args: argparse.Namespace, cfg: dict[str, Any], cli_cfg: dict[str, Any]) -> int:
    from services.audio.edgetts_service import EdgeTTSAudioService
    from services.resource.pixabay_direct import PixabayDirectService
    from services.resource.wikimedia_service import WikimediaService
    from services.video.cli_video_service import (
        collect_local_media,
        compose_scenes_video,
        get_media_duration,
        hw_vaapi_available,
    )

    with open(args.scenes_file, "r", encoding="utf-8") as f:
        raw_data = json.load(f)
    scenes = raw_data.get("scenes", raw_data) if isinstance(raw_data, dict) else raw_data
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("El archivo de escenas debe contener una lista no vacía.")

    voice = args.voice or cli_cfg.get("voice", "es-MX-JorgeNeural")
    rate = args.rate or cli_cfg.get("rate", "+0%")
    size = args.size or cli_cfg.get("video_size", "1080x1920")
    fps = args.fps if args.fps is not None else int(cli_cfg.get("fps", 30))
    use_subtitles = cli_cfg.get("subtitles", True) if args.subtitles is None else args.subtitles

    stamp = time.strftime("%Y%m%d_%H%M%S")
    os.makedirs(WORK_DIR, exist_ok=True)
    os.makedirs(FINAL_DIR, exist_ok=True)
    output_path = os.path.abspath(args.output or os.path.join(FINAL_DIR, f"video_{stamp}.mp4"))

    tts = EdgeTTSAudioService(voice=voice, rate=rate)
    audio_path, subtitle_path, scene_timings = tts.synthesize_scenes(scenes, WORK_DIR, f"cli_{stamp}")
    if not use_subtitles:
        subtitle_path = None

    res_provider = args.resource_provider or cli_cfg.get("resource_provider", "pixabay")
    pixabay_key = cfg.get("resource", {}).get("pexels" if res_provider == "pexels" else "pixabay", {}).get("api_key", "")
    local_dir = args.local_videos or cli_cfg.get("local_videos_dir", os.path.join(ROOT_DIR, "resource"))

    scene_clips: list[tuple[str, float]] = []
    scene_sources: list[str] = []
    used_pixabay_ids: set[int] = set()

    with tempfile.TemporaryDirectory(prefix="mpp_scene_clips_") as tmp_clips_dir:
        pixabay_svc = PixabayDirectService(pixabay_key, tmp_clips_dir) if (res_provider == "pixabay" and _is_configured_value(pixabay_key)) else None
        wiki_svc = WikimediaService(output_dir=tmp_clips_dir)
        local_pool = collect_local_media(local_dir) if res_provider == "local" else []

        for idx, st_info in enumerate(scene_timings):
            kw = st_info.get("keywords") or "abstract background"
            dur = float(st_info["duration"])
            clip_path: str | None = None
            source_tag = "none"

            if args.local_videos and local_pool:
                clip_path = local_pool[idx % len(local_pool)]
                source_tag = "local"
            elif pixabay_svc is not None:
                clip_path, vid_id = pixabay_svc.fetch_one_clip(
                    kw,
                    exclude_ids=used_pixabay_ids,
                    keywords_es=st_info.get("keywords_es", ""),
                    fallback_keywords=st_info.get("fallback_keywords", ""),
                )
                if clip_path and vid_id:
                    used_pixabay_ids.add(vid_id)
                    source_tag = "pixabay"

            if not clip_path and res_provider == "local" and local_pool:
                clip_path = local_pool[idx % len(local_pool)]
                source_tag = "local"

            if not clip_path:
                wiki_clips = wiki_svc.search_and_download(kw, max_items=1)
                if wiki_clips:
                    clip_path = wiki_clips[0]
                    source_tag = "wikimedia" if res_provider == "wikimedia" else "wikimedia (fallback)"

            if not clip_path:
                raise RuntimeError(f"No se pudo obtener clip para la escena {idx + 1} ({kw}).")

            scene_clips.append((clip_path, dur))
            scene_sources.append(source_tag)

        bgm = None if getattr(args, "no_bg_music", False) else (args.bg_music or cli_cfg.get("bg_music") or None)
        bgv = args.bg_volume if args.bg_volume is not None else float(cli_cfg.get("bg_volume", 0.12))
        final_video = compose_scenes_video(
            scene_clips=scene_clips,
            audio_path=audio_path,
            output_path=output_path,
            subtitle_path=subtitle_path,
            size=size,
            fps=fps,
            bg_music=bgm,
            bg_volume=bgv,
            fonts_dir=FONTS_DIR if os.path.isdir(FONTS_DIR) else None,
        )

    final_duration = get_media_duration(final_video)
    nextcloud_path, nextcloud_synced = _sync_nextcloud(final_video, cli_cfg)
    telemetry = read_device_telemetry()

    result = {
        "ok": True,
        "video_path": final_video,
        "audio_path": audio_path,
        "subtitle_path": subtitle_path,
        "duration_sec": round(final_duration, 2),
        "voice": voice,
        "size": size,
        "fps": fps,
        "scenes_count": len(scene_clips),
        "scenes_sources": scene_sources,
        "clips_used": len(scene_clips),
        "resource_used": ", ".join(sorted(set(scene_sources))),
        "encoder_mode": "h264_vaapi (Exynos HW)" if hw_vaapi_available() else "libx264 (CPU)",
        "nextcloud_path": nextcloud_path,
        "nextcloud_synced": nextcloud_synced,
        "telemetry": telemetry,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Video generado: {final_video} ({result[duration_sec]}s, {len(scene_clips)} escenas)")
        print(format_telemetry_line(telemetry))
    return 0


def run_generate(args: argparse.Namespace) -> int:
    from services.audio.edgetts_service import EdgeTTSAudioService
    import tempfile
    from services.video.cli_video_service import (
        collect_local_media,
        compose_scenes_video,
        compose_video,
        get_media_duration,
        hw_vaapi_available,
    )

    cfg = load_config()
    cli_cfg = ensure_cli_defaults(cfg)

    if getattr(args, "scenes_file", None):
        return _run_generate_scenes(args, cfg, cli_cfg)

    script_text = ""
    if args.script:
        script_text = args.script.strip()
    elif args.script_file:
        with open(args.script_file, "r", encoding="utf-8") as f:
            script_text = f.read().strip()

    keywords = (args.keywords or "").strip()
    if not script_text:
        if not args.topic:
            raise ValueError("Debes pasar --script, --script-file o --topic.")
        llm_provider = args.llm_provider or cli_cfg.get("llm_provider", "agent")
        if llm_provider == "agent":
            raise ValueError(
                "llm_provider='agent' requiere que el agente pase --script directamente (o configura --llm-provider OpenAI/DeepSeek/Ollama)."
            )
        script_text, auto_keywords = _generate_script_with_llm(args.topic, args.language, args.length, llm_provider)
        if not keywords:
            keywords = auto_keywords

    voice = args.voice or cli_cfg.get("voice", "es-MX-JorgeNeural")
    rate = args.rate or cli_cfg.get("rate", "+0%")
    size = args.size or cli_cfg.get("video_size", "1080x1920")
    fps = args.fps if args.fps is not None else int(cli_cfg.get("fps", 30))
    use_subtitles = cli_cfg.get("subtitles", True) if args.subtitles is None else args.subtitles

    stamp = time.strftime("%Y%m%d_%H%M%S")
    os.makedirs(WORK_DIR, exist_ok=True)
    os.makedirs(FINAL_DIR, exist_ok=True)

    audio_path = os.path.join(WORK_DIR, f"cli_audio_{stamp}.mp3")
    subtitle_path = os.path.join(WORK_DIR, f"cli_subs_{stamp}.ass") if use_subtitles else None
    output_path = os.path.abspath(args.output or os.path.join(FINAL_DIR, f"video_{stamp}.mp4"))

    tts = EdgeTTSAudioService(voice=voice, rate=rate)
    tts.synthesize(script_text, audio_path, subtitle_path)
    audio_duration = get_media_duration(audio_path)

    clips: list[str] = []
    resource_used = "local"
    local_dir = cli_cfg.get("local_videos_dir", os.path.join(ROOT_DIR, "resource"))
    query = keywords or (args.topic or "nature city technology")

    if args.local_videos:
        clips = collect_local_media(args.local_videos)
        resource_used = "local"
    else:
        res_provider = args.resource_provider or cli_cfg.get("resource_provider", "local")
        if res_provider in ("pexels", "pixabay"):
            try:
                clips = _download_stock_clips(res_provider, query, audio_duration, size, fps)
                resource_used = res_provider
            except Exception:
                clips = []
            if not clips:
                clips = _download_wikimedia_clips(query, local_dir=local_dir)
                resource_used = "wikimedia (fallback)"
        elif res_provider == "wikimedia":
            clips = _download_wikimedia_clips(query, local_dir=local_dir)
            resource_used = "wikimedia"
        else:
            clips = collect_local_media(local_dir)
            resource_used = "local"
            if not clips:
                clips = _download_wikimedia_clips(query, local_dir=local_dir)
                resource_used = "wikimedia (fallback)"

    if not clips:
        raise RuntimeError(
            "No hay clips disponibles ni en el proveedor configurado ni en el respaldo de Wikimedia Commons."
        )

    bgm = None if getattr(args, "no_bg_music", False) else (args.bg_music or cli_cfg.get("bg_music") or None)
    bgv = args.bg_volume if args.bg_volume is not None else float(cli_cfg.get("bg_volume", 0.12))
    final_video = compose_video(
        video_paths=clips,
        audio_path=audio_path,
        output_path=output_path,
        subtitle_path=subtitle_path,
        size=size,
        fps=fps,
        bg_music=bgm,
        bg_volume=bgv,
        fonts_dir=FONTS_DIR if os.path.isdir(FONTS_DIR) else None,
    )
    final_duration = get_media_duration(final_video)
    nextcloud_path = None
    nextcloud_synced = False
    nc_dir = (cli_cfg.get("nextcloud_dir") or "").strip()
    nc_user = (cli_cfg.get("nextcloud_user") or "admin").strip()
    if nc_dir:
        try:
            import subprocess

            os.makedirs(nc_dir, exist_ok=True)
            dst_nc = os.path.join(nc_dir, os.path.basename(final_video))
            shutil.copy2(final_video, dst_nc)
            subprocess.run(["chown", "www-data:www-data", dst_nc], check=False)
            folder_name = os.path.basename(os.path.normpath(nc_dir))
            scan_path = f"/{nc_user}/files/{folder_name}"
            res = subprocess.run(
                [
                    "su",
                    "-s",
                    "/bin/bash",
                    "www-data",
                    "-c",
                    f"php /var/www/nextcloud/occ files:scan --path=\"{scan_path}\"",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            nextcloud_path = dst_nc
            nextcloud_synced = res.returncode == 0
        except Exception:
            nextcloud_synced = False

    telemetry = read_device_telemetry()

    result = {
        "ok": True,
        "video_path": final_video,
        "audio_path": audio_path,
        "subtitle_path": subtitle_path,
        "duration_sec": round(final_duration, 2),
        "voice": voice,
        "size": size,
        "fps": fps,
        "clips_used": len(clips),
        "resource_used": resource_used,
        "encoder_mode": "h264_vaapi (Exynos HW)" if hw_vaapi_available() else "libx264 (CPU)",
        "nextcloud_path": nextcloud_path,
        "nextcloud_synced": nextcloud_synced,
        "telemetry": telemetry,
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Video generado: {final_video} ({result['duration_sec']}s, fuente: {resource_used})")
        print(format_telemetry_line(telemetry))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="MoneyPrinterPlus CLI headless para uso directo por terminal y agentes.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Verifica entorno, dependencias y configuración pendiente.")
    p_doc.add_argument("--json", action="store_true", help="Imprime salida estructurada en JSON.")

    p_cfg = sub.add_parser("configure", help="Configura el proyecto interactivamente o por flags.")
    p_cfg.add_argument("--interactive", action="store_true", help="Asistente interactivo en terminal.")
    p_cfg.add_argument("--llm-provider", choices=["agent", "OpenAI", "DeepSeek", "Ollama", "Moonshot"])
    p_cfg.add_argument("--llm-api-key")
    p_cfg.add_argument("--llm-base-url")
    p_cfg.add_argument("--llm-model")
    p_cfg.add_argument("--resource-provider", choices=["local", "pexels", "pixabay", "wikimedia"])
    p_cfg.add_argument("--pexels-api-key")
    p_cfg.add_argument("--pixabay-api-key")
    p_cfg.add_argument("--local-videos-dir")
    p_cfg.add_argument("--tts-provider", choices=["edge-tts"])
    p_cfg.add_argument("--voice")
    p_cfg.add_argument("--rate")
    p_cfg.add_argument("--video-size")
    p_cfg.add_argument("--fps", type=int)
    p_cfg.add_argument("--subtitles", dest="subtitles", action="store_true", default=None)
    p_cfg.add_argument("--no-subtitles", dest="subtitles", action="store_false")
    p_cfg.add_argument("--nextcloud-dir", help="Carpeta local de Nextcloud para sincronizar videos terminados.")
    p_cfg.add_argument("--nextcloud-user", help="Usuario Nextcloud dueño de la carpeta (default: admin).")
    p_cfg.add_argument("--json", action="store_true")

    p_voices = sub.add_parser("voices", help="Lista voces gratuitas disponibles en Edge TTS.")
    p_voices.add_argument("--lang", default=None, help="Prefijo de idioma, ej. es, es-MX, en.")
    p_voices.add_argument("--json", action="store_true")

    p_tel = sub.add_parser("telemetry", help="Muestra telemetría térmica y carga del dispositivo.")
    p_tel.add_argument("--json", action="store_true")

    p_gen = sub.add_parser("generate", help="Genera un video MP4 completo desde terminal.")
    p_gen.add_argument("--script", help="Texto/guion directo para narrar (ideal para agentes).")
    p_gen.add_argument("--script-file", help="Archivo .txt con el guion.")
    p_gen.add_argument("--scenes-file", help="Archivo JSON con lista de escenas [{text, keywords}].")
    p_gen.add_argument("--topic", help="Tema para generar el guion vía LLM configurado.")
    p_gen.add_argument("--keywords", help="Palabras clave en inglés para Pexels/Pixabay/Wikimedia.")
    p_gen.add_argument("--language", default="es", help="Idioma para generación con LLM (default: es).")
    p_gen.add_argument("--length", type=int, default=45, help="Duración objetivo en segundos para LLM.")
    p_gen.add_argument("--llm-provider", help="Override de proveedor LLM.")
    p_gen.add_argument("--resource-provider", choices=["local", "pexels", "pixabay", "wikimedia"], help="Override puntual del proveedor de clips.")
    p_gen.add_argument("--local-videos", help="Archivo o carpeta con clips/imágenes locales.")
    p_gen.add_argument("--voice", help="Voz Edge TTS (ej. es-MX-JorgeNeural).")
    p_gen.add_argument("--rate", help="Velocidad Edge TTS (ej. +0%, +10%).")
    p_gen.add_argument("--size", help="Resolución WxH (ej. 1080x1920).")
    p_gen.add_argument("--fps", type=int, help="FPS del video.")
    p_gen.add_argument("--subtitles", dest="subtitles", action="store_true", default=None)
    p_gen.add_argument("--no-subtitles", dest="subtitles", action="store_false")
    p_gen.add_argument("--bg-music", help="Ruta a audio de música de fondo opcional.")
    p_gen.add_argument("--no-bg-music", action="store_true", help="Desactiva música de fondo.")
    p_gen.add_argument("--bg-volume", type=float, default=None, help="Volumen relativo de música de fondo.")
    p_gen.add_argument("--output", help="Ruta de salida del MP4 final.")
    p_gen.add_argument("--json", action="store_true")

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "doctor":
            return run_doctor(args.json)
        if args.command == "configure":
            return run_configure(args)
        if args.command == "voices":
            return run_voices(args)
        if args.command == "telemetry":
            return run_telemetry(args.json)
        if args.command == "generate":
            return run_generate(args)
        parser.print_help()
        return 1
    except Exception as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
