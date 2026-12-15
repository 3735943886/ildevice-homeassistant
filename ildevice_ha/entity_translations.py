"""Entity names and states, translated, from the ildevice-translations catalog.

`ildevice_ha/translations/` holds an unedited copy of https://github.com/3735943886/ildevice-translations at the
commit in SOURCE.json (GPL-2.0-or-later, see COPYING there): names, states and event types per property slug, and the
states of composite roles, in no platform's shape. `entity_translations(language)` turns it into the `entity` section
of Home Assistant's translation files, keyed the way `IlEntity` keys its translations.

Home Assistant reads an integration's translations only from its own `translations/<lang>.json`, so
`custom_components/ildevice` and each embedding integration keep a copy of that section, written by a sync step
(`tools/sync_translations.py` here) and checked by a test; they never edit it.
"""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

# Platforms whose entity stands for one property, keyed by the slug of its name: each gets every name.
NAMED_PLATFORMS = ("binary_sensor", "button", "event", "image", "number", "select", "sensor", "switch", "text", "time")
# Platforms whose entity shows a property's value as one of its states: a select's options, an enum sensor's states.
STATE_PLATFORMS = ("select", "sensor")
# A composite is keyed by its platform; these of its attributes show the values of the property playing a role.
ROLE_ATTRIBUTES = {("climate", "fan_mode"): "fan_speed", ("humidifier", "mode"): "mode"}


def _files():
    return resources.files(__package__) / "translations"


def _languages() -> tuple[str, ...]:
    return tuple(sorted(f.name[:-5] for f in _files().iterdir() if f.name.endswith(".json") and f.name != "SOURCE.json"))


LANGUAGES = _languages()


def catalog(language: str) -> dict[str, Any]:
    """The catalog of `language`, one of LANGUAGES, as ildevice-translations publishes it."""
    if language not in LANGUAGES:
        raise ValueError(f"no translations for {language!r}")
    return json.loads((_files() / f"{language}.json").read_text(encoding="utf-8"))


def source() -> dict[str, str]:
    """Where the catalog was copied from: `repository` and `commit`."""
    return json.loads((_files() / "SOURCE.json").read_text(encoding="utf-8"))


def entity_translations(language: str) -> dict[str, Any]:
    """The `entity` section of Home Assistant's translations for `language`, one of LANGUAGES."""
    entity: dict[str, dict[str, Any]] = {}

    def entry(platform: str, key: str) -> dict[str, Any]:
        return entity.setdefault(platform, {}).setdefault(key, {})

    doc = catalog(language)
    for key, prop in doc["properties"].items():
        if "name" in prop:
            for platform in NAMED_PLATFORMS:
                entry(platform, key)["name"] = prop["name"]
        if "states" in prop:
            for platform in STATE_PLATFORMS:
                entry(platform, key)["state"] = dict(prop["states"])
        if "events" in prop:
            entry("event", key).setdefault("state_attributes", {})["event_type"] = {"state": dict(prop["events"])}
    for (platform, attribute), role in ROLE_ATTRIBUTES.items():
        states = doc["roles"].get(role, {}).get("states")
        if states:
            entry(platform, platform).setdefault("state_attributes", {})[attribute] = {"state": dict(states)}
    return {platform: dict(sorted(keys.items())) for platform, keys in sorted(entity.items())}
