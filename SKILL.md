---
name: moneyprinterplus-cli
description: Genera Shorts/Reels estilo CapCut con investigación previa opcional (--context), título/descripción/hashtags en Nextcloud (.txt) y codificación por hardware Exynos (h264_vaapi).
---

# Skill: MoneyPrinterPlus CLI (Modo Directo)

## Cuándo usar cada herramienta
- **Shorts/Reels con clips reales (estilo CapCut):** usa esta skill (`moneyprinterplus-cli`).
- **Historias o explicaciones animadas con personajes:** delega a OpenCode usando la skill `stickman` (`/root/projects/stickman-studio`, ya acelerado con `h264_vaapi`).

## Reglas estrictas (OBLIGATORIAS)
1. **Investigación previa opcional (máximo 1 búsqueda web):** si el tema requiere datos actuales o cifras reales, haz 1 `web_search` rápido (máx 3–5 datos concretos) y pásalos en `--context`.
2. **Ejecuta ÚNICAMENTE este comando para producir:**
   ```bash
   /root/projects/MoneyPrinterPlus/venv/bin/python /root/projects/MoneyPrinterPlus/agent_router.py produce --topic "<TEMA>" --context "<DATOS_OPCIONALES>" --json
   ```
   *(Omite `--context` si no hiciste búsqueda web. Si el usuario pide un nombre específico, añade `--output /root/projects/MoneyPrinterPlus/final/<nombre>.mp4`.)*
3. **NO hagas verificaciones extra ni post-procesado:**
   - **PROHIBIDO** usar `vision_analyze`, extraer frames con `ffmpeg`, correr `tesseract`, `silencedetect`, `volumedetect` o re-encodear el video.
   - **PROHIBIDO** modificar `cli.py`, `agent_router.py`, subtítulos o llamar a `skill_manage` sobre esta skill.
   - **PROHIBIDO** usar `--local-videos ./resource` salvo petición explícita del usuario.
4. **Al recibir `"ok": true`:** responde de inmediato al usuario con `video_path`, `nextcloud_path`, `nextcloud_metadata_path` (el `.txt` con título, descripción y hashtags), `encoder_mode`, `model_used`, `scenes_count` y `telemetry`, y **termina tu turno**.

## Comandos auxiliares (solo si el usuario los pide)
- Diagnóstico: `/root/projects/MoneyPrinterPlus/venv/bin/python /root/projects/MoneyPrinterPlus/cli.py doctor --json`
- Temperaturas: `/root/projects/MoneyPrinterPlus/venv/bin/python /root/projects/MoneyPrinterPlus/cli.py telemetry --json`
