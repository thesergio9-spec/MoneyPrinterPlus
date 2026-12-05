#!/usr/bin/env python3
"""Automatic free-model failover router for OpenCode and Hermes Agent."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
OPENCODE_CONFIG_PATH = "/root/.config/opencode/opencode.jsonc"
HERMES_BIN = shutil.which("hermes") or "/root/.local/bin/hermes"
OPENCODE_BIN = shutil.which("opencode") or "/usr/bin/opencode"
CLI_PYTHON = os.path.join(ROOT_DIR, "venv", "bin", "python")

PREFERRED_OPENCODE_FREE = [
    "opencode/deepseek-v4.1-flash-free",
    "opencode/mimo-v2.6-flash-free",
    "opencode/nemotron-3.5-super-vl-free",
    "opencode/nemotron-3.5-lightning-free",
    "opencode/flint-40b-free",
    "opencode/hy4-flash-free",
    "opencode/big-pickle",
]


def discover_free_opencode_models() -> list[str]:
    """Return ordered list of available free OpenCode models."""
    res = subprocess.run([OPENCODE_BIN, "models"], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=15)
    raw = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    free_models = [m for m in raw if m.endswith("-free") or m.endswith("big-pickle")]
    ordered: list[str] = []
    for pref in PREFERRED_OPENCODE_FREE:
        if pref in free_models and pref not in ordered:
            ordered.append(pref)
    for m in free_models:
        if m not in ordered:
            ordered.append(m)
    return ordered or list(PREFERRED_OPENCODE_FREE)


def _strip_jsonc_comments(text: str) -> str:
    return re.sub(r"(?m)^\s*//.*$", "", text)


def _update_opencode_default_model(model: str) -> None:
    if not os.path.exists(OPENCODE_CONFIG_PATH):
        return
    with open(OPENCODE_CONFIG_PATH, "r", encoding="utf-8") as f:
        raw = f.read()
    data = json.loads(_strip_jsonc_comments(raw))
    data["model"] = model
    with open(OPENCODE_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


def _run_opencode_prompt(model: str, prompt: str, timeout_sec: int = 45) -> tuple[bool, str]:
    cmd = [OPENCODE_BIN, "run", "-m", model, "--dir", ROOT_DIR, prompt]
    try:
        res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        return False, "timeout"
    output = (res.stdout or "").strip()
    if res.returncode != 0 or not output:
        err = (res.stderr or output or f"exit {res.returncode}").strip()
        return False, err[:240]
    return True, output


def _run_hermes_prompt(prompt: str, timeout_sec: int = 60) -> tuple[bool, str]:
    if not os.path.exists(HERMES_BIN):
        return False, "hermes binary not found"
    cmd = [HERMES_BIN, "-z", prompt]
    try:
        res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=timeout_sec, cwd=ROOT_DIR)
    except subprocess.TimeoutExpired:
        return False, "timeout"
    output = (res.stdout or "").strip()
    if res.returncode != 0 or not output:
        err = (res.stderr or output or f"exit {res.returncode}").strip()
        return False, err[:240]
    return True, output


def _extract_package_json(text: str, topic: str) -> dict[str, Any] | None:
    candidates = [text.strip()]
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
    candidates.extend(fenced)
    brace_match = re.search(r"\{.*\}", text, flags=re.S)
    if brace_match:
        candidates.append(brace_match.group(0))

    for cand in candidates:
        try:
            obj = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        scenes_raw = obj.get("scenes")
        if not isinstance(scenes_raw, list):
            continue
        cleaned: list[dict[str, str]] = []
        for item in scenes_raw:
            if not isinstance(item, dict):
                continue
            t = str(item.get("text") or "").strip()
            k = str(item.get("keywords") or "").strip()
            kes = str(item.get("keywords_es") or "").strip()
            fb = str(item.get("fallback_keywords") or "").strip()
            if t and k:
                cleaned.append({
                    "text": t,
                    "keywords": k,
                    "keywords_es": kes,
                    "fallback_keywords": fb,
                })
        if len(cleaned) >= 3:
            title = str(obj.get("title") or topic).strip()
            description = str(obj.get("description") or "").strip()
            raw_tags = obj.get("hashtags")
            if isinstance(raw_tags, list):
                hashtags = [str(x).strip() for x in raw_tags if str(x).strip()]
            elif isinstance(raw_tags, str):
                hashtags = [x.strip() for x in raw_tags.split() if x.strip()]
            else:
                hashtags = []
            return {
                "title": title,
                "description": description,
                "hashtags": hashtags,
                "scenes": cleaned,
            }
    return None


def _write_and_sync_metadata(
    video_path: str,
    nextcloud_path: str | None,
    pkg: dict[str, Any],
    topic: str,
) -> tuple[str | None, str | None]:
    if not video_path:
        return None, None
    meta_local = os.path.splitext(video_path)[0] + ".txt"
    tags_line = " ".join(
        t if t.startswith("#") else f"#{t}" for t in (pkg.get("hashtags") or [])
    )
    lines = [
        f"Tema: {topic}",
        f"Título: {pkg.get('title') or topic}",
        "",
        "Descripción:",
        pkg.get("description") or "",
        "",
        f"Hashtags: {tags_line}".strip(),
        "",
        "Guion por escenas:",
    ]
    for i, sc in enumerate(pkg.get("scenes") or [], start=1):
        lines.append(f"{i}. {sc.get('text', '')}")

    content = "\n".join(lines).strip() + "\n"
    with open(meta_local, "w", encoding="utf-8") as f:
        f.write(content)

    nc_meta_path = None
    if nextcloud_path:
        nc_meta = os.path.splitext(nextcloud_path)[0] + ".txt"
        try:
            shutil.copy2(meta_local, nc_meta)
            subprocess.run(["chown", "www-data:www-data", nc_meta], check=False)
            nc_dir = os.path.dirname(nc_meta)
            folder_name = os.path.basename(os.path.normpath(nc_dir))
            subprocess.run(
                [
                    "su",
                    "-s",
                    "/bin/bash",
                    "www-data",
                    "-c",
                    f'php /var/www/nextcloud/occ files:scan --path="/admin/files/{folder_name}"',
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            nc_meta_path = nc_meta
        except Exception:
            nc_meta_path = None
    return meta_local, nc_meta_path


def cmd_pick_model(args: argparse.Namespace) -> int:
    models = discover_free_opencode_models()
    tried: list[dict[str, Any]] = []
    selected: str | None = None

    for model in models:
        ok, out = _run_opencode_prompt(model, "Responde exactamente: OK", timeout_sec=25)
        healthy = ok and "OK" in out.upper()
        tried.append({"model": model, "ok": healthy, "detail": out[:120]})
        if healthy:
            selected = model
            break

    if not selected:
        payload = {"ok": False, "error": "Ningún modelo gratuito de OpenCode respondió.", "tried": tried}
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else payload["error"])
        return 1

    if args.update_opencode:
        _update_opencode_default_model(selected)

    payload = {
        "ok": True,
        "selected_model": selected,
        "opencode_updated": bool(args.update_opencode),
        "tried": tried,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"Modelo gratuito seleccionado: {selected}")
    return 0


def cmd_produce(args: argparse.Namespace) -> int:
    context_block = ""
    if getattr(args, "context", None):
        context_block = f"\nDatos e investigación verificada a incluir en el guion:\n{args.context.strip()}\n"

    prompt = (
        f"Tema del video corto vertical: {args.topic}\n"
        f"{context_block}"
        "Divide el video en 5 a 7 escenas cortas y coherentes. "
        "La escena 1 DEBE ser un gancho (hook) directo e intrigante de máximo 10 palabras.\n"
        "Responde UNICAMENTE con un objeto JSON válido (sin markdown ni explicaciones) "
        "con exactamente esta estructura:\n"
        '{"title": "título corto y atractivo para Shorts/Reels/TikTok (máx 70 caracteres)", '
        '"description": "descripción breve de 1-2 frases para publicar el video", '
        '"hashtags": ["#shorts", "#sabiasque", "#curiosidades", "#salud", "#viral"], '
        '"scenes": [{"text": "frase narrada en español natural de 8 a 14 palabras", '
        '"keywords": "2 o 3 palabras clave visuales en ingles muy concretas (nunca uses palabras ambiguas solas como mate)", '
        '"keywords_es": "2 o 3 palabras clave visuales en español para buscar video", '
        '"fallback_keywords": "sinonimo visual seguro en ingles de 2 o 3 palabras (ej. herbal tea cup, green tea pouring)"}]}\n'
        "Para temas culturales (ej. yerba mate) usa 'yerba mate' o 'mate tea' en keywords y 'yerba mate termo' en keywords_es."
    )

    models = discover_free_opencode_models()
    tried: list[dict[str, Any]] = []
    pkg: dict[str, Any] | None = None
    agent_used: str | None = None
    model_used: str | None = None

    for model in models:
        ok, out = _run_opencode_prompt(model, prompt, timeout_sec=45)
        parsed = _extract_package_json(out, args.topic) if ok else None
        tried.append({"agent": "opencode", "model": model, "ok": bool(parsed), "detail": out[:120]})
        if parsed:
            pkg = parsed
            agent_used = "opencode"
            model_used = model
            break

    if not pkg:
        ok, out = _run_hermes_prompt(prompt, timeout_sec=60)
        parsed = _extract_package_json(out, args.topic) if ok else None
        tried.append({"agent": "hermes", "model": "hermes-default-with-fallback", "ok": bool(parsed), "detail": out[:120]})
        if parsed:
            pkg = parsed
            agent_used = "hermes"
            model_used = "hermes-default-with-fallback"

    if not pkg:
        payload = {"ok": False, "error": "Ni OpenCode ni Hermes pudieron generar escenas JSON válidas.", "tried": tried}
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else payload["error"])
        return 1

    scenes = pkg["scenes"]
    tmp_file = tempfile.NamedTemporaryFile("w", suffix=".json", prefix="mpp_scenes_", delete=False, encoding="utf-8")
    try:
        json.dump({"scenes": scenes}, tmp_file, ensure_ascii=False, indent=2)
        tmp_file.close()

        gen_cmd = [
            CLI_PYTHON,
            os.path.join(ROOT_DIR, "cli.py"),
            "generate",
            "--scenes-file",
            tmp_file.name,
            "--json",
        ]
        if args.voice:
            gen_cmd.extend(["--voice", args.voice])
        if args.resource_provider:
            gen_cmd.extend(["--resource-provider", args.resource_provider])
        if args.output:
            gen_cmd.extend(["--output", args.output])

        gen_res = subprocess.run(gen_cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, cwd=ROOT_DIR)
    finally:
        if os.path.exists(tmp_file.name):
            os.remove(tmp_file.name)

    gen_json = None
    try:
        gen_json = json.loads(gen_res.stdout)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}\s*$", gen_res.stdout or "")
        if m:
            try:
                gen_json = json.loads(m.group(0))
            except json.JSONDecodeError:
                gen_json = None

    if gen_json is None:
        payload = {
            "ok": False,
            "error": f"cli.py generate falló: {(gen_res.stderr or gen_res.stdout).strip()[:300]}",
            "agent_used": agent_used,
            "model_used": model_used,
            "tried": tried,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else payload["error"])
        return 1

    meta_local, meta_nc = _write_and_sync_metadata(
        gen_json.get("video_path", ""),
        gen_json.get("nextcloud_path"),
        pkg,
        args.topic,
    )

    gen_json["agent_used"] = agent_used
    gen_json["model_used"] = model_used
    gen_json["title"] = pkg["title"]
    gen_json["description"] = pkg["description"]
    gen_json["hashtags"] = pkg["hashtags"]
    gen_json["metadata_path"] = meta_local
    gen_json["nextcloud_metadata_path"] = meta_nc
    gen_json["scenes"] = scenes
    gen_json["models_tried"] = len(tried)

    if args.json:
        print(json.dumps(gen_json, ensure_ascii=False, indent=2))
    else:
        print(f"Video listo ({agent_used}/{model_used}): {gen_json.get('video_path')}")
        if meta_nc:
            print(f"Metadata Nextcloud: {meta_nc}")
    return 0 if gen_json.get("ok") else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent_router.py", description="Router automático de modelos gratuitos.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_pick = sub.add_parser("pick-model", help="Detecta el primer modelo gratuito sano de OpenCode.")
    p_pick.add_argument("--update-opencode", action="store_true", help="Actualiza opencode.jsonc con el modelo sano.")
    p_pick.add_argument("--json", action="store_true")

    p_prod = sub.add_parser("produce", help="Genera escenas + metadatos con failover automático y renderiza el video.")
    p_prod.add_argument("--topic", required=True, help="Tema del video.")
    p_prod.add_argument("--context", help="Datos reales o investigación web previa para enriquecer el guion.")
    p_prod.add_argument("--voice")
    p_prod.add_argument("--resource-provider", choices=["local", "pexels", "pixabay", "wikimedia"])
    p_prod.add_argument("--output")
    p_prod.add_argument("--json", action="store_true")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "pick-model":
        return cmd_pick_model(args)
    if args.command == "produce":
        return cmd_produce(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
