---
name: moneyprinterplus-cli
description: Produce videos MP4 verticales/horizontales escena por escena con OpenCode + Hermes Agent, Edge TTS gratuito, Pixabay/Wikimedia y sincronización automática a Nextcloud.
---

# Skill: MoneyPrinterPlus CLI (Hermes + OpenCode)

## Regla obligatoria de producción
Cuando el usuario pida un video sobre cualquier tema:
1. **SIEMPRE** ejecuta el router automático para que **OpenCode** redacte 5–7 escenas con keywords visuales concretas y descargue clips reales en carpeta temporal aislada:
   ```bash
   /root/projects/MoneyPrinterPlus/venv/bin/python /root/projects/MoneyPrinterPlus/agent_router.py produce --topic "<TEMA>" --json
   ```
2. **NUNCA** uses `--local-videos ./resource` salvo que el usuario pida explícitamente usar clips locales suyos.
3. Entrega al usuario:
   - `video_path` y `nextcloud_path` (`Videos_AI`, `nextcloud_synced`)
   - `agent_used` y `model_used`
   - `scenes_count`, `resource_used` y el bloque `telemetry` (temperaturas).

## Diagnóstico y telemetría
- Estado del entorno: `/root/projects/MoneyPrinterPlus/venv/bin/python /root/projects/MoneyPrinterPlus/cli.py doctor --json`
- Temperaturas actuales: `/root/projects/MoneyPrinterPlus/venv/bin/python /root/projects/MoneyPrinterPlus/cli.py telemetry --json`
