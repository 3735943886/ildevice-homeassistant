"""Entity names and states, translated: the one source for every integration that embeds the hub.

Home Assistant reads an integration's translations only from its own `translations/<lang>.json`, under
`component.<domain>.entity`. So `custom_components/ildevice` and each embedding integration keep a copy of this
catalog's `entity` section, written by a sync step (`tools/sync_translations.py` here) and checked by a test; they
never edit it. Keys follow `IlEntity`: the slug of the descriptor's name, its label or the readable property name.
"""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

LANGUAGES = ("en", "ko")


def entity_translations(language: str) -> dict[str, Any]:
    """The `entity` section of the translations for `language`, one of LANGUAGES."""
    if language not in LANGUAGES:
        raise ValueError(f"no entity translations for {language!r}")
    path = resources.files(__package__) / "translations" / f"entity.{language}.json"
    return json.loads(path.read_text(encoding="utf-8"))
