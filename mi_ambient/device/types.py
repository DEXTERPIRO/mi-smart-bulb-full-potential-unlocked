"""Shared bulb data types, tested hardware limits, and color conversion helpers."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re

HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


class ConnectionStatus(str, Enum):
    """High-level bulb connection lifecycle state."""

    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    ONLINE = "online"
    RECONNECTING = "reconnecting"
    OFFLINE = "offline"
    RELEASED = "released"
    ERROR = "error"


@dataclass(frozen=True)
class ProtocolLimits:
    """Verified limits derived from COMPATIBILITY.md (MJDPL02YL / yeelink.light.color7)."""

    protocol: str = "yeelight_lan"
    port: int = 55443
    min_brightness: int = 1
    max_brightness: int = 100
    min_color_temp: int = 1700
    max_color_temp: int = 6500
    music_mode_supported: bool = True
    music_mode_max_hz: int = 20
    standard_max_cmd_per_min: int = 50  # Safety margin under Yeelight ~60/min limit
    standard_burst: int = 8


TESTED_LIMITS = ProtocolLimits()


@dataclass(frozen=True)
class BulbState:
    """Snapshot of bulb state reported by an adapter."""

    power: bool = False
    brightness: int = 100
    color_mode: int = 2  # 1 = RGB, 2 = color temperature, 3 = HSV
    rgb: tuple[int, int, int] = (255, 255, 255)
    color_temp: int = 4000
    music_mode: bool = False
    flowing: bool = False
    active_effect: str = ""


@dataclass(frozen=True)
class FlowStep:
    """One transition step in an on-bulb colour flow."""

    kind: str  # "rgb" | "ct" | "sleep"
    duration_ms: int
    brightness: int = 100
    rgb: tuple[int, int, int] = (255, 255, 255)
    color_temp: int = 4000


@dataclass(frozen=True)
class ColorFlowSpec:
    """Protocol-agnostic on-bulb colour flow definition."""

    name: str
    description: str
    steps: tuple[FlowStep, ...]
    repeat: int = 0  # 0 = loop until stopped
    is_flashing: bool = False


class BulbConnectionError(RuntimeError):
    """Raised when the bulb cannot be reached or drops connection."""


class BulbCommandError(RuntimeError):
    """Raised when the bulb rejects a command."""


def clamp_rgb(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    """Clamp RGB channels to 0..255."""
    r, g, b = rgb
    return (
        max(0, min(255, int(r))),
        max(0, min(255, int(g))),
        max(0, min(255, int(b))),
    )


def rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    """Format an RGB tuple as uppercase #RRGGBB."""
    r, g, b = clamp_rgb(rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    """Parse #RRGGBB or RRGGBB into an (r, g, b) tuple."""
    match = HEX_COLOR_RE.match(value.strip())
    if not match:
        raise ValueError(f"Invalid HEX color: {value!r} (expected #RRGGBB).")
    raw = match.group(1)
    return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
