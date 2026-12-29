"""Mock unit tests for on-bulb colour flow effects and <= 2 Hz flashing safety limit."""

import pytest

from mi_ambient.device.types import ColorFlowSpec, FlowStep
from mi_ambient.services.effects import EFFECTS, MIN_FLASH_STEP_MS, validate_flow_safety


def test_all_builtin_effects_pass_safety_check():
    assert len(EFFECTS) >= 5
    for effect in EFFECTS:
        validate_flow_safety(effect)
        if effect.is_flashing:
            assert all(step.duration_ms >= MIN_FLASH_STEP_MS for step in effect.steps)


def test_unsafe_fast_flash_rejected():
    unsafe = ColorFlowSpec(
        name="Too Fast",
        description="Should fail safety check",
        steps=(
            FlowStep(kind="rgb", duration_ms=100, brightness=100, rgb=(255, 0, 0)),
            FlowStep(kind="rgb", duration_ms=100, brightness=100, rgb=(0, 0, 255)),
        ),
        is_flashing=True,
    )
    with pytest.raises(ValueError):
        validate_flow_safety(unsafe)
