#!/usr/bin/env python3
"""Automatic free-model failover router for OpenCode and Hermes Agent."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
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
    res = subprocess.run([OPENCODE_BIN, "models"], capture_output=True, text=True, check=False, timeout=15)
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


def _run_opencode_prompt(model: str, prompt: str, timeout_sec: int = 35) -> tuple[bool, str]:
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


def _extract_script_json(text: str) -> dict[str, str] | None:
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
        if isinstance(obj, dict) and isinstance(obj.get("script"), str) and obj["script"].strip():
            kw = str(obj.get("keywords") or "nature technology").strip()
            return {"script": obj["script"].strip(), "keywords": kw}
    return None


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
    prompt = (
        f"Tema del video corto: {args.topic}\n"
        "Responde UNICAMENTE con un objeto JSON válido (sin texto adicional ni explicaciones) "
        'con exactamente estas dos claves:\n'
        '{"script": "guion narrado en español natural de 35 a 55 palabras, directo y atractivo", '
        '"keywords": "3 palabras clave en ingles separadas por espacio para buscar clips de video"}'
    )

    models = discover_free_opencode_models()
    tried: list[dict[str, Any]] = []
    parsed: dict[str, str] | None = None
    agent_used: str | None = None
    model_used: str | None = None

    for model in models:
        ok, out = _run_opencode_prompt(model, prompt, timeout_sec=35)
        data = _extract_script_json(out) if ok else None
        tried.append({"agent": "opencode", "model": model, "ok": bool(data), "detail": out[:120]})
        if data:
            parsed = data
            agent_used = "opencode"
            model_used = model
            break

    if not parsed:
        ok, out = _run_hermes_prompt(prompt, timeout_sec=60)
        data = _extract_script_json(out) if ok else None
        tried.append({"agent": "hermes", "model": "hermes-default-with-fallback", "ok": bool(data), "detail": out[:120]})
        if data:
            parsed = data
            agent_used = "hermes"
            model_used = "hermes-default-with-fallback"

    if not parsed:
        payload = {"ok": False, "error": "Ni OpenCode ni Hermes pudieron generar el guion JSON.", "tried": tried}
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else payload["error"])
        return 1

    gen_cmd = [
        CLI_PYTHON,
        os.path.join(ROOT_DIR, "cli.py"),
        "generate",
        "--script",
        parsed["script"],
        "--keywords",
        parsed["keywords"],
        "--json",
    ]
    if args.voice:
        gen_cmd.extend(["--voice", args.voice])
    if args.resource_provider:
        gen_cmd.extend(["--resource-provider", args.resource_provider])
    if args.output:
        gen_cmd.extend(["--output", args.output])

    gen_res = subprocess.run(gen_cmd, capture_output=True, text=True, check=False, cwd=ROOT_DIR)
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

    gen_json["agent_used"] = agent_used
    gen_json["model_used"] = model_used
    gen_json["script"] = parsed["script"]
    gen_json["keywords"] = parsed["keywords"]
    gen_json["models_tried"] = len(tried)

    if args.json:
        print(json.dumps(gen_json, ensure_ascii=False, indent=2))
    else:
        print(f"Video listo ({agent_used}/{model_used}): {gen_json.get('video_path')}")
        if gen_json.get("nextcloud_path"):
            print(f"Nextcloud: {gen_json.get('nextcloud_path')} (synced={gen_json.get('nextcloud_synced')})")
    return 0 if gen_json.get("ok") else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent_router.py", description="Router automático de modelos gratuitos.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_pick = sub.add_parser("pick-model", help="Detecta el primer modelo gratuito sano de OpenCode.")
    p_pick.add_argument("--update-opencode", action="store_true", help="Actualiza opencode.jsonc con el modelo sano.")
    p_pick.add_argument("--json", action="store_true")

    p_prod = sub.add_parser("produce", help="Genera guion con failover automático y renderiza el video.")
    p_prod.add_argument("--topic", required=True, help="Tema del video.")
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
