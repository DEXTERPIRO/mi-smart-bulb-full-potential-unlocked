"""Device layer: protocol-agnostic types, adapter interface, and Yeelight LAN driver."""

from mi_ambient.device.adapter import BulbAdapter
from mi_ambient.device.types import (
    TESTED_LIMITS,
    BulbCommandError,
    BulbConnectionError,
    BulbState,
    ColorFlowSpec,
    ConnectionStatus,
    FlowStep,
    ProtocolLimits,
    clamp_rgb,
    hex_to_rgb,
    rgb_to_hex,
)

__all__ = [
    "BulbAdapter",
    "BulbCommandError",
    "BulbConnectionError",
    "BulbState",
    "ColorFlowSpec",
    "ConnectionStatus",
    "FlowStep",
    "ProtocolLimits",
    "TESTED_LIMITS",
    "clamp_rgb",
    "hex_to_rgb",
    "rgb_to_hex",
]
