"""Device thermal and load telemetry helpers for MoneyPrinterPlus CLI."""

from __future__ import annotations

import glob
import os
from typing import Any


def _normalize_temp(raw_val: float) -> float | None:
    if raw_val > 1000:
        val = raw_val / 1000.0
    elif raw_val > 200:
        val = raw_val / 10.0
    else:
        val = raw_val
    if val <= 0.0 or val >= 120.0:
        return None
    return round(val, 1)


def read_device_telemetry() -> dict[str, Any]:
    """Read thermal zones, battery temperature, and 1m load average."""
    sensors: dict[str, float] = {}
    for zone_dir in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
        type_path = os.path.join(zone_dir, "type")
        temp_path = os.path.join(zone_dir, "temp")
        try:
            with open(type_path, "r", encoding="utf-8") as tf:
                name = tf.read().strip() or os.path.basename(zone_dir)
            with open(temp_path, "r", encoding="utf-8") as vf:
                raw = float(vf.read().strip())
        except (OSError, ValueError):
            continue
        temp_c = _normalize_temp(raw)
        if temp_c is not None and name not in sensors:
            sensors[name] = temp_c

    battery_c: float | None = None
    bat_path = "/sys/class/power_supply/battery/temp"
    if os.path.exists(bat_path):
        try:
            with open(bat_path, "r", encoding="utf-8") as bf:
                battery_c = round(float(bf.read().strip()) / 10.0, 1)
        except (OSError, ValueError):
            battery_c = None

    max_sensor_c = max(sensors.values()) if sensors else battery_c
    load_1m: float | None = None
    try:
        load_1m = round(os.getloadavg()[0], 2)
    except OSError:
        load_1m = None

    return {
        "battery_c": battery_c,
        "max_sensor_c": max_sensor_c,
        "sensors_c": sensors,
        "load_avg_1m": load_1m,
    }


def format_telemetry_line(telemetry: dict[str, Any]) -> str:
    """Format a compact single-line summary for terminal output."""
    parts: list[str] = []
    if telemetry.get("max_sensor_c") is not None:
        parts.append(f"max {telemetry['max_sensor_c']}°C")
    if telemetry.get("battery_c") is not None:
        parts.append(f"batería {telemetry['battery_c']}°C")
    if telemetry.get("load_avg_1m") is not None:
        parts.append(f"load {telemetry['load_avg_1m']}")
    return "Temperaturas: " + (" | ".join(parts) if parts else "no disponible")
