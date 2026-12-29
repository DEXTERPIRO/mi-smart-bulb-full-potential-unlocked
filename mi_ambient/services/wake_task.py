"""Windows Task Scheduler helper to wake the PC before sunrise.

Creates a daily per-user task with `-WakeToRun` so Windows can attempt to wake
from sleep before the sunrise ramp starts.

Limits of Windows wake timers:
- Works best from classic S3 sleep with AC power connected.
- Does NOT wake a PC from full shutdown (S5) or unplugged hibernation on most laptops.
- Many Modern Standby (S0 Low Power Idle) laptops ignore wake timers on battery.
- Requires "Allow wake timers" to be enabled in Windows Power Options.
- If Windows requires a login password on wake, the app only starts automatically
  if it was already running in the tray before sleep.
"""

from __future__ import annotations

from datetime import timedelta
import subprocess
import sys
from typing import Callable

from mi_ambient.services.alarm_service import compute_next_alarm_datetime

TASK_NAME = "MiAmbientSunriseWake"

WAKE_LIMITS_TEXT = (
    "Windows wake timer limits:\n"
    "• Works best from Sleep (S3) while plugged into AC power.\n"
    "• Cannot wake a PC from full shutdown (S5) on most laptops.\n"
    "• Modern Standby (S0) laptops may ignore wake timers on battery.\n"
    "• Requires 'Allow wake timers' enabled in Windows Power Options.\n"
    "• Keep Mi Ambient running in the tray before sleep so the sunrise runs on wake."
)


def compute_wake_time_hhmm(alarm_time_hhmm: str, sunrise_minutes: int, lead_minutes: int = 2) -> str:
    """Return HH:MM for the scheduled wake time before sunrise begins."""
    alarm_dt = compute_next_alarm_datetime(alarm_time_hhmm)
    wake_dt = alarm_dt - timedelta(minutes=max(1, int(sunrise_minutes)) + max(1, int(lead_minutes)))
    return wake_dt.strftime("%H:%M")


def build_register_wake_task_command(wake_hhmm: str, task_name: str = TASK_NAME) -> list[str]:
    """Build PowerShell command to register a daily WakeToRun scheduled task."""
    script = (
        f"$action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument '/c exit 0'; "
        f"$trigger = New-ScheduledTaskTrigger -Daily -At '{wake_hhmm}'; "
        f"$settings = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -AllowStartIfOnBatteries; "
        f"Register-ScheduledTask -TaskName '{task_name}' -Action $action -Trigger $trigger -Settings $settings -Force"
    )
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]


def build_remove_wake_task_command(task_name: str = TASK_NAME) -> list[str]:
    script = f"Unregister-ScheduledTask -TaskName '{task_name}' -Confirm:$false -ErrorAction SilentlyContinue"
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]


RunnerFn = Callable[[list[str]], tuple[int, str]]


def _default_runner(cmd: list[str]) -> tuple[int, str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    output = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, output.strip()


class WakeTaskManager:
    """Manages the optional Windows wake-before-sunrise scheduled task."""

    def __init__(self, runner: RunnerFn | None = None, task_name: str = TASK_NAME) -> None:
        self._runner = runner or _default_runner
        self._task_name = task_name

    @property
    def is_supported(self) -> bool:
        return sys.platform == "win32"

    def enable_wake_task(self, alarm_time_hhmm: str, sunrise_minutes: int, lead_minutes: int = 2) -> str:
        wake_hhmm = compute_wake_time_hhmm(alarm_time_hhmm, sunrise_minutes, lead_minutes)
        cmd = build_register_wake_task_command(wake_hhmm, self._task_name)
        code, out = self._runner(cmd)
        if code != 0:
            raise RuntimeError(f"Failed to register wake task (code {code}): {out}")
        return wake_hhmm

    def disable_wake_task(self) -> None:
        cmd = build_remove_wake_task_command(self._task_name)
        code, out = self._runner(cmd)
        if code != 0:
            raise RuntimeError(f"Failed to remove wake task (code {code}): {out}")
