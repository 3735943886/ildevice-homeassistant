"""Vendor the ildevice-translations catalog and write it into custom_components/ildevice.

usage: python tools/sync_translations.py [--check | --update CHECKOUT]

Without options, strings.json and translations/en.json get the English `entity` section that
`ildevice_ha.entity_translations` makes of the vendored catalog, and translations/<lang>.json the one of its language;
their other sections are kept. With --check nothing is written, and the exit status says whether a file is out of
date. With --update, the catalog (translations/*.json and COPYING) is first copied from a clean ildevice-translations
checkout, and SOURCE.json records its commit.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

VENDORED = ROOT / "ildevice_ha" / "translations"
COMPONENT = ROOT / "custom_components" / "ildevice"
REPOSITORY = "https://github.com/3735943886/ildevice-translations"


def git(checkout: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(checkout), *args], text=True).strip()


def update(checkout: Path) -> None:
    if git(checkout, "status", "--porcelain"):
        sys.exit(f"{checkout} has uncommitted changes: vendor a commit")
    VENDORED.mkdir(exist_ok=True)
    for old in VENDORED.glob("*.json"):
        old.unlink()
    for path in sorted((checkout / "translations").glob("*.json")):
        shutil.copyfile(path, VENDORED / path.name)
    shutil.copyfile(checkout / "COPYING", VENDORED / "COPYING")
    commit = git(checkout, "rev-parse", "HEAD")
    (VENDORED / "SOURCE.json").write_text(json.dumps({"repository": REPOSITORY, "commit": commit}, indent=2) + "\n")
    print(f"vendored {REPOSITORY} at {commit}")


def render(path: Path, language: str) -> str:
    from ildevice_ha.entity_translations import entity_translations

    document = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    document["entity"] = entity_translations(language)
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def main(argv: list[str]) -> int:
    check = argv == ["--check"]
    if len(argv) == 2 and argv[0] == "--update":
        update(Path(argv[1]).resolve())
    elif argv and not check:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    from ildevice_ha.entity_translations import LANGUAGES

    targets = [(COMPONENT / "strings.json", "en"), *((COMPONENT / "translations" / f"{lang}.json", lang) for lang in LANGUAGES)]
    stale = []
    for path, language in targets:
        if not path.exists() and path.name != "strings.json":
            stale.append(path.relative_to(ROOT))
            if check:
                continue
            print(f"{path.relative_to(ROOT)} is new: translate its sections other than entity", file=sys.stderr)
        text = render(path, language)
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            if path.relative_to(ROOT) not in stale:
                stale.append(path.relative_to(ROOT))
            if not check:
                path.write_text(text, encoding="utf-8")
    for path in stale:
        print(f"{'out of date' if check else 'updated'}: {path}")
    return 1 if check and stale else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
