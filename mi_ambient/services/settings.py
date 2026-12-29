"""Non-secret JSON settings persistence (never stores tokens or secrets)."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Any

FORBIDDEN_KEYS = ("token", "secret", "password", "key")


def default_settings_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "MiAmbient" / "settings.json"


@dataclass
class AppSettings:
    """Non-secret user preferences (never contains tokens or secrets)."""

    bulb_ip: str = ""
    alarm_port: int = 8765
    alarm_duration_s: int = 60
    alarm_flash_speed_ms: int = 650  # >= 500 ms -> <= 2 flashes/sec
    alarm_end_brightness: int = 100
    sunrise_enabled: bool = False
    sunrise_alarm_time: str = "07:00"  # HH:MM (24-hour local time)
    sunrise_minutes: int = 10
    sunrise_trigger_alarm: bool = True
    sunrise_curve: str = "smooth"  # "linear" | "smooth"
    wake_pc_enabled: bool = False
    wake_pc_lead_minutes: int = 2


class SettingsStore:
    """Loads and saves non-secret JSON settings."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or default_settings_path()

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> AppSettings:
        if not self._path.exists():
            return AppSettings()
        try:
            raw: dict[str, Any] = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return AppSettings()
        bulb_ip = raw.get("bulb_ip", "")
        curve = str(raw.get("sunrise_curve", "smooth"))
        if curve not in ("linear", "smooth"):
            curve = "smooth"
        return AppSettings(
            bulb_ip=bulb_ip.strip() if isinstance(bulb_ip, str) else "",
            alarm_port=max(1024, min(65535, int(raw.get("alarm_port", 8765)))),
            alarm_duration_s=max(10, min(600, int(raw.get("alarm_duration_s", 60)))),
            alarm_flash_speed_ms=max(500, min(2000, int(raw.get("alarm_flash_speed_ms", 650)))),
            alarm_end_brightness=max(10, min(100, int(raw.get("alarm_end_brightness", 100)))),
            sunrise_enabled=bool(raw.get("sunrise_enabled", False)),
            sunrise_alarm_time=str(raw.get("sunrise_alarm_time", "07:00")).strip() or "07:00",
            sunrise_minutes=max(1, min(60, int(raw.get("sunrise_minutes", 10)))),
            sunrise_trigger_alarm=bool(raw.get("sunrise_trigger_alarm", True)),
            sunrise_curve=curve,
            wake_pc_enabled=bool(raw.get("wake_pc_enabled", False)),
            wake_pc_lead_minutes=max(1, min(15, int(raw.get("wake_pc_lead_minutes", 2)))),
        )

    def save(self, settings: AppSettings) -> None:
        payload: dict[str, Any] = {
            "bulb_ip": settings.bulb_ip.strip(),
            "alarm_port": max(1024, min(65535, int(settings.alarm_port))),
            "alarm_duration_s": max(10, min(600, int(settings.alarm_duration_s))),
            "alarm_flash_speed_ms": max(500, min(2000, int(settings.alarm_flash_speed_ms))),
            "alarm_end_brightness": max(10, min(100, int(settings.alarm_end_brightness))),
            "sunrise_enabled": bool(settings.sunrise_enabled),
            "sunrise_alarm_time": settings.sunrise_alarm_time.strip() or "07:00",
            "sunrise_minutes": max(1, min(60, int(settings.sunrise_minutes))),
            "sunrise_trigger_alarm": bool(settings.sunrise_trigger_alarm),
            "sunrise_curve": settings.sunrise_curve if settings.sunrise_curve in ("linear", "smooth") else "smooth",
            "wake_pc_enabled": bool(settings.wake_pc_enabled),
            "wake_pc_lead_minutes": max(1, min(15, int(settings.wake_pc_lead_minutes))),
        }
        for k in payload:
            if any(word in k.lower() for word in FORBIDDEN_KEYS):
                raise ValueError(f"Refusing to persist sensitive key {k!r} in settings.json.")
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
