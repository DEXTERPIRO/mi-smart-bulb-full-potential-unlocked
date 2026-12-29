
#!/usr/bin/env python3
"""Diagnostic CLI probe for Mi LED Smart Color Bulb (MJDPL02YL / yeelink.light.color7).

Tests both miIO (via python-miio) and Yeelight LAN control (via yeelight) on TCP 55443,
including Yeelight music mode latency and update rate measurements, then writes a
token-free report to COMPATIBILITY.md with a recommended primary protocol.

No GUI is used. The device token is read via hidden input, never logged, never echoed,
and stripped from error messages and the generated report.
"""

from __future__ import annotations

import argparse
import colorsys
import getpass
import ipaddress
import json
import re
import socket
import statistics
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from importlib import metadata
from pathlib import Path
from typing import Any, Callable

BULB_MODEL_LABEL = "Mi LED Smart Color Bulb (MJDPL02YL, yeelink.light.color7)"
YEELIGHT_PORT = 55443
TOKEN_RE = re.compile(r"^[0-9a-fA-F]{32}$")
DEFAULT_MUSIC_RATES_HZ = (2, 5, 10, 15, 20)
DEFAULT_MUSIC_BURST_SECONDS = 2.5
STANDARD_LATENCY_SAMPLES = 5
STANDARD_SET_SPACING_SECONDS = 1.1  # Stay safely within ~60 cmd/min quota

TOKEN_GUIDE = """
========================================================================
  Mi Ambient — Bulb Probe (MJDPL02YL / yeelink.light.color7)
========================================================================
Before continuing, you need the bulb's local IP address and its 32-hex
miIO token. You do NOT need to reset the bulb or remove it from Xiaomi
Home or Google Home.

How to find the bulb IP:
  - Open your router's DHCP / connected devices list and look for the
    bulb (often named "yeelink-light-color7" or "Mi Smart Bulb"), OR
  - In Xiaomi Home: open the bulb -> Settings (top-right) -> Network
    info / Device info.

How to get the miIO token (safe option, no bulb reset):
  - Use the open-source tool Xiaomi Cloud Tokens Extractor:
    https://github.com/PiotrMachowski/Xiaomi-cloud-tokens-extractor
  - Safety review: MIT-licensed, widely audited by the Home Assistant
    community. It talks directly to official Xiaomi cloud endpoints and
    has no malicious payloads. Always download from that exact GitHub
    repository only.
  - Safer usage tips:
      1. Prefer QR code login (scan with Xiaomi Home) so you don't
         type your Xiaomi password into a CLI script.
      2. Ensure 2FA is enabled on your Xiaomi account.
      3. Run it inside a temporary venv (or Docker) and delete any
         saved session file afterwards.
      4. Copy only the IP and 32-character hex token for color7.

Note: This probe never writes, logs, or saves your token anywhere.
It also exits music mode and attempts to restore the bulb's previous
state when finished so Xiaomi Home and Google Home keep working.
========================================================================
"""


@dataclass
class CheckResult:
    name: str
    command_ok: bool
    user_confirmed: bool | None = None  # None when not applicable (read-only)
    detail: str = ""
    latency_ms: float | None = None


@dataclass
class LatencyStats:
    label: str
    samples_ms: list[float] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def min_ms(self) -> float | None:
        return min(self.samples_ms) if self.samples_ms else None

    @property
    def median_ms(self) -> float | None:
        return statistics.median(self.samples_ms) if self.samples_ms else None

    @property
    def max_ms(self) -> float | None:
        return max(self.samples_ms) if self.samples_ms else None

    @property
    def p95_ms(self) -> float | None:
        if not self.samples_ms:
            return None
        ordered = sorted(self.samples_ms)
        idx = int(round(0.95 * (len(ordered) - 1)))
        return ordered[idx]


@dataclass
class RateResult:
    rate_hz: int
    sent: int
    errors: int
    elapsed_s: float
    achieved_hz: float
    user_confirmed: bool | None = None
    send_stats: LatencyStats = field(default_factory=lambda: LatencyStats("send"))
    detail: str = ""


@dataclass
class MiioReport:
    attempted: bool = False
    skipped_reason: str = ""
    library_version: str = "not installed"
    info_ok: bool = False
    info_data: dict[str, str] = field(default_factory=dict)
    info_error: str = ""
    status_ok: bool = False
    status_data: dict[str, str] = field(default_factory=dict)
    status_error: str = ""
    raw_prop_data: dict[str, str] = field(default_factory=dict)
    checks: list[CheckResult] = field(default_factory=list)
    latency_status: LatencyStats | None = None
    lan_enable_attempted: bool = False
    lan_enable_response: str = ""
    lan_enable_error: str = ""


@dataclass
class MusicReport:
    attempted: bool = False
    skipped_reason: str = ""
    local_ip_used: str = ""
    started_ok: bool = False
    start_error: str = ""
    stopped_ok: bool = False
    post_stop_get_prop_ok: bool = False
    post_stop_error: str = ""
    send_latency: LatencyStats | None = None
    rate_results: list[RateResult] = field(default_factory=list)
    fastest_reliable_hz: int | None = None


@dataclass
class YeelightReport:
    attempted: bool = False
    skipped_reason: str = ""
    library_version: str = "not installed"
    port_open_initial: bool = False
    port_open_final: bool = False
    port_error: str = ""
    props_ok: bool = False
    props_data: dict[str, str] = field(default_factory=dict)
    props_error: str = ""
    checks: list[CheckResult] = field(default_factory=list)
    ct_confirmed_values: list[int] = field(default_factory=list)
    latency_get: LatencyStats | None = None
    latency_set_rgb: LatencyStats | None = None
    music: MusicReport = field(default_factory=MusicReport)


@dataclass
class InitialBulbState:
    power: str | None = None  # "on" | "off"
    brightness: int | None = None
    color_mode: int | None = None  # 1=RGB, 2=CT, 3=HSV
    ct: int | None = None
    rgb: tuple[int, int, int] | None = None


def validate_ip(value: str) -> str:
    """Validate and normalize an IPv4 address string."""
    cleaned = value.strip()
    addr = ipaddress.IPv4Address(cleaned)
    return str(addr)


def validate_token(value: str) -> bool:
    """Return True if token is exactly 32 hexadecimal characters."""
    return bool(TOKEN_RE.match(value.strip()))


def sanitize_text(text: str, token: str | None) -> str:
    """Remove any occurrence of the secret token (case-insensitive) from text."""
    if not text:
        return ""
    out = str(text)
    if token:
        stripped = token.strip()
        if stripped:
            pattern = re.compile(re.escape(stripped), re.IGNORECASE)
            out = pattern.sub("<REDACTED>", out)
    return out


def compute_latency_stats(label: str, samples_ms: list[float], errors: list[str] | None = None, note: str = "") -> LatencyStats:
    return LatencyStats(
        label=label,
        samples_ms=list(samples_ms),
        errors=list(errors or []),
        note=note,
    )


def get_package_version(dist_name: str) -> str:
    try:
        return metadata.version(dist_name)
    except metadata.PackageNotFoundError:
        return "not installed"


def check_tcp_port(ip: str, port: int = YEELIGHT_PORT, timeout: float = 3.0) -> tuple[bool, str]:
    """Return (is_open, error_message)."""
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True, ""
    except OSError as exc:
        return False, str(exc)


def detect_local_ip_for_target(target_ip: str, port: int = YEELIGHT_PORT) -> str:
    """Find the local IPv4 interface address used to reach target_ip."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect((target_ip, port))
        return str(sock.getsockname()[0])
    except OSError:
        return ""
    finally:
        sock.close()


def ask_yes_no(prompt: str, default: bool | None = None) -> bool:
    """Prompt the user for y/n until a valid answer is provided."""
    suffix = " [y/n]: "
    if default is True:
        suffix = " [Y/n]: "
    elif default is False:
        suffix = " [y/N]: "

    while True:
        raw = input(f"{prompt}{suffix}").strip().lower()
        if not raw and default is not None:
            return default
        if raw in ("y", "yes"):
            return True
        if raw in ("n", "no"):
            return False
        print("  Please enter 'y' or 'n'.")


def prompt_ip_and_token() -> tuple[str, str]:
    """Prompt user for bulb IP and hidden miIO token."""
    while True:
        raw_ip = input("Bulb IP address (e.g. 192.168.1.50): ").strip()
        try:
            ip = validate_ip(raw_ip)
            break
        except ValueError:
            print("  Invalid IPv4 address. Please try again.")

    while True:
        raw_token = getpass.getpass("Bulb miIO token (hidden input, 32 hex chars; press Enter to skip miIO): ")
        token = raw_token.strip()
        if not token:
            print("  Skipping miIO token input (miIO test and cfg_lan_ctrl enable will be skipped).")
            return ip, ""
        if validate_token(token):
            return ip, token
        print(f"  Token must be exactly 32 hexadecimal characters (got {len(token)} chars).")


def _int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _rgb_int_to_tuple(rgb_val: Any) -> tuple[int, int, int] | None:
    num = _int_or_none(rgb_val)
    if num is None or num < 0:
        return None
    return ((num >> 16) & 0xFF, (num >> 8) & 0xFF, num & 0xFF)


def _format_stats_inline(stats: LatencyStats | None) -> str:
    if not stats or not stats.samples_ms:
        return "N/A"
    return (
        f"min={stats.min_ms:.1f} ms, median={stats.median_ms:.1f} ms, "
        f"p95={stats.p95_ms:.1f} ms, max={stats.max_ms:.1f} ms "
        f"(n={len(stats.samples_ms)}, errors={len(stats.errors)})"
    )


def _run_interactive_check(
    label: str,
    action: Callable[[], Any],
    confirm_prompt: str,
    token: str,
    settle_s: float = 0.6,
) -> CheckResult:
    print(f"  -> {label} ...", end=" ", flush=True)
    t0 = time.perf_counter()
    try:
        action()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
    except Exception as exc:
        err = sanitize_text(f"{type(exc).__name__}: {exc}", token)
        print(f"FAILED ({err})")
        return CheckResult(name=label, command_ok=False, user_confirmed=None, detail=err)

    print(f"sent ({elapsed_ms:.1f} ms)")
    if settle_s > 0:
        time.sleep(settle_s)
    confirmed = ask_yes_no(f"     {confirm_prompt}")
    return CheckResult(
        name=label,
        command_ok=True,
        user_confirmed=confirmed,
        latency_ms=elapsed_ms,
    )


def _capture_state_from_yeelight_props(props: dict[str, Any]) -> InitialBulbState:
    state = InitialBulbState()
    power = props.get("power")
    if isinstance(power, str) and power in ("on", "off"):
        state.power = power
    state.brightness = _int_or_none(props.get("bright"))
    state.color_mode = _int_or_none(props.get("color_mode"))
    state.ct = _int_or_none(props.get("ct"))
    state.rgb = _rgb_int_to_tuple(props.get("rgb"))
    return state


def _restore_yeelight_state(bulb: Any, state: InitialBulbState | None, token: str) -> None:
    if state is None or state.power is None:
        return
    try:
        print("\nRestoring bulb to its initial state (Yeelight)...")
        if state.power == "off":
            bulb.turn_off()
            return
        bulb.turn_on()
        if state.brightness is not None:
            bulb.set_brightness(max(1, min(100, state.brightness)))
        if state.color_mode == 2 and state.ct is not None:
            bulb.set_color_temp(state.ct)
        elif state.color_mode == 1 and state.rgb is not None:
            r, g, b = state.rgb
            if (r, g, b) != (0, 0, 0):
                bulb.set_rgb(r, g, b)
        print("  Restore command(s) sent.")
    except Exception as exc:
        print(f"  Could not restore bulb state: {sanitize_text(str(exc), token)}")


def _restore_miio_state(dev: Any, state: InitialBulbState | None, token: str) -> None:
    if state is None or state.power is None:
        return
    try:
        print("\nRestoring bulb to its initial state (miIO)...")
        if state.power == "off":
            dev.off()
            return
        dev.on()
        if state.brightness is not None:
            dev.set_brightness(max(1, min(100, state.brightness)))
        if state.color_mode == 2 and state.ct is not None:
            dev.send("set_ct_abx", [state.ct, "smooth", 300])
        elif state.color_mode == 1 and state.rgb is not None:
            r, g, b = state.rgb
            if (r, g, b) != (0, 0, 0):
                dev.set_rgb((r, g, b))
        print("  Restore command(s) sent.")
    except Exception as exc:
        print(f"  Could not restore bulb state: {sanitize_text(str(exc), token)}")


def _raw_send_set_music_off(ip: str, port: int = YEELIGHT_PORT, timeout: float = 2.5) -> tuple[bool, str]:
    """Fallback direct TCP command to ensure the bulb exits music mode."""
    payload = json.dumps({"id": 1, "method": "set_music", "params": [0]}) + "\r\n"
    try:
        with socket.create_connection((ip, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(payload.encode("ascii"))
            _ = sock.recv(4096)
        return True, ""
    except OSError as exc:
        return False, str(exc)


def _create_miio_device(ip: str, token: str) -> Any:
    from miio import Yeelight  # type: ignore[import-untyped]

    return Yeelight(ip, token)


def probe_miio_connection(ip: str, token: str) -> tuple[MiioReport, Any | None, InitialBulbState | None]:
    """Test miIO info(), status(), and fallback get_prop."""
    report = MiioReport(attempted=True, library_version=get_package_version("python-miio"))
    if not token:
        report.attempted = False
        report.skipped_reason = "No token provided."
        return report, None, None

    print("\n--- Step 2: Testing miIO (python-miio) ---")
    try:
        dev = _create_miio_device(ip, token)
    except ImportError as exc:
        report.skipped_reason = f"python-miio import failed: {exc}"
        print(f"  {report.skipped_reason}")
        return report, None, None
    except Exception as exc:
        err = sanitize_text(f"{type(exc).__name__}: {exc}", token)
        report.info_error = err
        print(f"  Could not initialize miio.Yeelight: {err}")
        return report, None, None

    # Info (exclude MAC/network secrets from report; only safe metadata)
    try:
        info = dev.info()
        report.info_ok = True
        report.info_data = {
            "model": str(getattr(info, "model", "unknown")),
            "firmware_version": str(getattr(info, "firmware_version", "unknown")),
            "hardware_version": str(getattr(info, "hardware_version", "unknown")),
        }
        print(
            "  info() OK -> "
            f"model={report.info_data['model']}, "
            f"fw={report.info_data['firmware_version']}, "
            f"hw={report.info_data['hardware_version']}"
        )
    except Exception as exc:
        report.info_error = sanitize_text(f"{type(exc).__name__}: {exc}", token)
        print(f"  info() FAILED: {report.info_error}")

    # Status
    initial_state: InitialBulbState | None = None
    try:
        status = dev.status()
        report.status_ok = True
        is_on = getattr(status, "is_on", None)
        brightness = getattr(status, "brightness", None)
        rgb = getattr(status, "rgb", None)
        ct = getattr(status, "color_temp", None)
        color_mode = getattr(status, "color_mode", None)
        dev_mode = getattr(status, "developer_mode", None)
        report.status_data = {
            "is_on": str(is_on),
            "brightness": str(brightness),
            "rgb": str(rgb),
            "color_temp": str(ct),
            "color_mode": str(color_mode),
            "developer_mode": str(dev_mode),
        }
        print(f"  status() OK -> {report.status_data}")
        initial_state = InitialBulbState(
            power="on" if is_on is True else ("off" if is_on is False else None),
            brightness=_int_or_none(brightness),
            ct=_int_or_none(ct),
            color_mode=int(color_mode.value) if hasattr(color_mode, "value") else _int_or_none(color_mode),
            rgb=tuple(int(x) for x in rgb) if isinstance(rgb, (tuple, list)) and len(rgb) == 3 else None,
        )
    except Exception as exc:
        report.status_error = sanitize_text(f"{type(exc).__name__}: {exc}", token)
        print(f"  status() FAILED: {report.status_error}")

    # Fallback raw get_prop if status() failed or to check lan_ctrl
    try:
        keys = ["power", "bright", "ct", "rgb", "color_mode", "lan_ctrl", "music_on"]
        values = dev.send("get_prop", keys)
        if isinstance(values, list):
            report.raw_prop_data = {k: str(v) for k, v in zip(keys, values)}
            print(f"  raw get_prop OK -> {report.raw_prop_data}")
            if initial_state is None:
                initial_state = _capture_state_from_yeelight_props(dict(zip(keys, values)))
    except Exception as exc:
        msg = sanitize_text(f"{type(exc).__name__}: {exc}", token)
        print(f"  raw get_prop check note: {msg}")

    if not report.info_ok and not report.status_ok and not report.raw_prop_data:
        return report, None, None

    return report, dev, initial_state


def try_enable_lan_ctrl(ip: str, token: str, dev: Any, report: MiioReport) -> bool:
    """Ask user before sending set_ps cfg_lan_ctrl 1, then re-test TCP 55443."""
    print(f"\nTCP port {YEELIGHT_PORT} is closed.")
    if dev is None:
        print("  Cannot enable LAN control automatically because miIO connection is unavailable.")
        return False

    if not ask_yes_no("  Try enabling Yeelight LAN control via miIO (set_ps cfg_lan_ctrl 1)?", default=False):
        print("  Skipped enabling LAN control.")
        return False

    report.lan_enable_attempted = True
    try:
        resp = dev.send("set_ps", ["cfg_lan_ctrl", "1"])
        report.lan_enable_response = sanitize_text(str(resp), token)
        print(f"  set_ps cfg_lan_ctrl 1 response: {report.lan_enable_response}")
    except Exception as exc:
        report.lan_enable_error = sanitize_text(f"{type(exc).__name__}: {exc}", token)
        print(f"  set_ps cfg_lan_ctrl 1 FAILED: {report.lan_enable_error}")
        return False

    for wait_s in (2.0, 3.0):
        print(f"  Waiting {wait_s:.0f}s and re-checking TCP {YEELIGHT_PORT}...")
        time.sleep(wait_s)
        is_open, err = check_tcp_port(ip, YEELIGHT_PORT, timeout=3.0)
        if is_open:
            print(f"  TCP {YEELIGHT_PORT} is now OPEN.")
            return True
        print(f"  Still closed ({err}).")
    return False


def probe_miio_controls(dev: Any, report: MiioReport, token: str, initial_state: InitialBulbState | None) -> None:
    """Run interactive power, RGB, brightness, CT, and latency tests over miIO."""
    print("\n--- Step 4A: Interactive tests on miIO ---")

    # Latency measurement (read-only status/get_prop)
    samples: list[float] = []
    errors: list[str] = []
    for _ in range(STANDARD_LATENCY_SAMPLES):
        t0 = time.perf_counter()
        try:
            if report.status_ok:
                dev.status()
            else:
                dev.send("get_prop", ["power", "bright", "ct", "rgb"])
            samples.append((time.perf_counter() - t0) * 1000.0)
        except Exception as exc:
            errors.append(sanitize_text(f"{type(exc).__name__}: {exc}", token))
        time.sleep(0.25)
    report.latency_status = compute_latency_stats("miIO read RTT", samples, errors)
    print(f"  Read latency: {_format_stats_inline(report.latency_status)}")

    def set_ct_miio(kelvin: int) -> Any:
        try:
            return dev.set_color_temp(kelvin)
        except Exception:
            return dev.send("set_ct_abx", [kelvin, "smooth", 300])

    try:
        report.checks.append(
            _run_interactive_check("Power OFF", dev.off, "Did the bulb turn OFF?", token)
        )
        report.checks.append(
            _run_interactive_check("Power ON", dev.on, "Did the bulb turn ON?", token)
        )
        report.checks.append(
            _run_interactive_check(
                "RGB Red (255, 0, 0)",
                lambda: dev.set_rgb((255, 0, 0)),
                "Did the bulb visibly change to RED?",
                token,
            )
        )
        report.checks.append(
            _run_interactive_check(
                "RGB Green (0, 255, 0)",
                lambda: dev.set_rgb((0, 255, 0)),
                "Did the bulb visibly change to GREEN?",
                token,
            )
        )
        report.checks.append(
            _run_interactive_check(
                "RGB Blue (0, 0, 255)",
                lambda: dev.set_rgb((0, 0, 255)),
                "Did the bulb visibly change to BLUE?",
                token,
            )
        )
        report.checks.append(
            _run_interactive_check(
                "Brightness 20%",
                lambda: dev.set_brightness(20),
                "Did the bulb visibly dim to ~20%?",
                token,
            )
        )
        report.checks.append(
            _run_interactive_check(
                "Brightness 100%",
                lambda: dev.set_brightness(100),
                "Did the bulb visibly brighten to ~100%?",
                token,
            )
        )
        for kelvin, desc in ((2700, "warm white 2700K"), (6500, "cool white 6500K"), (1700, "very warm 1700K")):
            report.checks.append(
                _run_interactive_check(
                    f"Color temp {kelvin}K",
                    lambda k=kelvin: set_ct_miio(k),
                    f"Did the bulb visibly change to {desc}?",
                    token,
                )
            )
    finally:
        _restore_miio_state(dev, initial_state, token)


def probe_music_mode(ip: str, bulb: Any, report: YeelightReport, token: str) -> None:
    """Test Yeelight music mode, send latency, update rate sweep, and clean exit."""
    music = report.music
    music.attempted = True

    print("\n--- Step 5: Testing Yeelight Music Mode ---")
    print("  Note: Music mode opens a reverse TCP connection from the bulb back to this PC.")
    print("  If Windows Firewall prompts you, allow access on your Private network.")
    print("  Warning: In music mode Yeelight sends no replies, so timings below measure")
    print("  client-side TCP send time — NOT physical bulb visual latency.")

    detected_ip = detect_local_ip_for_target(ip, YEELIGHT_PORT)
    chosen_ip = detected_ip
    if detected_ip:
        override = input(f"  Local PC IP for reverse connection [{detected_ip}]: ").strip()
        if override:
            try:
                chosen_ip = validate_ip(override)
            except ValueError:
                print(f"  Invalid IP; using detected address {detected_ip}.")
    else:
        raw_local = input("  Could not auto-detect local PC IP. Enter local IPv4 for reverse connection: ").strip()
        try:
            chosen_ip = validate_ip(raw_local)
        except ValueError:
            music.start_error = "Could not determine valid local IP for music mode."
            print(f"  {music.start_error}")
            return
    music.local_ip_used = chosen_ip

    try:
        # Ensure bulb is on before music mode streaming
        bulb.turn_on(effect="sudden")
        time.sleep(0.3)

        bulb.start_music(port=0, ip=chosen_ip)
        music.started_ok = True
        print("  start_music() OK — reverse socket established.")

        # Send gentle hue steps at 40% brightness (no harsh strobe flashing)
        bulb.set_brightness(40, effect="sudden")
        time.sleep(0.15)

        send_samples: list[float] = []
        send_errors: list[str] = []
        for i in range(10):
            hue = (i / 10.0) % 1.0
            r_f, g_f, b_f = colorsys.hsv_to_rgb(hue, 1.0, 1.0)
            rgb = (max(1, int(r_f * 255)), max(1, int(g_f * 255)), max(1, int(b_f * 255)))
            t0 = time.perf_counter()
            try:
                bulb.set_rgb(*rgb, effect="smooth", duration=80)
                send_samples.append((time.perf_counter() - t0) * 1000.0)
            except Exception as exc:
                send_errors.append(sanitize_text(f"{type(exc).__name__}: {exc}", token))
                break
            time.sleep(0.1)

        music.send_latency = compute_latency_stats(
            "Music-mode TCP send time (no bulb ACK)",
            send_samples,
            send_errors,
            note="Client-side socket send only; Yeelight music mode emits no response packets.",
        )
        print(f"  Send latency: {_format_stats_inline(music.send_latency)}")

        # Sweep update rates
        print("\n  Update rate sweep (smooth hue cycle at 40% brightness, 2.5s per rate):")
        for rate_hz in DEFAULT_MUSIC_RATES_HZ:
            interval_s = 1.0 / float(rate_hz)
            duration_ms = max(30, int(interval_s * 800))
            total_frames = max(5, int(round(rate_hz * DEFAULT_MUSIC_BURST_SECONDS)))
            print(f"\n  Testing {rate_hz} Hz ({total_frames} updates, interval {interval_s * 1000:.0f} ms)...")

            r_samples: list[float] = []
            r_errors = 0
            last_err = ""
            start_t = time.perf_counter()
            for frame in range(total_frames):
                hue = (frame / max(1, total_frames)) % 1.0
                r_f, g_f, b_f = colorsys.hsv_to_rgb(hue, 1.0, 1.0)
                rgb = (max(1, int(r_f * 255)), max(1, int(g_f * 255)), max(1, int(b_f * 255)))
                t_send = time.perf_counter()
                try:
                    bulb.set_rgb(*rgb, effect="smooth", duration=duration_ms)
                    r_samples.append((time.perf_counter() - t_send) * 1000.0)
                except Exception as exc:
                    r_errors += 1
                    last_err = sanitize_text(f"{type(exc).__name__}: {exc}", token)
                    break

                next_due = start_t + (frame + 1) * interval_s
                sleep_for = next_due - time.perf_counter()
                if sleep_for > 0:
                    time.sleep(sleep_for)

            elapsed_s = max(0.001, time.perf_counter() - start_t)
            achieved_hz = len(r_samples) / elapsed_s
            confirmed: bool | None = None
            if r_errors == 0:
                confirmed = ask_yes_no(
                    f"    At {rate_hz} Hz (achieved {achieved_hz:.1f} Hz), did the bulb cycle smoothly without lag or drops?"
                )
            else:
                print(f"    Socket/command error at {rate_hz} Hz: {last_err}")

            res = RateResult(
                rate_hz=rate_hz,
                sent=len(r_samples),
                errors=r_errors,
                elapsed_s=elapsed_s,
                achieved_hz=achieved_hz,
                user_confirmed=confirmed,
                send_stats=compute_latency_stats(f"{rate_hz} Hz send", r_samples),
                detail=last_err,
            )
            music.rate_results.append(res)
            if r_errors == 0 and confirmed:
                music.fastest_reliable_hz = rate_hz
            if r_errors > 0:
                print("    Stopping rate sweep due to connection error.")
                break
            if confirmed is False:
                if not ask_yes_no("    Try the next higher rate anyway?", default=False):
                    break

    except Exception as exc:
        music.start_error = sanitize_text(f"{type(exc).__name__}: {exc}", token)
        print(f"  Music mode FAILED: {music.start_error}")
    finally:
        # Always attempt clean exit from music mode so Xiaomi Home & Google Home keep working
        if music.started_ok or getattr(bulb, "music_mode", False):
            print("  Exiting music mode...")
            try:
                bulb.stop_music()
                music.stopped_ok = True
            except Exception as exc:
                print(f"  stop_music() error: {sanitize_text(str(exc), token)}")
                ok, err = _raw_send_set_music_off(ip, YEELIGHT_PORT)
                music.stopped_ok = ok
                if not ok:
                    print(f"  Fallback set_music [0] also failed: {sanitize_text(err, token)}")

            # Verify standard TCP 55443 control responds again
            time.sleep(0.5)
            try:
                props = bulb.get_properties()
                music.post_stop_get_prop_ok = isinstance(props, dict) and len(props) > 0
                if music.post_stop_get_prop_ok:
                    print("  Post-music-mode check OK — normal LAN control responded.")
                else:
                    music.post_stop_error = "Empty properties response after stop_music()."
                    print(f"  Post-music-mode check warning: {music.post_stop_error}")
            except Exception as exc:
                music.post_stop_error = sanitize_text(f"{type(exc).__name__}: {exc}", token)
                print(f"  Post-music-mode check FAILED: {music.post_stop_error}")


def connect_yeelight(
    ip: str,
    token: str,
    miio_dev: Any | None,
    miio_report: MiioReport,
) -> tuple[YeelightReport, Any | None, InitialBulbState | None]:
    """Check TCP 55443, optionally enable cfg_lan_ctrl, and read initial properties."""
    report = YeelightReport(attempted=True, library_version=get_package_version("yeelight"))
    print(f"\n--- Step 3: Testing Yeelight LAN (TCP {YEELIGHT_PORT}) ---")

    is_open, err = check_tcp_port(ip, YEELIGHT_PORT, timeout=3.0)
    report.port_open_initial = is_open
    report.port_open_final = is_open
    report.port_error = sanitize_text(err, token)

    if is_open:
        print(f"  TCP {YEELIGHT_PORT} is OPEN.")
    else:
        print(f"  TCP {YEELIGHT_PORT} is CLOSED ({report.port_error}).")
        if miio_dev is not None and try_enable_lan_ctrl(ip, token, miio_dev, miio_report):
            report.port_open_final = True
            report.port_error = ""
        else:
            return report, None, None

    try:
        from yeelight import Bulb  # type: ignore[import-untyped]
    except ImportError as exc:
        report.skipped_reason = f"yeelight library import failed: {exc}"
        print(f"  {report.skipped_reason}")
        return report, None, None

    bulb = Bulb(ip, auto_on=False, effect="smooth", duration=300)
    initial_state: InitialBulbState | None = None

    try:
        props = bulb.get_properties()
        report.props_ok = True
        report.props_data = {str(k): str(v) for k, v in props.items() if k not in ("name",)}
        initial_state = _capture_state_from_yeelight_props(props)
        print(f"  get_properties() OK -> {report.props_data}")
    except Exception as exc:
        report.props_error = sanitize_text(f"{type(exc).__name__}: {exc}", token)
        print(f"  get_properties() FAILED: {report.props_error}")
        return report, None, None

    return report, bulb, initial_state


def probe_yeelight_controls_and_music(
    ip: str,
    bulb: Any,
    report: YeelightReport,
    token: str,
    initial_state: InitialBulbState | None,
    skip_music: bool = False,
) -> None:
    """Run interactive Yeelight LAN checks, standard latency tests, and music mode."""
    print("\n--- Step 4B: Interactive tests on Yeelight LAN ---")
    # Standard-mode latency (get_properties)
    get_samples: list[float] = []
    get_errors: list[str] = []
    for _ in range(STANDARD_LATENCY_SAMPLES):
        t0 = time.perf_counter()
        try:
            bulb.get_properties()
            get_samples.append((time.perf_counter() - t0) * 1000.0)
        except Exception as exc:
            get_errors.append(sanitize_text(f"{type(exc).__name__}: {exc}", token))
        time.sleep(0.25)
    report.latency_get = compute_latency_stats("Yeelight get_properties RTT", get_samples, get_errors)
    print(f"  get_properties latency: {_format_stats_inline(report.latency_get)}")

    try:
        report.checks.append(
            _run_interactive_check("Power OFF", bulb.turn_off, "Did the bulb turn OFF?", token)
        )
        report.checks.append(
            _run_interactive_check("Power ON", bulb.turn_on, "Did the bulb turn ON?", token)
        )
        report.checks.append(
            _run_interactive_check(
                "RGB Red (255, 0, 0)",
                lambda: bulb.set_rgb(255, 0, 0),
                "Did the bulb visibly change to RED?",
                token,
            )
        )
        report.checks.append(
            _run_interactive_check(
                "RGB Green (0, 255, 0)",
                lambda: bulb.set_rgb(0, 255, 0),
                "Did the bulb visibly change to GREEN?",
                token,
            )
        )
        report.checks.append(
            _run_interactive_check(
                "RGB Blue (0, 0, 255)",
                lambda: bulb.set_rgb(0, 0, 255),
                "Did the bulb visibly change to BLUE?",
                token,
            )
        )
        report.checks.append(
            _run_interactive_check(
                "Brightness 20%",
                lambda: bulb.set_brightness(20),
                "Did the bulb visibly dim to ~20%?",
                token,
            )
        )
        report.checks.append(
            _run_interactive_check(
                "Brightness 100%",
                lambda: bulb.set_brightness(100),
                "Did the bulb visibly brighten to ~100%?",
                token,
            )
        )
        for kelvin, desc in (
            (1700, "very warm 1700K"),
            (2700, "warm white 2700K"),
            (4000, "neutral white 4000K"),
            (6500, "cool white 6500K"),
        ):
            chk = _run_interactive_check(
                f"Color temp {kelvin}K",
                lambda k=kelvin: bulb.set_color_temp(k),
                f"Did the bulb visibly change to {desc}?",
                token,
            )
            report.checks.append(chk)
            if chk.command_ok and chk.user_confirmed:
                report.ct_confirmed_values.append(kelvin)

        # Standard-mode set_rgb RTT (spaced safely within ~60 cmd/min)
        print(
            f"\n  Measuring standard-mode set_rgb RTT ({STANDARD_LATENCY_SAMPLES} samples, "
            f"{STANDARD_SET_SPACING_SECONDS:.1f}s apart)..."
        )
        set_samples: list[float] = []
        set_errors: list[str] = []
        test_colors = [(255, 80, 40), (40, 255, 120), (40, 120, 255), (255, 220, 60), (200, 80, 255)]
        for rgb in test_colors[:STANDARD_LATENCY_SAMPLES]:
            t0 = time.perf_counter()
            try:
                bulb.set_rgb(*rgb, effect="smooth", duration=200)
                set_samples.append((time.perf_counter() - t0) * 1000.0)
            except Exception as exc:
                set_errors.append(sanitize_text(f"{type(exc).__name__}: {exc}", token))
            time.sleep(STANDARD_SET_SPACING_SECONDS)
        report.latency_set_rgb = compute_latency_stats("Yeelight standard set_rgb RTT", set_samples, set_errors)
        print(f"  Standard set_rgb latency: {_format_stats_inline(report.latency_set_rgb)}")

        if skip_music:
            report.music.skipped_reason = "Skipped via --skip-music."
        else:
            probe_music_mode(ip, bulb, report, token)
    finally:
        _restore_yeelight_state(bulb, initial_state, token)


def _count_confirmed(checks: list[CheckResult]) -> tuple[int, int]:
    interactive = [c for c in checks if c.user_confirmed is not None]
    passed = sum(1 for c in interactive if c.command_ok and c.user_confirmed is True)
    return passed, len(interactive)


def recommend_protocol(miio_report: MiioReport, yee_report: YeelightReport) -> tuple[str, str]:
    """Recommend one primary protocol based strictly on confirmed results."""
    miio_passed, miio_total = _count_confirmed(miio_report.checks)
    yee_passed, yee_total = _count_confirmed(yee_report.checks)

    miio_usable = miio_passed > 0
    yee_usable = yee_report.props_ok and yee_passed > 0

    if yee_usable:
        if yee_report.music.started_ok and yee_report.music.post_stop_get_prop_ok:
            rate_note = (
                f"music mode worked and exited cleanly (fastest user-confirmed smooth rate: {yee_report.music.fastest_reliable_hz} Hz)."
                if yee_report.music.fastest_reliable_hz
                else "music mode connected and exited cleanly, though no rate was confirmed smooth."
            )
            return (
                "Yeelight LAN (TCP 55443)",
                f"Confirmed {yee_passed}/{yee_total} visual checks; {rate_note} "
                "Requires no per-command encryption token once LAN control is enabled, and supports low-latency streaming via music mode.",
            )
        if yee_passed >= miio_passed:
            return (
                "Yeelight LAN (TCP 55443)",
                f"Confirmed {yee_passed}/{yee_total} visual checks (miIO confirmed {miio_passed}/{miio_total}). "
                "Music mode did not pass cleanly — keep standard mode rate-limited (~60 cmd/min) and do not rely on music mode unless re-verified.",
            )

    if miio_usable:
        return (
            "miIO (python-miio)",
            f"Confirmed {miio_passed}/{miio_total} visual checks on miIO; Yeelight LAN was unavailable or confirmed fewer checks ({yee_passed}/{yee_total}). "
            "Use miIO as primary with a conservative rate limit.",
        )

    return (
        "NONE (Stop — consider Home Assistant route)",
        "Neither miIO nor Yeelight LAN produced user-confirmed visual changes on the bulb. "
        "Do not proceed to Phase 2 yet; ask about using a Home Assistant integration route instead.",
    )


def _format_check_row(chk: CheckResult) -> str:
    cmd = "OK" if chk.command_ok else "FAIL"
    if chk.user_confirmed is True:
        vis = "Confirmed (y)"
    elif chk.user_confirmed is False:
        vis = "Not confirmed (n)"
    else:
        vis = "—"
    lat = f"{chk.latency_ms:.1f} ms" if chk.latency_ms is not None else "—"
    detail = chk.detail.replace("|", "\\|")
    return f"| {chk.name} | {cmd} | {vis} | {lat} | {detail} |"


def render_compatibility_md(
    miio_report: MiioReport,
    yee_report: YeelightReport,
    token: str,
    timestamp: str | None = None,
) -> str:
    """Build COMPATIBILITY.md content, guaranteed free of the bulb token."""
    ts = timestamp or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rec_proto, rec_reason = recommend_protocol(miio_report, yee_report)

    lines: list[str] = [
        "# Bulb Compatibility Report",
        "",
        f"- **Bulb:** {BULB_MODEL_LABEL}",
        f"- **Probe date:** {ts}",
        f"- **Python:** {sys.version.split()[0]}",
        f"- **python-miio:** {miio_report.library_version}",
        f"- **yeelight:** {yee_report.library_version}",
        "- **Security:** Device token, IP address, and MAC address are intentionally omitted.",
        "",
        "## Recommendation",
        "",
        f"- **Primary protocol:** **{rec_proto}**",
        f"- **Rationale:** {rec_reason}",
        "",
    ]

    if yee_report.ct_confirmed_values:
        lines.extend(
            [
                f"- **Confirmed Yeelight color temperature range (tested points):** "
                f"{min(yee_report.ct_confirmed_values)} K – {max(yee_report.ct_confirmed_values)} K "
                f"(confirmed: {', '.join(str(k) + 'K' for k in sorted(yee_report.ct_confirmed_values))})",
                "",
            ]
        )

    # miIO section
    lines.extend(["## 1. miIO (`python-miio`)", ""])
    if not miio_report.attempted:
        lines.append(f"- **Status:** Skipped ({miio_report.skipped_reason or 'not run'}).")
    else:
        lines.append(f"- **`info()`:** {'OK' if miio_report.info_ok else 'FAIL'}" + (f" — {miio_report.info_error}" if miio_report.info_error else ""))
        if miio_report.info_data:
            for k, v in miio_report.info_data.items():
                lines.append(f"  - `{k}`: `{v}`")
        lines.append(f"- **`status()`:** {'OK' if miio_report.status_ok else 'FAIL'}" + (f" — {miio_report.status_error}" if miio_report.status_error else ""))
        if miio_report.status_data:
            for k, v in miio_report.status_data.items():
                lines.append(f"  - `{k}`: `{v}`")
        if miio_report.raw_prop_data:
            lines.append(f"- **Raw `get_prop`:** `{json.dumps(miio_report.raw_prop_data)}`")
        if miio_report.lan_enable_attempted:
            if miio_report.lan_enable_error:
                lines.append(f"- **`set_ps cfg_lan_ctrl 1`:** FAIL — {miio_report.lan_enable_error}")
            else:
                lines.append(f"- **`set_ps cfg_lan_ctrl 1`:** Response `{miio_report.lan_enable_response}`")
        lines.append(f"- **Read latency:** {_format_stats_inline(miio_report.latency_status)}")
        if miio_report.checks:
            lines.extend(
                [
                    "",
                    "| Test | Command | Visual Confirmation | Send/RTT | Detail |",
                    "| --- | --- | --- | --- | --- |",
                ]
            )
            for chk in miio_report.checks:
                lines.append(_format_check_row(chk))
    lines.append("")

    # Yeelight section
    lines.extend([f"## 2. Yeelight LAN (`yeelight`, TCP {YEELIGHT_PORT})", ""])
    if not yee_report.attempted:
        lines.append(f"- **Status:** Skipped ({yee_report.skipped_reason or 'not run'}).")
    else:
        lines.append(f"- **TCP {YEELIGHT_PORT} initially open:** {'Yes' if yee_report.port_open_initial else 'No'}")
        if not yee_report.port_open_initial:
            lines.append(f"- **TCP {YEELIGHT_PORT} after enable attempt:** {'Yes' if yee_report.port_open_final else 'No'}")
        if yee_report.port_error:
            lines.append(f"- **Port error:** {yee_report.port_error}")
        if yee_report.skipped_reason:
            lines.append(f"- **Note:** {yee_report.skipped_reason}")
        if yee_report.props_ok:
            lines.append(f"- **`get_properties()`:** OK — `{json.dumps(yee_report.props_data)}`")
        elif yee_report.props_error:
            lines.append(f"- **`get_properties()`:** FAIL — {yee_report.props_error}")
        lines.append(f"- **Standard `get_properties` latency:** {_format_stats_inline(yee_report.latency_get)}")
        lines.append(f"- **Standard `set_rgb` latency:** {_format_stats_inline(yee_report.latency_set_rgb)}")
        if yee_report.checks:
            lines.extend(
                [
                    "",
                    "| Test | Command | Visual Confirmation | Send/RTT | Detail |",
                    "| --- | --- | --- | --- | --- |",
                ]
            )
            for chk in yee_report.checks:
                lines.append(_format_check_row(chk))
    lines.append("")

    # Music mode section
    music = yee_report.music
    lines.extend(["## 3. Yeelight Music Mode", ""])
    if not music.attempted:
        lines.append(f"- **Status:** Skipped ({music.skipped_reason or 'not run'}).")
    else:
        lines.append(f"- **`start_music()`:** {'OK' if music.started_ok else 'FAIL'}" + (f" — {music.start_error}" if music.start_error else ""))
        lines.append(f"- **`stop_music()` exited cleanly:** {'Yes' if music.stopped_ok else 'No'}")
        lines.append(
            f"- **Post-exit `get_properties()` responded:** {'Yes' if music.post_stop_get_prop_ok else 'No'}"
            + (f" — {music.post_stop_error}" if music.post_stop_error else "")
        )
        lines.append(f"- **Client-side TCP send time:** {_format_stats_inline(music.send_latency)}")
        lines.append("  - _Note: Yeelight music mode does not send reply packets, so this measures local TCP send time rather than physical bulb latency._")
        lines.append(f"- **Fastest user-confirmed reliable rate:** {f'{music.fastest_reliable_hz} Hz' if music.fastest_reliable_hz else 'None confirmed'}")
        if music.rate_results:
            lines.extend(
                [
                    "",
                    "| Target Hz | Sent | Errors | Achieved Hz | Median Send | Visual Smoothness | Detail |",
                    "| --- | --- | --- | --- | --- | --- | --- |",
                ]
            )
            for r in music.rate_results:
                vis = "Confirmed (y)" if r.user_confirmed is True else ("Not confirmed (n)" if r.user_confirmed is False else "—")
                med = f"{r.send_stats.median_ms:.2f} ms" if r.send_stats.median_ms is not None else "—"
                detail = r.detail.replace("|", "\\|")
                lines.append(f"| {r.rate_hz} Hz | {r.sent} | {r.errors} | {r.achieved_hz:.1f} Hz | {med} | {vis} | {detail} |")
    lines.append("")

    # Next steps
    lines.extend(
        [
            "## Notes & Compatibility Reminders",
            "",
            "- Keep the bulb paired in Xiaomi Home and Google Home; do not reset it.",
            "- Always exit music mode when stopping effects or quitting the app.",
            "- Treat only user-confirmed (`y`) rows above as verified on the physical bulb.",
            "",
        ]
    )

    content = sanitize_text("\n".join(lines), token)
    if token and token.strip() and token.strip().lower() in content.lower():
        raise RuntimeError("Refusing to write COMPATIBILITY.md: secret token detected in output.")
    return content


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Probe MJDPL02YL (yeelink.light.color7) over miIO and Yeelight LAN.")
    parser.add_argument("--output", type=Path, default=Path("COMPATIBILITY.md"), help="Output markdown path (default: COMPATIBILITY.md)")
    parser.add_argument("--skip-miio", action="store_true", help="Skip miIO tests and token prompt")
    parser.add_argument("--skip-yeelight", action="store_true", help="Skip Yeelight LAN tests")
    parser.add_argument("--skip-music", action="store_true", help="Skip Yeelight music mode test")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    print(TOKEN_GUIDE)

    ip = ""
    token = ""
    try:
        if args.skip_miio:
            while True:
                raw_ip = input("Bulb IP address (e.g. 192.168.1.50): ").strip()
                try:
                    ip = validate_ip(raw_ip)
                    break
                except ValueError:
                    print("  Invalid IPv4 address. Please try again.")
        else:
            ip, token = prompt_ip_and_token()

        miio_report = MiioReport(skipped_reason="Skipped via --skip-miio." if args.skip_miio else "Not run.")
        miio_dev: Any | None = None
        miio_initial: InitialBulbState | None = None
        if not args.skip_miio:
            miio_report, miio_dev, miio_initial = probe_miio_connection(ip, token)

        yee_report = YeelightReport(skipped_reason="Skipped via --skip-yeelight." if args.skip_yeelight else "Not run.")
        yee_bulb: Any | None = None
        yee_initial: InitialBulbState | None = None
        if not args.skip_yeelight:
            yee_report, yee_bulb, yee_initial = connect_yeelight(ip, token, miio_dev, miio_report)

        if miio_dev is not None:
            if ask_yes_no("\nRun interactive control tests (power/RGB/brightness/CT) on miIO?", default=True):
                probe_miio_controls(miio_dev, miio_report, token, miio_initial)
            else:
                print("  Skipped interactive miIO control tests.")

        if yee_bulb is not None:
            probe_yeelight_controls_and_music(
                ip,
                yee_bulb,
                yee_report,
                token,
                yee_initial,
                skip_music=args.skip_music,
            )

    except KeyboardInterrupt:
        print("\nInterrupted by user. Attempting to write partial report...")
        if "miio_report" not in locals():
            miio_report = MiioReport(skipped_reason="Interrupted before miIO completed.")
        if "yee_report" not in locals():
            yee_report = YeelightReport(skipped_reason="Interrupted before Yeelight completed.")

    report_md = render_compatibility_md(miio_report, yee_report, token)
    args.output.write_text(report_md, encoding="utf-8")
    rec_proto, rec_reason = recommend_protocol(miio_report, yee_report)
    print(f"\nWrote report to {args.output.resolve()}")
    print(f"Recommended primary protocol: {rec_proto}")
    print(f"Reason: {rec_reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
