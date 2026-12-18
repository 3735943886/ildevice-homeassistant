"""IL descriptor -> typed objects (specification: il.md, section 1)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

# The value types of the IL. A property of any other type is skipped, not an error.
TYPES = ("binary", "number", "select", "text", "trigger", "event", "image")
# The types a field of an event's `data` may have (il.md P-9).
FIELD_TYPES = ("binary", "number", "select", "text")
DEFAULT_CONTENT_TYPE = "image/png"
SERIES = ("gauge", "counter")
CATEGORIES = ("diagnostic", "config")
_FIELD_NAME = re.compile(r"[a-z0-9_]+")


class DescriptorError(ValueError):
    """The document is not a usable descriptor."""


@dataclass(frozen=True)
class Requires:
    """A condition on another property that must hold for a write to be accepted (il.md, section 3):
    a binary property that is `true`, or (`in_` given) a select whose value is one of `in_`."""

    prop: str
    in_: tuple[str, ...] | None = None

    def met(self, values: Mapping[str, Any]) -> bool:
        """A value that has not been reported does not satisfy it."""
        value = values.get(self.prop)
        if self.in_ is None:
            return value is True
        return isinstance(value, str) and value in self.in_


@dataclass(frozen=True)
class Field:
    """One field of an event's `data`: a value an occurrence may carry (il.md P-9, V-6)."""

    name: str
    type: str
    options: tuple[str, ...] = ()
    unit: str | None = None
    klass: str | None = None
    label: str | None = None


@dataclass(frozen=True)
class Prop:
    name: str
    type: str
    rw: bool = False
    role: str | None = None
    requires: Requires | None = None
    group: str | None = None
    unit: str | None = None
    min: float | None = None
    max: float | None = None
    step: float | None = None
    options: tuple[str, ...] = ()
    label: str | None = None
    klass: str | None = None  # the property's `class`: what kind of value it is
    series: str | None = None  # "gauge" (default) or "counter"
    category: str | None = None  # "diagnostic" | "config" | None
    enabled_by_default: bool = True  # False: registered, but out of use until the user turns it on (il.md 11.4)
    content_type: str | None = None  # an image's media type (`image/png`, `image/jpeg`, ...)
    data: dict[str, Field] | None = None
    """An event's declared `data` fields; `None` when it declares none (its occurrences are then bare kinds)."""
    x_mqtt: dict[str, str] = field(default_factory=dict)

    @property
    def writable(self) -> bool:
        return self.rw or self.type == "trigger"


@dataclass(frozen=True)
class Group:
    """A named sub-unit of properties (`group`) that is its own composite: it has its own `kind`."""

    name: str
    kind: str
    klass: str | None
    label: str | None


@dataclass(frozen=True)
class Descriptor:
    il: int
    id: str
    source: str | None
    kind: str | None
    klass: str | None  # the descriptor's `class`: a refinement of `kind`
    label: str | None
    vendor: str | None
    model: str | None
    identifiers: dict[str, str]
    props: dict[str, Prop]
    x_mqtt: dict[str, str]
    groups: dict[str, Group] = field(default_factory=dict)
    """Groups that carry a `kind`; a group without one is only a label for its properties."""

    @property
    def display_name(self) -> str:
        return self.label or self.model or self.id


def _opt_str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _opt_num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _one_of(value: Any, allowed: tuple[str, ...]) -> str | None:
    return value if value in allowed else None


def _unit(value: Any) -> str | None:
    # micro is U+03BC; a producer that wrote U+00B5 means the same (il.md U-2)
    unit = _opt_str(value)
    return unit.replace("\u00b5", "\u03bc") if unit else unit


def _requires(value: Any) -> Requires | None:
    if isinstance(value, str) and value:
        return Requires(value)
    if isinstance(value, dict) and _opt_str(value.get("prop")):
        allowed = value.get("in")
        if isinstance(allowed, list) and allowed and all(isinstance(o, str) for o in allowed):
            return Requires(value["prop"], tuple(allowed))
    return None


def _content_type(doc: dict) -> str | None:
    if doc["type"] != "image":
        return None
    value = _opt_str(doc.get("content_type"))
    return value.lower() if value and value.lower().startswith("image/") else DEFAULT_CONTENT_TYPE


def _options(value: Any) -> tuple[str, ...]:
    return tuple(o for o in value if isinstance(o, str)) if isinstance(value, list) else ()


def _field(name: Any, doc: Any) -> Field | None:
    if not isinstance(name, str) or not _FIELD_NAME.fullmatch(name):
        return None
    if not isinstance(doc, dict) or doc.get("type") not in FIELD_TYPES:
        return None
    options = _options(doc.get("options")) if doc["type"] == "select" else ()
    if doc["type"] == "select" and not options:
        return None
    return Field(
        name=name,
        type=doc["type"],
        options=options,
        unit=_unit(doc.get("unit")) if doc["type"] == "number" else None,
        klass=_opt_str(doc.get("class")),
        label=_opt_str(doc.get("label")),
    )


def _data(doc: dict) -> dict[str, Field] | None:
    """An event's `data`: the fields it declares (a field that is not a usable one is skipped)."""
    raw = doc.get("data")
    if doc["type"] != "event" or not isinstance(raw, dict):
        return None
    return {f.name: f for name, body in raw.items() if (f := _field(name, body)) is not None}


def _str_map(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    return {k: v for k, v in value.items() if isinstance(k, str) and isinstance(v, str)}


def _parse_prop(name: str, doc: Any) -> Prop | None:
    if not isinstance(doc, dict) or doc.get("type") not in TYPES:
        return None
    return Prop(
        name=name,
        type=doc["type"],
        rw=doc.get("rw") is True and doc["type"] != "image",  # an image is only read
        role=_opt_str(doc.get("role")),
        requires=_requires(doc.get("requires")),
        group=_opt_str(doc.get("group")),
        unit=_unit(doc.get("unit")),
        min=_opt_num(doc.get("min")),
        max=_opt_num(doc.get("max")),
        step=_opt_num(doc.get("step")),
        options=_options(doc.get("options")),
        label=_opt_str(doc.get("label")),
        klass=_opt_str(doc.get("class")),
        series=_one_of(doc.get("series"), SERIES),
        category=_one_of(doc.get("category"), CATEGORIES),
        enabled_by_default=doc.get("enabled_by_default") is not False,
        content_type=_content_type(doc),
        data=_data(doc),
        x_mqtt=_str_map(doc.get("x-mqtt")),
    )


def parse_descriptor(doc: Any) -> Descriptor:
    """Parse a descriptor document (already JSON-decoded). Unknown fields are ignored and a
    property of an unknown type is skipped, as the compatibility rules say."""
    if not isinstance(doc, dict):
        raise DescriptorError("a descriptor is a JSON object")
    device_id = doc.get("id")
    if not isinstance(device_id, str) or not device_id:
        raise DescriptorError("a descriptor needs an id")
    raw_props = doc.get("props")
    if not isinstance(raw_props, dict):
        raise DescriptorError("a descriptor needs props")
    props = {name: prop for name, body in raw_props.items() if (prop := _parse_prop(name, body)) is not None}
    raw_groups = doc.get("groups")
    groups = {
        name: Group(name, body["kind"], _opt_str(body.get("class")), _opt_str(body.get("label")))
        for name, body in (raw_groups.items() if isinstance(raw_groups, dict) else ())
        if isinstance(body, dict) and _opt_str(body.get("kind"))
    }
    il = doc.get("il")
    return Descriptor(
        il=il if isinstance(il, int) and not isinstance(il, bool) else 0,
        id=device_id,
        source=_opt_str(doc.get("source")),
        kind=_opt_str(doc.get("kind")),
        klass=_opt_str(doc.get("class")),
        label=_opt_str(doc.get("label")),
        vendor=_opt_str(doc.get("vendor")),
        model=_opt_str(doc.get("model")),
        identifiers=_str_map(doc.get("identifiers")),
        props=props,
        x_mqtt=_str_map(doc.get("x-mqtt")),
        groups=groups,
    )
