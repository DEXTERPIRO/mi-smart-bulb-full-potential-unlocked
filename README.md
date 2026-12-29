# Mi Smart Bulb — Full Potential Unlocked (`Mi Ambient`)

A local Windows desktop controller for the **Mi LED Smart Color Bulb (MJDPL02YL / `yeelink.light.color7`)**, built with Python 3.11 and PySide6.

Controls your bulb directly over your LAN (Yeelight TCP `55443`) with zero cloud delay—while keeping **Xiaomi Home** and **Google Home** working normally.

## Features

- **Basic Controls:** Power On/Off, RGB/HEX picker, Brightness (`1–100%`), Colour Temperature (`1700–6500 K`), online status polling, and automatic reconnect.
- **Screen Sync:** Low-resolution `mss` + NumPy capture with `Average`, `Dominant`, `Centre`, and `Multi-region` modes, smoothing, sensitivity, brightness multiplier, change threshold, and **5 quick presets** (`Balanced`, `Cinema`, `Gaming`, `Vivid`, `Subtle`). Uses Yeelight music mode (verified up to `20 Hz` in [COMPATIBILITY.md](COMPATIBILITY.md)). Stopping sync restores the previous light state.
- **Music Sync:** Windows system audio via **WASAPI loopback** (`PyAudioWPatch`) and **NumPy FFT** with `Disco Party (Neon Jumps)`, `Bass Reactive`, `Beat Reactive`, `Frequency Colour (R/G/B)`, and `Smooth Ambience` modes, plus Sensitivity and Speed sliders.
- **Presets:** 8 built-in lighting presets stored locally in SQLite with **Create**, **Rename**, and **Delete**.
- **Effects:** Native Yeelight on-bulb colour flows (`Breathing`, `Candlelight`, `Smooth Rainbow`, `Sunset Fade`, `Ocean Pulse`, `Slow Alert Pulse`). Flashing effects are safety-capped at **≤ 2 flashes/sec**.
- **Alarm & Sunrise:**
  - Authenticated LAN HTTP endpoint (`GET /ping`, `POST /alarm/start`, `POST /alarm/stop`) secured by a random shared secret stored in **Windows Credential Manager** (`keyring`).
  - Top-priority alarm sequence (preempts screen/music sync and effects, ramps brightness while flashing ≤ 2 Hz, then switches to bright white).
  - Daily sunrise schedule (`1700 K → 4500 K`) with optional Windows `WakeToRun` scheduled task.
- **System Tray & Desktop Integration:** Dark theme, single-instance lock, minimize to tray, **Release bulb / Resume bulb** action (stops everything and sends no more commands until resumed), **Start with Windows**, and clean exit of music mode on stop/quit.

## Hardware Compatibility

Verified on physical hardware (`MJDPL02YL`, `yeelink.light.color7`, firmware `2.0.8_0012`)—see [COMPATIBILITY.md](COMPATIBILITY.md):

- **Primary protocol:** Yeelight LAN (`TCP 55443`) — 11/11 checks confirmed.
- **Music mode:** Confirmed smooth from `2 Hz` up to `20 Hz` (0 errors).
- **Color temperature:** `1700 K – 6500 K` confirmed.
- **Fallback enable:** `tools/probe.py` can enable LAN control via miIO (`set_ps cfg_lan_ctrl 1`) without resetting the bulb.

## Setup (Windows 10/11, Python 3.11)

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install PySide6==6.12.1 keyring==25.7.0 yeelight==0.7.17 mss==10.2.0 numpy==2.4.6 PyAudioWPatch==0.2.12.9 pytest==9.2.0
```

*(Optional, only needed to run `tools/probe.py` with miIO or auto-enable `cfg_lan_ctrl` on Windows without C++ Build Tools:)*

```powershell
pip install PyYAML==6.0.5 android_backup==0.2.0 appdirs==1.4.4 attrs==26.1.0 click==8.5.1 construct==2.10.70 croniter==8.0.1 cryptography==51.0.1 defusedxml==0.7.1 micloud==0.6 pytz==2026.6 tqdm==4.70.2 zeroconf==0.154.1
pip install --no-deps python-miio==0.5.12
```

## Running the App

```powershell
.\.venv\Scripts\python.exe -m mi_ambient.app
```

1. Open **Settings** and enter your bulb's local IP (and optional 32-hex miIO token, stored securely in Windows Credential Manager via `keyring`).
2. Click **Save & Connect**.
3. If Windows Firewall prompts when using **Music Mode** (Screen/Music Sync) or the **Alarm HTTP Server** (port `8765`), allow access on your **Private** network.

## Running the Probe Tool (No GUI)

```powershell
.\.venv\Scripts\python.exe tools\probe.py
```

Writes a token-free compatibility report to `COMPATIBILITY.md`.

## Running Tests

All unit tests use mocks / fake backends and do **not** contact your physical bulb:

```powershell
.\.venv\Scripts\pytest.exe -v
```

## Security Notes

- Device tokens and the LAN alarm HTTP secret are stored exclusively in **Windows Credential Manager** via `keyring`—never in code, `settings.json`, logs, or git.
- Do not reset your bulb or remove it from Xiaomi Home or Google Home.
- Flashing effects and alarms are capped at **≤ 2 flashes per second**.
