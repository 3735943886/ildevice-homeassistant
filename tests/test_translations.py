"""The vendored ildevice-translations catalog, its Home Assistant form, and the integration's translations made from it."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from ildevice_ha.entity_translations import LANGUAGES, catalog, entity_translations, source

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
    """Run `python tools/sync_translations.py` (with `--update CHECKOUT` for a new catalog commit)."""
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


def test_the_catalog_is_vendored_with_its_source_and_license():
    vendored = ROOT / "ildevice_ha" / "translations"
    assert source()["repository"] == "https://github.com/3735943886/ildevice-translations"
    assert re.fullmatch(r"[0-9a-f]{40}", source()["commit"])
    assert "GNU GENERAL PUBLIC LICENSE" in (vendored / "COPYING").read_text()
    assert "en" in LANGUAGES


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_catalog_text_reaches_home_assistant(language: str):
    entity = entity_translations(language)
    doc = catalog(language)
    for key, prop in doc["properties"].items():
        if "name" in prop:
            assert entity["sensor"][key]["name"] == entity["switch"][key]["name"] == prop["name"], key
        if "states" in prop:
            assert entity["select"][key]["state"] == entity["sensor"][key]["state"] == prop["states"], key
        if "events" in prop:
            assert entity["event"][key]["state_attributes"]["event_type"]["state"] == prop["events"], key
    assert entity["climate"]["climate"]["state_attributes"]["fan_mode"]["state"] == doc["roles"]["fan_speed"]["states"]
    assert entity["humidifier"]["humidifier"]["state_attributes"]["mode"]["state"] == doc["roles"]["mode"]["states"]


def test_a_property_is_named_on_every_platform_it_can_land_on():
    """A property the descriptor makes a sensor on one device and a select on another keeps its name."""
    entity = entity_translations("en")
    assert entity["sensor"]["pm25"]["name"] == entity["select"]["pm25"]["name"] == catalog("en")["properties"]["pm25"]["name"]


def test_an_unknown_language_is_refused():
    with pytest.raises(ValueError):
        entity_translations("xx")
