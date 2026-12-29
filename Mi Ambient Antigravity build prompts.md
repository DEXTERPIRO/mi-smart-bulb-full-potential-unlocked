# Mi Ambient: Antigravity build prompts

Prepared for Dexter, 29 December 2026

## How to use this

1. Create an empty folder called MiAmbient and open it in Antigravity.
2. Save your original plan in it as `PLAN.md`.
3. Paste one prompt at a time, in Planning mode. Read the agent’s plan before approving it.
4. Move on only when the “Done when” check passes on the real bulb. Then commit to git.

## Prompt 0: Project rules

```
Read PLAN.md. Create .agents/rules/project.md with these rules, and follow them in every task. Where they differ from PLAN.md, these rules win. Do not write app code yet.

- Windows 10/11, Python 3.11, PySide6. Use a virtual environment and pinned versions.
- UI, services and device code stay separate. Nothing blocks the GUI thread.
- All bulb commands go through one BulbController with a rate limiter and latest-value-wins queue.
- Store the token with the keyring library (Windows Credential Manager). Never put it in code, logs, config files or git.
- Never say something works on the bulb unless I confirm it. Label mock tests as mock.
- Do not reset the bulb or remove it from Xiaomi Home or Google Home.
- Xiaomi Home and Google Home must keep working. Exit music mode and stop all app effects when the user stops them or quits. Add a "Release bulb" tray action that stops everything and sends no more commands until resumed.
- Work only on the current phase. No placeholder buttons.
```

Done when: the rules file exists and you have read it.

## Prompt 1: Probe the bulb

```
Write tools/probe.py for my Mi LED Smart Color Bulb (MJDPL02YL, yeelink.light.color7). Build no GUI.

1. Ask me for the bulb IP and token (hidden input). Tell me how to get both without resetting the bulb, for example with Xiaomi Cloud Tokens Extractor, after reviewing that it is safe to run.
2. Test miIO with python-miio: info and status.
3. Test Yeelight LAN on TCP 55443 with the yeelight library. If it is closed, try enabling LAN control with the token (set_ps cfg_lan_ctrl 1) after asking me.
4. On each working protocol, test power, RGB, brightness and colour temperature. Ask me y/n whether the bulb visibly changed.
5. Test Yeelight music mode, and measure latency and the fastest reliable update rate.
6. Write the results to COMPATIBILITY.md and recommend one primary protocol.
```

Done when: COMPATIBILITY.md lists what you saw the bulb do. If neither protocol works, stop here and ask for a Home Assistant route.

## Prompt 2: Core and basic controls

```
Using COMPATIBILITY.md, build the BulbController and a plain PySide6 window: IP and token setup, test connection, online status, auto-reconnect, power, RGB/HEX picker, brightness and colour temperature within the tested limits. Add unit tests with a mock bulb.
```

Done when: every control changes the real bulb, and it reconnects after you switch Wi-Fi off and on.

## Prompt 3: Full interface, presets and effects

```
Turn the window into the dark themed app with the navigation from PLAN.md. Show only finished pages. Add the eight presets with SQLite create, rename and delete. Add the effects, using on-bulb colour flows where the tested protocol supports them. Keep flashing at 2 per second or slower. Add system tray, single instance and start with Windows.
```

Done when: presets survive a restart and the app keeps working from the tray.

## Prompt 4: Screen sync

```
Add screen sync: monitor selection, low-resolution capture, average, dominant, centre and multi-region modes, smoothing, sensitivity, brightness multiplier and change threshold. Set the update rate from the measurements in COMPATIBILITY.md. Use music mode only if it passed. Stopping sync restores the previous light state.
```

Done when: it runs for 30 minutes with a video without disconnecting.

## Prompt 5: Music sync

```
Add music sync using WASAPI loopback (PyAudioWPatch) and NumPy FFT, with bass, beat, frequency colour and smooth ambience modes. Add sensitivity and speed controls. Only one of screen sync, music sync, effects or alarm may drive the bulb at a time, and the alarm has top priority.
```

Done when: the light follows system audio and settles when audio stops.

## Prompt 6: Alarm and sunrise

```
Add an authenticated HTTP endpoint on the LAN with /alarm/start, /alarm/stop and /ping, using a random secret stored with keyring. Add a manual test button, the alarm sequence from PLAN.md and a sunrise schedule set inside the PC app. Add an option to wake the PC before the sunrise time with a Windows scheduled task, and tell me its limits. Do not write the Android app in this task.
```

Done when: the test button runs the alarm sequence and an unauthenticated request is rejected.

## Prompt 6B: Own Android app

```
Build a minimal Kotlin app in android_companion/ for my Pixel 10, with no ads, analytics or third-party SDKs.

1. Use NotificationListenerService to watch only Google Clock (com.google.android.deskclock).
2. First add a debug screen that logs the Clock notification fields. Wait for me to run upcoming, ringing, snooze and dismiss tests and send you the log.
3. From that log, detect ringing and stopping, ignoring upcoming and snoozed notifications.
4. Call the PC's /alarm/start and /alarm/stop with the shared secret, with a few retries. Allow plain HTTP for the local network only.
5. One screen: PC IP, secret, test connection, notification access status and last event.
6. Give me steps to install it on my phone over USB.
```

Done when: three real alarms in a row work with the screen locked, and snooze behaves as you expect.

## Prompt 7: Package

```
Run all tests and fix failures. Package with PyInstaller, write README.md with setup and troubleshooting, and check that no token or secret is in the repo or the build.
```

Done when: the .exe works after a reboot.

## If a phase fails

```
Do not add features. Here is what I did, what I expected, what happened and the log. Find the root cause, explain it, then make the smallest fix and add a test for it.
```
