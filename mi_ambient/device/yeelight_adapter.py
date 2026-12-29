"""Yeelight LAN (TCP 55443) adapter for MJDPL02YL / yeelink.light.color7.

Uses standard TCP 55443 commands as primary protocol (verified in COMPATIBILITY.md).
If TCP 55443 is closed and a valid miIO token is provided, attempts to enable LAN
control via python-miio (`set_ps cfg_lan_ctrl 1`) before retrying connection.
"""

from __future__ import annotations

import json
import logging
import re
import socket
import time
from typing import Any

from mi_ambient.device.types import (
    TESTED_LIMITS,
    BulbCommandError,
    BulbConnectionError,
    BulbState,
    ColorFlowSpec,
    ProtocolLimits,
    clamp_rgb,
)

logger = logging.getLogger(__name__)
TOKEN_RE = re.compile(r"^[0-9a-fA-F]{32}$")


def _redact(text: str, token: str | None) -> str:
    if not token:
        return text
    stripped = token.strip()
    if not stripped:
        return text
    return re.compile(re.escape(stripped), re.IGNORECASE).sub("<REDACTED>", text)


def _int_or_default(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _rgb_int_to_tuple(value: Any) -> tuple[int, int, int]:
    num = _int_or_default(value, 0xFFFFFF)
    if num < 0:
        return (255, 255, 255)
    return ((num >> 16) & 0xFF, (num >> 8) & 0xFF, num & 0xFF)


class YeelightLanAdapter:
    """Thread-affine synchronous adapter; call only from BulbController's worker thread."""

    def __init__(
        self,
        limits: ProtocolLimits = TESTED_LIMITS,
        timeout: float = 3.0,
        transition_ms: int = 80,
    ) -> None:
        self._limits = limits
        self._timeout = timeout
        self._transition_ms = transition_ms
        self._ip: str = ""
        self._bulb: Any | None = None
        self._connected: bool = False
        self._music_mode: bool = False

    @property
    def is_connected(self) -> bool:
        return self._connected and self._bulb is not None

    @property
    def in_music_mode(self) -> bool:
        if self._bulb is not None and bool(getattr(self._bulb, "music_mode", False)):
            return True
        return self._music_mode

    def _is_port_open(self, ip: str) -> bool:
        try:
            with socket.create_connection((ip, self._limits.port), timeout=self._timeout):
                return True
        except OSError:
            return False

    def _try_enable_lan_ctrl(self, ip: str, token: str) -> bool:
        """Enable Yeelight LAN control via miIO when TCP 55443 is closed."""
        if not TOKEN_RE.match(token.strip()):
            return False
        try:
            from miio import Yeelight as MiioYeelight  # type: ignore[import-untyped]

            dev = MiioYeelight(ip, token.strip())
            resp = dev.send("set_ps", ["cfg_lan_ctrl", "1"])
            logger.info("Sent set_ps cfg_lan_ctrl 1 (response: %s)", _redact(str(resp), token))
        except Exception as exc:
            logger.warning("Could not enable LAN control via miIO: %s", _redact(str(exc), token))
            return False

        for delay_s in (2.0, 2.5):
            time.sleep(delay_s)
            if self._is_port_open(ip):
                return True
        return False

    def connect(self, ip: str, token: str | None = None) -> BulbState:
        self.disconnect()
        target_ip = ip.strip()
        if not target_ip:
            raise BulbConnectionError("Bulb IP address is empty.")

        if not self._is_port_open(target_ip):
            enabled = bool(token and self._try_enable_lan_ctrl(target_ip, token))
            if not enabled:
                raise BulbConnectionError(
                    f"TCP port {self._limits.port} is closed or unreachable on {target_ip}."
                )

        try:
            from yeelight import Bulb  # type: ignore[import-untyped]
        except ImportError as exc:
            raise BulbConnectionError(f"yeelight library is not installed: {exc}") from exc

        try:
            bulb = Bulb(
                target_ip,
                auto_on=False,
                effect="smooth",
                duration=self._transition_ms,
                port=self._limits.port,
            )
            props = bulb.get_properties()
        except Exception as exc:
            raise BulbConnectionError(
                f"Failed to connect to Yeelight LAN on {target_ip}:{self._limits.port}: "
                f"{_redact(str(exc), token)}"
            ) from exc

        self._ip = target_ip
        self._bulb = bulb
        self._connected = True
        self._music_mode = str(props.get("music_on", "0")) == "1"
        return self._props_to_state(props)

    def disconnect(self) -> None:
        if self._bulb is not None:
            try:
                if self._connected:
                    self._bulb.stop_flow()
            except Exception as exc:
                logger.debug("Ignoring stop_flow() error on disconnect: %s", exc)
            try:
                if self.in_music_mode:
                    self.exit_music_mode()
            except Exception as exc:
                logger.warning("Error exiting music mode on disconnect: %s", exc)
        self._bulb = None
        self._connected = False
        self._music_mode = False

    def exit_music_mode(self) -> None:
        """Stop music mode cleanly so Xiaomi Home and Google Home keep working."""
        if self._bulb is not None:
            try:
                self._bulb.stop_music()
                self._music_mode = False
                return
            except Exception as exc:
                logger.warning("stop_music() failed (%s); attempting raw set_music [0]", exc)

        if self._ip:
            payload = json.dumps({"id": 1, "method": "set_music", "params": [0]}) + "\r\n"
            try:
                with socket.create_connection((self._ip, self._limits.port), timeout=self._timeout) as sock:
                    sock.settimeout(self._timeout)
                    sock.sendall(payload.encode("ascii"))
                    _ = sock.recv(4096)
                self._music_mode = False
            except OSError as exc:
                logger.warning("Fallback set_music [0] failed: %s", exc)

    def _require_bulb(self) -> Any:
        if not self._connected or self._bulb is None:
            raise BulbConnectionError("Bulb is not connected.")
        return self._bulb

    def _props_to_state(self, props: dict[str, Any]) -> BulbState:
        power_raw = str(props.get("power", "off")).lower()
        brightness = _int_or_default(props.get("bright"), 100)
        brightness = max(self._limits.min_brightness, min(self._limits.max_brightness, brightness))
        ct = _int_or_default(props.get("ct"), 4000)
        ct = max(self._limits.min_color_temp, min(self._limits.max_color_temp, ct))
        color_mode = _int_or_default(props.get("color_mode"), 2)
        rgb = _rgb_int_to_tuple(props.get("rgb"))
        music_on = str(props.get("music_on", "0")) == "1"
        flowing = str(props.get("flowing", "0")) == "1"
        return BulbState(
            power=(power_raw == "on"),
            brightness=brightness,
            color_mode=color_mode,
            rgb=rgb,
            color_temp=ct,
            music_mode=music_on,
            flowing=flowing,
        )

    def get_state(self) -> BulbState:
        bulb = self._require_bulb()
        try:
            props = bulb.get_properties()
        except Exception as exc:
            self._connected = False
            raise BulbConnectionError(f"Failed to read bulb state: {exc}") from exc
        if not isinstance(props, dict) or not props:
            self._connected = False
            raise BulbConnectionError("Empty response while reading bulb state.")
        state = self._props_to_state(props)
        self._music_mode = state.music_mode
        return state

    def _call_cmd(self, label: str, fn: Any) -> None:
        try:
            fn()
        except (OSError, TimeoutError, ConnectionError) as exc:
            self._connected = False
            raise BulbConnectionError(f"{label} failed (connection lost): {exc}") from exc
        except Exception as exc:
            msg = str(exc)
            if any(k in msg.lower() for k in ("closed", "timed out", "refused", "reset", "broken pipe")):
                self._connected = False
                raise BulbConnectionError(f"{label} failed (connection lost): {msg}") from exc
            raise BulbCommandError(f"{label} failed: {msg}") from exc

    def set_power(self, on: bool) -> None:
        bulb = self._require_bulb()
        if on:
            self._call_cmd("turn_on", bulb.turn_on)
        else:
            self._call_cmd("turn_off", bulb.turn_off)

    def set_rgb(self, rgb: tuple[int, int, int]) -> None:
        bulb = self._require_bulb()
        r, g, b = clamp_rgb(rgb)
        # Yeelight LAN rejects RGB value 0 (pure black). Clamp minimally to avoid protocol error.
        if (r, g, b) == (0, 0, 0):
            r, g, b = (1, 1, 1)
        self._call_cmd("set_rgb", lambda: bulb.set_rgb(r, g, b))

    def set_brightness(self, level: int) -> None:
        bulb = self._require_bulb()
        clamped = max(self._limits.min_brightness, min(self._limits.max_brightness, int(level)))
        self._call_cmd("set_brightness", lambda: bulb.set_brightness(clamped))

    def set_color_temp(self, kelvin: int) -> None:
        bulb = self._require_bulb()
        clamped = max(self._limits.min_color_temp, min(self._limits.max_color_temp, int(kelvin)))
        self._call_cmd("set_color_temp", lambda: bulb.set_color_temp(clamped))

    def start_flow(self, flow: ColorFlowSpec) -> None:
        """Start an on-bulb colour flow using Yeelight Flow/transitions."""
        bulb = self._require_bulb()
        from yeelight import (  # type: ignore[import-untyped]
            Flow,
            RGBTransition,
            SleepTransition,
            TemperatureTransition,
        )

        transitions = []
        for step in flow.steps:
            dur = max(50, int(step.duration_ms))
            bri = max(self._limits.min_brightness, min(self._limits.max_brightness, int(step.brightness)))
            if step.kind == "rgb":
                r, g, b = clamp_rgb(step.rgb)
                if (r, g, b) == (0, 0, 0):
                    r, g, b = (1, 1, 1)
                transitions.append(RGBTransition(r, g, b, duration=dur, brightness=bri))
            elif step.kind == "ct":
                ct = max(self._limits.min_color_temp, min(self._limits.max_color_temp, int(step.color_temp)))
                transitions.append(TemperatureTransition(ct, duration=dur, brightness=bri))
            elif step.kind == "sleep":
                transitions.append(SleepTransition(duration=dur))
            else:
                raise BulbCommandError(f"Unsupported flow step kind: {step.kind!r}")

        if not transitions:
            raise BulbCommandError("Color flow has no transitions.")

        yeelight_flow = Flow(
            count=max(0, int(flow.repeat)),
            action=Flow.actions.recover,
            transitions=transitions,
        )
        self._call_cmd("turn_on", bulb.turn_on)
        self._call_cmd("start_flow", lambda: bulb.start_flow(yeelight_flow))

    def stop_flow(self) -> None:
        """Stop any active on-bulb colour flow."""
        bulb = self._require_bulb()
        self._call_cmd("stop_flow", bulb.stop_flow)

    def _detect_local_ip(self, target_ip: str) -> str:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect((target_ip, self._limits.port))
            return str(sock.getsockname()[0])
        except OSError:
            return ""
        finally:
            sock.close()

    def start_music_mode(self) -> None:
        """Enter Yeelight reverse-TCP music mode (verified up to 20 Hz in COMPATIBILITY.md)."""
        bulb = self._require_bulb()
        if self.in_music_mode:
            return
        local_ip = self._detect_local_ip(self._ip)
        if not local_ip:
            raise BulbConnectionError("Could not detect local PC IP for Yeelight music mode.")
        try:
            bulb.turn_on(effect="sudden")
            bulb.start_music(port=0, ip=local_ip)
            self._music_mode = True
        except Exception as exc:
            self._music_mode = False
            raise BulbConnectionError(f"Failed to start Yeelight music mode: {exc}") from exc

    def stream_rgb_brightness(self, rgb: tuple[int, int, int], brightness: int, duration_ms: int) -> None:
        """Send rapid colour/brightness update in music mode (no reply expected)."""
        bulb = self._require_bulb()
        r, g, b = clamp_rgb(rgb)
        if (r, g, b) == (0, 0, 0):
            r, g, b = (1, 1, 1)
        bri = max(self._limits.min_brightness, min(self._limits.max_brightness, int(brightness)))
        dur = max(30, int(duration_ms))
        self._call_cmd("stream_rgb", lambda: bulb.set_rgb(r, g, b, effect="smooth", duration=dur))
        self._call_cmd("stream_brightness", lambda: bulb.set_brightness(bri, effect="smooth", duration=dur))
