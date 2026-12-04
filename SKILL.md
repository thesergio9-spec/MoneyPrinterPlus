---
name: moneyprinterplus-cli
description: Instala, diagnostica, configura interactivamente con el usuario por terminal y genera videos MP4 con MoneyPrinterPlus en modo headless usando Edge TTS gratuito y FFmpeg.
---

# Skill: MoneyPrinterPlus CLI (Agent-First)

## Cuándo usarla
Cuando el usuario quiera instalar, configurar o generar videos cortos/verticales o horizontales desde terminal usando este repositorio.

## Procedimiento paso a paso

1. **Instalación inicial**
   Si no existe `./venv` o falla algún módulo:
   ```bash
   ./install_cli.sh
   ```

2. **Diagnóstico y detección de preguntas**
   ```bash
   ./venv/bin/python cli.py doctor --json
   ```
   - Verifica que `ok` sea `true`.
   - Si `ready_to_generate` es `false` o es la primera vez que se configura, presenta al usuario las preguntas de `onboarding_questions` (en español, claras y concisas).

3. **Aplicar configuración**
   Traduce las respuestas del usuario a `cli.py configure ... --json` (o ejecuta `./venv/bin/python cli.py configure --interactive` si el usuario está en terminal directa).

4. **Generar video**
   - Si `llm_provider == "agent"`, redacta tú mismo el guion y ejecútalo con:
     ```bash
     ./venv/bin/python cli.py generate --script "<GUION>" --json
     ```
   - Devuelve al usuario la ruta final del `.mp4` (`video_path`) y la duración (`duration_sec`).

## Respaldo y telemetría
- Si Pixabay/Pexels/local no encuentran clips, `generate` usa automáticamente **Wikimedia Commons** sin API key.
- Cada ejecución de `generate --json` incluye el bloque `telemetry` con las temperaturas del dispositivo; también está disponible `./venv/bin/python cli.py telemetry --json`.

## División de roles (Hermes Agent + OpenCode)
- **Hermes Agent (Productor / Orquestador):** recibe el tema (terminal, WhatsApp o cron), investiga si hace falta, define el enfoque y entrega al usuario el resultado final en Nextcloud (`Videos_AI`) + telemetría.
- **OpenCode (Guionista + Ejecutor técnico):** redacta el guion en español MX para subtítulos cortos, ejecuta `cli.py generate` o `./venv/bin/python agent_router.py produce --topic "..." --json` y reintenta/corrige si hay algún fallo.

## Failover automático de modelos gratuitos
Usa `./venv/bin/python agent_router.py pick-model --update-opencode --json` para seleccionar automáticamente el primer modelo gratuito sano de OpenCode, o `./venv/bin/python agent_router.py produce --topic "..." --json` para generar el guion con failover entre modelos gratuitos de OpenCode y respaldo en Hermes.
