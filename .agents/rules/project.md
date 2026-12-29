---
description: Core project rules for Mi Ambient. Follow in every task; these rules override PLAN.md where they differ.
trigger: always_on
---

# Mi Ambient Project Rules

Follow these rules in every task. Where they differ from `PLAN.md`, these rules win.

- Windows 10/11, Python 3.11, PySide6. Use a virtual environment and pinned versions.
- UI, services and device code stay separate. Nothing blocks the GUI thread.
- All bulb commands go through one `BulbController` with a rate limiter and latest-value-wins queue.
- Store the token with the `keyring` library (Windows Credential Manager). Never put it in code, logs, config files or git.
- Never say something works on the bulb unless the user confirms it. Label mock tests as mock.
- Do not reset the bulb or remove it from Xiaomi Home or Google Home.
- Xiaomi Home and Google Home must keep working. Exit music mode and stop all app effects when the user stops them or quits. Add a "Release bulb" tray action that stops everything and sends no more commands until resumed.
- Work only on the current phase. No placeholder buttons.
