"""Capture relationship sets, not just totals. Never export the input snapshot."""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from scripts.check_test_execution import inventory
from scripts.check_traceability import BASE, decisions
from scripts.update_test_references import LINK, ROOT

SUITES = {"pytest", "node", "browser"}
LOCAL = ROOT / ".codex-artifacts/requirements"


def chapters(base: Path = BASE):
    for path in sorted(base.glob("0[1-6]-*.md")):
        for line, row in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if row.startswith("| <a id="):
                yield path, line, row


def protection(root: Path = ROOT) -> dict[str, str]:
    files = [
        root / name
        for name in (
            "pyproject.toml",
            "uv.lock",
            "hacs.json",
            "package.json",
            "package-lock.json",
        )
    ]
    for path in ("custom_components", "frontend", "blueprints"):
        files.extend(
            p
            for p in (root / path).rglob("*")
            if p.is_file()
            and "__pycache__" not in p.parts
            and not p.name.endswith(".pyc")
        )
    files.extend((root / "tests").rglob("*golden*.json"))
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(files)
    }


def snapshot() -> dict:
    """Compare signatures without brittle source line numbers."""
    docs = sorted(
        [
            *ROOT.glob("*.md"),
            *(ROOT / "docs").rglob("*.md"),
            *(ROOT / ".github").rglob("*.md"),
            *(ROOT / "images").rglob("*.md"),
        ]
    )
    docs = [p for p in docs if not p.is_symlink()]
    tests = inventory(SUITES)
    data = {
        "Dokumente": [p.relative_to(ROOT).as_posix() for p in docs],
        "Fachquellen": [p.name for p in sorted((ROOT / "docs").glob("F-*.md"))],
        "Regeln": [],
        "Kapitelbezüge": [],
        "Entscheidungen": [],
        "ADR-Regeln": [],
        "ADR-Code": [],
        "Symbole": [],
        "Tests": [f"{file}#{name}" for file, name in sorted(tests)],
        "Entwurfsbezüge": (BASE / "entwurfsbezug.tsv")
        .read_text(encoding="utf-8")
        .splitlines()[1:],
        "Befundbezüge": [],
    }
    for _path, _line, row in chapters():
        key = row.split("</a>", 1)[1].split(" · ", 1)[0]
        data["Regeln"].append(key)
        for name, file, _ in LINK.findall(row):
            data["Kapitelbezüge"].append(f"{key} {file[6:]}#{name}")
    for row in (BASE / "befunde-079.md").read_text(encoding="utf-8").splitlines():
        if row.startswith("| "):
            for name, file, _ in LINK.findall(row):
                data["Befundbezüge"].append(
                    f"{row.split('|')[1].strip()} {file[6:]}#{name}"
                )
    _, adrs = decisions(BASE / "entscheidungen.md", set(data["Regeln"]))
    for key, (_, _, rules, symbols) in adrs.items():
        data["Entscheidungen"].append(key)
        data["ADR-Regeln"].extend(f"{key} {code}" for code in rules.split())
        for symbol in symbols.split():
            stable = re.sub(r":\d+#", "#", symbol)
            data["ADR-Code"].append(f"{key} {stable}")
            data["Symbole"].append(stable)
    data["Symbole"] = sorted(set(data["Symbole"]))
    for k in data:
        data[k].sort()
    return {"schema": 1, "Bestand": data, "Produktschutz": protection()}


def totals(data: dict) -> dict:
    return {key: len(rows) for key, rows in data["Bestand"].items()}


def difference(before: dict, after: dict) -> dict:
    if (
        before["schema"] != 1
        or after["schema"] != 1
        or before["Bestand"].keys() != after["Bestand"].keys()
    ):
        raise ValueError("Unvereinbare Inventare")
    changes = {}
    for group, items in after["Bestand"].items():
        a, b = Counter(before["Bestand"][group]), Counter(items)
        changes[group] = {
            "vorher": a.total(),
            "nachher": b.total(),
            "entfernt": sorted((a - b).elements()),
            "ergänzt": sorted((b - a).elements()),
        }
    old, new = before["Produktschutz"], after["Produktschutz"]
    return {
        "Bestand": changes,
        "Produktabweichungen": sorted(
            k for k in old.keys() | new.keys() if old.get(k) != new.get(k)
        ),
    }


def encode(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
