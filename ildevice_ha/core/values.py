"""Values on the wire: decode what a producer publishes, encode what a consumer writes."""

from __future__ import annotations

import json
import math
import re
from datetime import time
from typing import Any

from .descriptor import Prop
from .transport import text as payload_text

_TRUE = ("true", "on", "1")
_FALSE = ("false", "off", "0")


def decode_value(prop: Prop, payload: str | bytes | None) -> Any:
    """A state payload as the property's value, or `None` when it is *absent* (an empty
    payload) or does not fit the type. Never raises."""
    if payload is None:
        return None
    if prop.type == "image":
        # the image itself: bytes, not text (il-mqtt.md section 3)
        data = payload.encode() if isinstance(payload, str) else bytes(payload)
        return data or None
    text = payload_text(payload)
    stripped = text.strip()
    if not stripped:
        return None
    if prop.type == "binary":
        lowered = stripped.lower()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
        return None
    if prop.type == "number":
        try:
            number = json.loads(stripped)
            if isinstance(number, bool) or not isinstance(number, int | float):
                return None
            number = float(number)
        except (ValueError, TypeError, OverflowError):
            return None
        if not math.isfinite(number):
            return None
        return int(number) if number.is_integer() else number
    if prop.type in ("select", "text"):
        return text
    return None  # a trigger never has a value


_TIME_OF_DAY = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?")


def time_of_day(value: Any) -> time | None:
    """A `time` text (`HH:MM`, 24-hour) as a time of day, or `None` when it is not one."""
    if not isinstance(value, str) or not (m := _TIME_OF_DAY.fullmatch(value.strip())):
        return None
    hour, minute, second = int(m[1]), int(m[2]), int(m[3] or 0)
    if hour > 23 or minute > 59 or second > 59:
        return None
    return time(hour, minute, second)


def number_text(value: float) -> str:
    """The canonical text of a number: an integer when it is one."""
    if float(value).is_integer() and abs(value) < 1e15:
        return str(int(value))
    return repr(float(value))


def encode_command(prop: Prop, value: Any) -> str:
    """The payload to write to a property's set topic. The producer validates and refuses a
    bad write itself; this only puts a value in the wire form."""
    if prop.type == "trigger":
        return ""
    if prop.type == "binary":
        return "true" if value in (True, "true", "on", "ON", 1, "1") else "false"
    if prop.type == "number":
        return number_text(float(value))
    return str(value)
