# MoneyPrinterPlus CLI — Guía para Agentes y Modelos

Este fork está adaptado para operar **100% por terminal (headless)** sin Streamlit y con soporte nativo para **Edge TTS gratuito** y generación de guiones directa por agente (`llm_provider: agent`).

## Flujo obligatorio de instalación y onboarding

Cuando un agente o modelo abra este repositorio por primera vez:

1. **Instalar dependencias headless (si no existe `venv/` o falta `edge_tts`):**
   ```bash
   ./install_cli.sh
   ```

2. **Ejecutar diagnóstico estructurado:**
   ```bash
   ./venv/bin/python cli.py doctor --json
   ```

3. **Hacer las preguntas de onboarding al usuario:**
   - Lee `missing_config` y `onboarding_questions` de la salida JSON de `doctor`.
   - Hazle esas preguntas al usuario en español por terminal/chat antes de generar el primer video (al menos: proveedor de guiones `agent` vs API LLM, origen de clips `local`/`pexels`/`pixabay`, voz de Edge TTS, resolución `1080x1920` o `1920x1080`, y subtítulos sí/no).
   - Si el usuario quiere elegir voz, puedes listar opciones con:
     ```bash
     ./venv/bin/python cli.py voices --lang es --json
     ```

4. **Guardar la configuración con flags no-interactivos:**
   ```bash
   ./venv/bin/python cli.py configure \
     --llm-provider agent \
     --resource-provider local \
     --local-videos-dir ./resource \
     --voice es-MX-JorgeNeural \
     --video-size 1080x1920 \
     --subtitles \
     --json
   ```
   (Si el usuario eligió `pexels` o `pixabay`, añade `--pexels-api-key` o `--pixabay-api-key`. Si eligió `OpenAI`/`DeepSeek`/`Ollama`, añade `--llm-api-key`, `--llm-base-url`, `--llm-model`.)

5. **Generar videos desde el agente:**
   - **Modo agente directo (recomendado, sin API key extra):** el agente redacta el guion y lo pasa por `--script`:
     ```bash
     ./venv/bin/python cli.py generate \
       --script "Tu guion narrado aquí..." \
       --local-videos ./resource \
       --output ./final/mi_video.mp4 \
       --json
     ```
   - **Modo tema automático (con LLM configurado):**
     ```bash
     ./venv/bin/python cli.py generate --topic "3 datos curiosos del espacio" --json
     ```

## Respaldo gratuito y telemetría térmica
- **Wikimedia Commons (`wikimedia`):** funciona sin API key y actúa automáticamente como respaldo si `pixabay`, `pexels` o `local` no devuelven clips. También puedes forzarlo con `--resource-provider wikimedia`.
- **Telemetría:** al finalizar cada `cli.py generate`, la salida incluye `telemetry` (temperaturas por sensor, batería y carga) y puedes consultarla en cualquier momento con `./venv/bin/python cli.py telemetry --json`.

## Roles de agentes y failover gratuito
- **Hermes Agent:** Productor / Orquestador (recibe pedidos, coordina, entrega enlace/archivo en Nextcloud `Videos_AI` y reporta telemetría).
- **OpenCode:** Guionista y ejecutor técnico (`cli.py generate` / `agent_router.py produce`).
- **Router automático:** `./venv/bin/python agent_router.py produce --topic "..." --json` rota automáticamente entre los modelos gratuitos disponibles de OpenCode (`deepseek-v4.1-flash-free`, `mimo-v2.6-flash-free`, `nemotron-3.5-super-vl-free`, etc.) y cae a Hermes si todos fallan.
