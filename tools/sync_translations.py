"""Write the entity catalog (ildevice_ha/translations) into custom_components/ildevice.

usage: python tools/sync_translations.py [--check]

strings.json and translations/en.json get the English `entity` section, and translations/<lang>.json the one of
its language; their other sections are kept. With --check nothing is written, and the exit status says whether a
file is out of date.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ildevice_ha.entity_translations import LANGUAGES, entity_translations  # noqa: E402

COMPONENT = ROOT / "custom_components" / "ildevice"


def targets() -> list[tuple[Path, str]]:
    return [(COMPONENT / "strings.json", "en"), *((COMPONENT / "translations" / f"{lang}.json", lang) for lang in LANGUAGES)]


def render(path: Path, language: str) -> str:
    document = json.loads(path.read_text(encoding="utf-8"))
    document["entity"] = entity_translations(language)
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def main(argv: list[str]) -> int:
    check = argv == ["--check"]
    if argv and not check:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    stale = []
    for path, language in targets():
        text = render(path, language)
        if path.read_text(encoding="utf-8") != text:
            stale.append(path.relative_to(ROOT))
            if not check:
                path.write_text(text, encoding="utf-8")
    for path in stale:
        print(f"{'out of date' if check else 'updated'}: {path}")
    return 1 if check and stale else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
