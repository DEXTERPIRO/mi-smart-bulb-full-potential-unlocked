# Bulb Compatibility Report

- **Bulb:** Mi LED Smart Color Bulb (MJDPL02YL, yeelink.light.color7)
- **Probe date:** 2026-12-29 20:10:42
- **Python:** 3.11.9
- **python-miio:** 0.5.12
- **yeelight:** 0.7.17
- **Security:** Device token, IP address, and MAC address are intentionally omitted.

## Recommendation

- **Primary protocol:** **Yeelight LAN (TCP 55443)**
- **Rationale:** Confirmed 11/11 visual checks; music mode worked and exited cleanly (fastest user-confirmed smooth rate: 20 Hz). Requires no per-command encryption token once LAN control is enabled, and supports low-latency streaming via music mode.

- **Confirmed Yeelight color temperature range (tested points):** 1700 K – 6500 K (confirmed: 1700K, 2700K, 4000K, 6500K)

## 1. miIO (`python-miio`)

- **`info()`:** OK
  - `model`: `yeelink.light.color7`
  - `firmware_version`: `2.0.8_0012`
  - `hardware_version`: `esp8266`
- **`status()`:** OK
  - `is_on`: `True`
  - `brightness`: `100`
  - `rgb`: `None`
  - `color_temp`: `5000`
  - `color_mode`: `2`
  - `developer_mode`: `False`
- **Raw `get_prop`:** `{"power": "on", "bright": "100", "ct": "5000", "rgb": "8388736", "color_mode": "2", "lan_ctrl": "0", "music_on": "0"}`
- **`set_ps cfg_lan_ctrl 1`:** Response `['ok']`
- **Read latency:** min=54.5 ms, median=56.7 ms, p95=152.4 ms, max=152.4 ms (n=5, errors=0)

| Test | Command | Visual Confirmation | Send/RTT | Detail |
| --- | --- | --- | --- | --- |
| Power OFF | OK | Confirmed (y) | 64.6 ms |  |
| Power ON | OK | Confirmed (y) | 154.9 ms |  |
| RGB Red (255, 0, 0) | OK | Confirmed (y) | 78.1 ms |  |
| RGB Green (0, 255, 0) | OK | Confirmed (y) | 114.2 ms |  |
| RGB Blue (0, 0, 255) | OK | Confirmed (y) | 119.6 ms |  |
| Brightness 20% | OK | Confirmed (y) | 80.1 ms |  |
| Brightness 100% | OK | Confirmed (y) | 33.5 ms |  |
| Color temp 2700K | OK | Confirmed (y) | 66.8 ms |  |
| Color temp 6500K | OK | Confirmed (y) | 110.8 ms |  |
| Color temp 1700K | OK | Confirmed (y) | 82.4 ms |  |

## 2. Yeelight LAN (`yeelight`, TCP 55443)

- **TCP 55443 initially open:** No
- **TCP 55443 after enable attempt:** Yes
- **`get_properties()`:** OK — `{"power": "on", "bright": "100", "ct": "5000", "rgb": "8388736", "hue": "300", "sat": "100", "color_mode": "2", "flowing": "0", "delayoff": "0", "music_on": "0", "bg_power": "None", "bg_flowing": "None", "bg_ct": "None", "bg_bright": "None", "bg_hue": "None", "bg_sat": "None", "bg_rgb": "None", "nl_br": "None", "active_mode": "None", "current_brightness": "100"}`
- **Standard `get_properties` latency:** min=23.1 ms, median=41.8 ms, p95=79.4 ms, max=79.4 ms (n=5, errors=0)
- **Standard `set_rgb` latency:** min=32.3 ms, median=115.3 ms, p95=132.2 ms, max=132.2 ms (n=5, errors=0)

| Test | Command | Visual Confirmation | Send/RTT | Detail |
| --- | --- | --- | --- | --- |
| Power OFF | OK | Confirmed (y) | 44.1 ms |  |
| Power ON | OK | Confirmed (y) | 108.8 ms |  |
| RGB Red (255, 0, 0) | OK | Confirmed (y) | 69.7 ms |  |
| RGB Green (0, 255, 0) | OK | Confirmed (y) | 105.1 ms |  |
| RGB Blue (0, 0, 255) | OK | Confirmed (y) | 87.6 ms |  |
| Brightness 20% | OK | Confirmed (y) | 141.2 ms |  |
| Brightness 100% | OK | Confirmed (y) | 33.5 ms |  |
| Color temp 1700K | OK | Confirmed (y) | 49.2 ms |  |
| Color temp 2700K | OK | Confirmed (y) | 30.1 ms |  |
| Color temp 4000K | OK | Confirmed (y) | 90.7 ms |  |
| Color temp 6500K | OK | Confirmed (y) | 30.5 ms |  |

## 3. Yeelight Music Mode

- **`start_music()`:** OK
- **`stop_music()` exited cleanly:** Yes
- **Post-exit `get_properties()` responded:** Yes
- **Client-side TCP send time:** min=0.1 ms, median=0.1 ms, p95=0.1 ms, max=0.1 ms (n=10, errors=0)
  - _Note: Yeelight music mode does not send reply packets, so this measures local TCP send time rather than physical bulb latency._
- **Fastest user-confirmed reliable rate:** 20 Hz

| Target Hz | Sent | Errors | Achieved Hz | Median Send | Visual Smoothness | Detail |
| --- | --- | --- | --- | --- | --- | --- |
| 2 Hz | 5 | 0 | 2.0 Hz | 0.11 ms | Confirmed (y) |  |
| 5 Hz | 12 | 0 | 5.0 Hz | 0.08 ms | Confirmed (y) |  |
| 10 Hz | 25 | 0 | 10.0 Hz | 0.08 ms | Confirmed (y) |  |
| 15 Hz | 38 | 0 | 15.0 Hz | 0.08 ms | Confirmed (y) |  |
| 20 Hz | 50 | 0 | 20.0 Hz | 0.08 ms | Confirmed (y) |  |

## Notes & Compatibility Reminders

- Keep the bulb paired in Xiaomi Home and Google Home; do not reset it.
- Always exit music mode when stopping effects or quitting the app.
- Treat only user-confirmed (`y`) rows above as verified on the physical bulb.
