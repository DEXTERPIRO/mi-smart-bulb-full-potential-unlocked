# Mi Ambient — Pixel 10 App (PC-Free Direct Mode)

Minimal Kotlin Android app with **zero ads, analytics, or third-party SDKs** (pure Android SDK + Kotlin stdlib).

Talks **directly to your Mi Smart Bulb over Wi-Fi (Yeelight LAN TCP `55443`)**, so the **alarm, controls, 8 presets, and on-bulb effects all work with your PC completely turned off**.

## What works PC-free vs with PC

| Feature | Works with PC OFF? |
| --- | --- |
| Google Clock Alarm (start / snooze / dismiss) | **Yes** (direct TCP `55443`) |
| Power On/Off, Brightness (`1–100%`), Colour Temp (`1700–6500 K`) | **Yes** |
| 8 Built-in Presets & 6 On-bulb Effects (`start_cf` / `stop_cf`) | **Yes** |
| Screen Sync & PC Music Sync | No (needs PC screen/audio) |

## Install on Pixel 10 over USB

1. Open **Android Studio** → **Open** → `C:\Getting Porsche\mi_bulb\android_companion`.
2. Connect your **Pixel 10** over USB (with **USB debugging** enabled in Developer options).
3. Click **Run ▶** to install **Mi Ambient Alarm**.

## First-Time Setup on Phone

1. Open **Mi Ambient Alarm**.
2. Tap **Open Notification Access Settings** → enable **Mi Ambient Google Clock Listener**.
3. Enter your **Bulb IP** (e.g. `192.168.0.55`) → tap **Save IP** → **Test Connection** (should show `Online`).
4. **Important for reliable overnight alarms:** open Android **Settings → Apps → Mi Ambient Alarm → App battery usage → Unrestricted**, and keep your phone's Wi-Fi connected overnight.
5. Tap **Test Alarm** / **Stop Alarm** to verify direct control from your phone.

## Google Clock Detection Rules (Pixel 10 Verified Log)

- **Triggers `/alarm` start:** `channelId == "Firing"` and `category == "alarm"` (non-group-summary).
- **Stops alarm (settles to `4000 K, 80%`):** removal of the active `Firing` notification (both **Snooze** and **Dismiss**).
- **Ignored:** `Upcoming Alarms v2`, `Snoozed Alarms v2`, and group summaries (`flags=0x200`).
