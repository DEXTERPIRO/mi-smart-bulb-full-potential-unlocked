"""On-bulb colour flow effects for Yeelight LAN (flashing capped at <= 2 per second)."""

from __future__ import annotations

from mi_ambient.device.types import ColorFlowSpec, FlowStep

# Maximum allowed flash rate is 2 per second -> >= 500 ms per flash cycle step.
MIN_FLASH_STEP_MS = 500


def validate_flow_safety(flow: ColorFlowSpec) -> None:
    """Validate that flashing effects never exceed 2 flashes per second."""
    if not flow.steps:
        raise ValueError(f"Effect {flow.name!r} has no steps.")
    for step in flow.steps:
        if flow.is_flashing and step.duration_ms < MIN_FLASH_STEP_MS:
            raise ValueError(
                f"Flashing effect {flow.name!r} has step duration {step.duration_ms} ms "
                f"(< {MIN_FLASH_STEP_MS} ms minimum, max 2 flashes/sec)."
            )


EFFECTS: tuple[ColorFlowSpec, ...] = (
    ColorFlowSpec(
        name="Breathing",
        description="Soft inhale/exhale glow in cool blue-white.",
        steps=(
            FlowStep(kind="rgb", duration_ms=1800, brightness=70, rgb=(100, 175, 255)),
            FlowStep(kind="rgb", duration_ms=1800, brightness=15, rgb=(50, 110, 220)),
        ),
        repeat=0,
        is_flashing=False,
    ),
    ColorFlowSpec(
        name="Candlelight",
        description="Warm, cozy candle flicker between 1700 K and 2200 K.",
        steps=(
            FlowStep(kind="ct", duration_ms=650, brightness=55, color_temp=1900),
            FlowStep(kind="ct", duration_ms=550, brightness=35, color_temp=1700),
            FlowStep(kind="ct", duration_ms=800, brightness=62, color_temp=2100),
            FlowStep(kind="ct", duration_ms=600, brightness=42, color_temp=1800),
        ),
        repeat=0,
        is_flashing=True,
    ),
    ColorFlowSpec(
        name="Smooth Rainbow",
        description="Slow continuous cycle across the RGB spectrum.",
        steps=(
            FlowStep(kind="rgb", duration_ms=2500, brightness=75, rgb=(255, 60, 60)),
            FlowStep(kind="rgb", duration_ms=2500, brightness=75, rgb=(255, 190, 40)),
            FlowStep(kind="rgb", duration_ms=2500, brightness=75, rgb=(60, 230, 100)),
            FlowStep(kind="rgb", duration_ms=2500, brightness=75, rgb=(50, 160, 255)),
            FlowStep(kind="rgb", duration_ms=2500, brightness=75, rgb=(175, 70, 255)),
        ),
        repeat=0,
        is_flashing=False,
    ),
    ColorFlowSpec(
        name="Sunset Fade",
        description="Slow transition from golden amber through coral to twilight violet.",
        steps=(
            FlowStep(kind="rgb", duration_ms=3000, brightness=70, rgb=(255, 175, 70)),
            FlowStep(kind="rgb", duration_ms=3000, brightness=60, rgb=(255, 95, 55)),
            FlowStep(kind="rgb", duration_ms=3000, brightness=40, rgb=(140, 60, 150)),
            FlowStep(kind="rgb", duration_ms=3000, brightness=60, rgb=(255, 120, 60)),
        ),
        repeat=0,
        is_flashing=False,
    ),
    ColorFlowSpec(
        name="Ocean Pulse",
        description="Calm wave shifting between deep navy, cyan, and seafoam.",
        steps=(
            FlowStep(kind="rgb", duration_ms=2600, brightness=50, rgb=(20, 65, 190)),
            FlowStep(kind="rgb", duration_ms=2600, brightness=65, rgb=(0, 185, 220)),
            FlowStep(kind="rgb", duration_ms=2600, brightness=45, rgb=(30, 150, 145)),
        ),
        repeat=0,
        is_flashing=False,
    ),
    ColorFlowSpec(
        name="Slow Alert Pulse",
        description="Alternating amber/red pulse capped safely at <= 2 per second.",
        steps=(
            FlowStep(kind="rgb", duration_ms=600, brightness=85, rgb=(255, 60, 30)),
            FlowStep(kind="rgb", duration_ms=600, brightness=35, rgb=(255, 165, 0)),
        ),
        repeat=0,
        is_flashing=True,
    ),
)

for _effect in EFFECTS:
    validate_flow_safety(_effect)


def get_effect_by_name(name: str) -> ColorFlowSpec:
    for effect in EFFECTS:
        if effect.name == name:
            return effect
    raise KeyError(f"Unknown effect: {name!r}")
