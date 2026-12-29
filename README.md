# Mi Smart Bulb — Full Potential Unlocked (`Mi Ambient`)

> **Ditch the bloated Xiaomi Home app for daily control.** Mi Ambient is **100× lighter, faster, zero-ads, zero-tracking, and 100% open-source** — unlocking the full local potential of your Mi / Yeelight smart bulb over Wi-Fi on both **Windows** and **Android (Pixel 10)**.

Controls your bulb directly over your LAN (**Yeelight TCP `55443`**) with zero cloud delay, no account logins after setup, and works even with your **PC completely off** using the standalone Android app. *(Keep the bulb paired in Xiaomi Home / Google Home if you still want voice control — do not reset it.)*

## What's Inside

### Desktop App (Windows 10/11, Python 3.11 + PySide6)

- **Basic Controls:** Power On/Off, RGB/HEX picker, Brightness (`1–100%`), Colour Temperature (`1700–6500 K`), online status polling, and automatic reconnect.
- **Screen Sync:** Low-resolution `mss` + NumPy capture with `Average`, `Dominant`, `Centre`, and `Multi-region` modes, smoothing, sensitivity, brightness multiplier, change threshold, and **5 quick presets** (`Balanced`, `Cinema`, `Gaming`, `Vivid`, `Subtle`). Uses Yeelight music mode (verified up to `20 Hz` in [COMPATIBILITY.md](COMPATIBILITY.md)). Stopping sync restores the previous light state.
- **Music Sync:** Windows system audio via **WASAPI loopback** (`PyAudioWPatch`) and **NumPy FFT** with `Disco Party (Neon Jumps)`, `Bass Reactive`, `Beat Reactive`, `Frequency Colour (R/G/B)`, and `Smooth Ambience` modes, plus Sensitivity and Speed sliders.
- **Presets:** 8 built-in lighting presets stored locally in SQLite (`%APPDATA%\MiAmbient\mi_ambient.db`) with **Create**, **Rename**, and **Delete**.
- **Effects:** Native Yeelight on-bulb colour flows (`Breathing`, `Candlelight`, `Smooth Rainbow`, `Sunset Fade`, `Ocean Pulse`, `Slow Alert Pulse`). Flashing effects are safety-capped at **≤ 2 flashes/sec**.
- **Alarm & Sunrise:**
  - Authenticated LAN HTTP endpoint (`GET /ping`, `POST /alarm/start`, `POST /alarm/stop` on port `8765`) secured by a random shared secret stored in **Windows Credential Manager** (`keyring`).
  - Top-priority alarm sequence (preempts screen/music sync and effects, ramps brightness while flashing ≤ 2 Hz, then switches to bright white).
  - Daily sunrise schedule (`1700 K → 4500 K`) with optional Windows `WakeToRun` scheduled task.
- **System Tray & Desktop Integration:** Dark theme, single-instance lock, minimize to tray, **Release bulb / Resume bulb** action (stops everything and sends no more commands until resumed), **Start with Windows**, and clean exit of music mode on stop/quit.

### Android App — "Obsidian Aurora" UI ([android_companion/](android_companion/))

Standalone **PC-free** Kotlin app with **zero ads, zero analytics, and zero third-party SDKs** (pure Android SDK + custom `Canvas` graphics):

- **Direct Wi-Fi Control (PC OFF):** Talks straight to your bulb on `TCP 55443` — no PC, cloud, or token needed.
- **Living Hero Orb & Aurora Backdrop:** Breathing luminous bulb orb with live brightness arc gauge (tap to toggle power) and atmospheric backdrop glow that mirrors your bulb colour.
- **2D HSV Colour Wheel & Spectrum Sliders:** Smooth radial colour wheel, quick glowing colour dots, Brightness slider (`1–100%`), and blackbody Kelvin slider (`1700–6500 K`).
- **8 Presets & 6 On-Bulb Effects:** Glassmorphic scene tiles with glowing preview orbs + one-tap **Stop Effect**.
- **Google Clock Wake-Up Alarm (Verified on Pixel 10):** Triggers automatically on `Firing` notifications and stops on **Snooze** or **Dismiss** — with **5 bright selectable alarm styles** (`White Flash`, `Red Flash`, `Sunrise Ramp`, `Warm Pulse`, `Colour Flash`, all capped at ≤ 2 flashes/sec and ramping to `100%`).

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
pip install -r requirements.txt
```

*(Note: `python-miio==0.5.12` declares `netifaces`, which requires Microsoft C++ Build Tools on Windows. If recreating the venv without Build Tools, install the pure-Python deps + `python-miio --no-deps`:)*

```powershell
pip install PySide6==6.12.1 keyring==25.7.0 yeelight==0.7.17 mss==10.2.0 numpy==2.4.6 PyAudioWPatch==0.2.12.9 pytest==9.2.0 pyinstaller==6.22.3
pip install PyYAML==6.0.5 android_backup==0.2.0 appdirs==1.4.4 attrs==26.1.0 click==8.5.1 construct==2.10.70 croniter==8.0.1 cryptography==51.0.1 defusedxml==0.7.1 micloud==0.6 pytz==2026.6 tqdm==4.70.2 zeroconf==0.154.1
pip install --no-deps python-miio==0.5.12
```

## Running the App

From source:
```powershell
.\.venv\Scripts\python.exe -m mi_ambient.app
```

From packaged executable:
```powershell
.\dist\MiAmbient.exe
```

1. Open **Settings** and enter your bulb's local IP (and optional 32-hex miIO token, stored securely in Windows Credential Manager via `keyring`).
2. Click **Save & Connect**.
3. If Windows Firewall prompts when using **Music Mode** (Screen/Music Sync) or the **Alarm HTTP Server** (port `8765`), allow access on your **Private** network.

## Building the Windows `.exe` (PyInstaller)

```powershell
.\.venv\Scripts\pyinstaller.exe --noconfirm --clean --onefile --windowed --name MiAmbient `
  --hidden-import keyring.backends.Windows `
  --hidden-import yeelight `
  --hidden-import pyaudiowpatch `
  --hidden-import mss `
  --hidden-import miio `
  main.py
```

Output: `dist\MiAmbient.exe`.

## Running the Tests (Mock / Offline)

All unit tests use mocks / fake backends and do **not** contact your physical bulb:

```powershell
.\.venv\Scripts\pytest.exe -v
```

## Troubleshooting

| Issue | Fix |
| --- | --- |
| **App opens the old window after updating** | Closing with `×` hides to the system tray. Right-click the tray icon → **Quit**, then relaunch. |
| **TCP `55443` closed / bulb won't connect** | Run `.\.venv\Scripts\python.exe tools\probe.py` with your bulb IP & miIO token to enable `cfg_lan_ctrl 1` (no bulb reset needed). Confirm PC and bulb share the same Wi-Fi/router. |
| **Screen Sync is black on JioHotstar / Netflix / Prime** | OTT apps use DRM (Widevine/PlayReady), so Windows screen capture receives black frames. Use **Music Sync**, **Presets**, or **Effects** for OTT content. Screen Sync works normally on YouTube, local video files (VLC/MPV), and games. |
| **Music Sync / Screen Sync won't start** | Allow inbound access for Python / `MiAmbient.exe` on your **Private** network in Windows Defender Firewall (required for Yeelight reverse-TCP music mode). |
| **Phone cannot reach PC `/ping` on port `8765`** | Confirm PC and Pixel 10 are on the same LAN, check that `network_security_config.xml` matches your PC's IPv4 address, and allow inbound TCP `8765` on the **Private** profile in Windows Firewall. |
| **Windows wake-before-sunrise doesn't wake PC** | Wake timers work best from classic Sleep (S3) on AC power, cannot wake from full shutdown (S5) on most laptops, and may be ignored in Modern Standby (S0) on battery. Ensure "Allow wake timers" is enabled in Windows Power Options and leave Mi Ambient running in the tray. |
| **Xiaomi Home / Google Home stopped responding** | Right-click the tray icon → **Stop Screen Sync** / **Stop Music Sync** / **Stop Effect** or **Release bulb** so the bulb exits music mode cleanly. |

## Security Notes

- Device tokens and the LAN alarm HTTP secret are stored exclusively in **Windows Credential Manager** via `keyring`—never in code, `settings.json`, logs, or git.
- Do not reset your bulb or remove it from Xiaomi Home or Google Home.
- Flashing effects and alarms are capped at **≤ 2 flashes per second**.
