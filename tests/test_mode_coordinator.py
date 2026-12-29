"""MOCK unit tests for ModeCoordinator mutual exclusion and Alarm top priority."""

from mi_ambient.services.mode_coordinator import ActiveMode, ModeCoordinator


def test_only_one_mode_active_at_a_time():
    stopped: list[str] = []
    coord = ModeCoordinator()
    coord.register_stop_handler(ActiveMode.SCREEN_SYNC, lambda: stopped.append("screen"))
    coord.register_stop_handler(ActiveMode.MUSIC_SYNC, lambda: stopped.append("music"))
    coord.register_stop_handler(ActiveMode.EFFECTS, lambda: stopped.append("effects"))

    assert coord.request_mode(ActiveMode.SCREEN_SYNC) is True
    assert coord.active_mode == ActiveMode.SCREEN_SYNC

    assert coord.request_mode(ActiveMode.MUSIC_SYNC) is True
    assert coord.active_mode == ActiveMode.MUSIC_SYNC
    assert stopped == ["screen"]

    assert coord.request_mode(ActiveMode.EFFECTS) is True
    assert coord.active_mode == ActiveMode.EFFECTS
    assert stopped == ["screen", "music"]

    coord.release_mode(ActiveMode.EFFECTS)
    assert coord.active_mode == ActiveMode.NONE


def test_alarm_has_top_priority():
    stopped: list[str] = []
    coord = ModeCoordinator()
    coord.register_stop_handler(ActiveMode.MUSIC_SYNC, lambda: stopped.append("music"))
    coord.register_stop_handler(ActiveMode.ALARM, lambda: stopped.append("alarm"))

    assert coord.request_mode(ActiveMode.MUSIC_SYNC) is True
    # Alarm preempts music sync
    assert coord.request_mode(ActiveMode.ALARM) is True
    assert coord.active_mode == ActiveMode.ALARM
    assert stopped == ["music"]

    # Lower-priority modes are denied while alarm is active
    assert coord.request_mode(ActiveMode.SCREEN_SYNC) is False
    assert coord.request_mode(ActiveMode.MUSIC_SYNC) is False
    assert coord.request_mode(ActiveMode.EFFECTS) is False
    assert coord.active_mode == ActiveMode.ALARM

    # Once alarm releases, normal modes work again
    coord.release_mode(ActiveMode.ALARM)
    assert coord.request_mode(ActiveMode.SCREEN_SYNC) is True
    assert coord.active_mode == ActiveMode.SCREEN_SYNC
