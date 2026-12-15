"""The entity catalog (ildevice_ha/translations) and the integration's translations made from it."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from ildevice_ha.entity_translations import LANGUAGES, entity_translations

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "ildevice"
STRINGS = json.loads((COMPONENT / "strings.json").read_text())
TRANSLATIONS = sorted((COMPONENT / "translations").glob("*.json"))
PLACEHOLDER = re.compile(r"\{(\w+)\}")


def _flat(node: dict, prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in node.items():
        if isinstance(value, dict):
            out.update(_flat(value, f"{prefix}{key}."))
        else:
            out[prefix + key] = value
    return out


def test_the_integration_holds_the_catalog_as_synced():
    """Edit ildevice_ha/translations, then run `python tools/sync_translations.py`."""
    result = subprocess.run([sys.executable, str(ROOT / "tools" / "sync_translations.py"), "--check"],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_every_catalog_language_is_a_translation_of_the_integration():
    assert sorted(path.stem for path in TRANSLATIONS) == sorted(LANGUAGES)


def test_english_matches_strings():
    assert json.loads((COMPONENT / "translations" / "en.json").read_text()) == STRINGS


@pytest.mark.parametrize("path", TRANSLATIONS, ids=lambda p: p.name)
def test_translation_keys_and_placeholders(path: Path):
    source = _flat(STRINGS)
    translated = _flat(json.loads(path.read_text()))
    assert sorted(source.keys() - translated.keys()) == [], "missing keys"
    assert sorted(translated.keys() - source.keys()) == [], "extra keys"
    for key, text in source.items():
        assert set(PLACEHOLDER.findall(translated[key])) == set(PLACEHOLDER.findall(text)), key


@pytest.mark.parametrize("path", [COMPONENT / "strings.json", *TRANSLATIONS], ids=lambda p: p.name)
def test_no_key_appears_twice(path: Path):
    def no_duplicates(pairs):
        keys = [key for key, _ in pairs]
        assert len(keys) == len(set(keys)), sorted({key for key in keys if keys.count(key) > 1})
        return dict(pairs)

    json.loads(path.read_text(), object_pairs_hook=no_duplicates)


@pytest.mark.parametrize("language", LANGUAGES)
def test_catalog_keys_are_slugs_and_every_entity_has_a_name_or_states(language: str):
    """Keys are what `IlEntity` makes of a name: lower case, digits and underscores."""
    for platform, entities in entity_translations(language).items():
        for key, entry in entities.items():
            assert re.fullmatch(r"[a-z0-9_]+", key), f"{platform}.{key}"
            assert entry.get("name") or entry.get("state") or entry.get("state_attributes"), f"{platform}.{key}"


def test_an_unknown_language_is_refused():
    with pytest.raises(ValueError):
        entity_translations("xx")
