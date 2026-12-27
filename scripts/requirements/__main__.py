"""Reproducible migration, verification, navigation and inventory comparison."""

import argparse
import csv
import json
import subprocess
from pathlib import Path

from scripts.check_test_execution import inventory
from scripts.check_traceability import BASE
from scripts.update_test_references import update

from .catalog import anchored
from .inventory import LOCAL, SUITES, chapters, difference, encode, snapshot, totals
from .register import (
    EFFECTS,
    LIFECYCLE,
    REGISTER,
    TEST_HEADER,
    assign,
    historical_inputs,
    parse,
    require,
    rows,
    tsv,
    unique,
)
from .render import export, generated, public
from .validation import check, checked


def write(files, *, apply):
    changed = []
    for path, text in files.items():
        if not path.exists() or path.read_bytes() != text.encode("utf-8"):
            changed.append(path)
    if apply:
        for path, text in files.items():
            if path in changed:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8", newline="\n")
    return [p.name for p in changed]


def migrate():
    """Plan a repeatable import. Editable statements are never fabricated."""
    files = {}
    template, history = REGISTER / "pruefregister.vorlage", REGISTER / "historie.tsv"
    if not template.exists() and not history.exists():
        files[template], files[history] = historical_inputs(
            (BASE / "pruefregister.md").read_text(encoding="utf-8")
        )
    else:
        require(
            template.exists() and history.exists(),
            "Unvollständig importierte Prüfhistorie",
        )
    names = REGISTER / "tests.tsv"
    ids = REGISTER / "ids.tsv"
    records = unique(rows("ids.tsv", LIFECYCLE), "IDs") if ids.exists() else {}
    tests = unique(rows("tests.tsv", TEST_HEADER), "Tests") if names.exists() else {}
    files[names] = assign(inventory(SUITES), tests, records)
    active = {row[0] for row in parse(files[names], TEST_HEADER, "Tests")}
    active.update(
        row.split("</a>", 1)[1].split(" · ", 1)[0] for _, _, row in chapters()
    )
    active.update(
        row.split("|")[1].strip()
        for row in (BASE / "entscheidungen.md").read_text(encoding="utf-8").splitlines()
        if row.startswith("| ADR-")
    )
    for file in sorted((BASE / "anwendungsfaelle").glob("*.md")):
        active.update(k for k, *_ in anchored(file, 9, "UC"))
    if (BASE / "offene-punkte.md").exists():
        active.update(k for k, *_ in anchored(BASE / "offene-punkte.md", 7, "GAP"))
    if (REGISTER / "erwartungen.tsv").exists():
        active.update(row[0] for row in rows("erwartungen.tsv", EFFECTS))
    for code in active:
        require(records.get(code, ("aktiv",))[0] == "aktiv", f"{code}: stillgelegte ID")
        records.setdefault(code, ("aktiv", "", ""))
    files[ids] = tsv(LIFECYCLE, ((key, *vals) for key, vals in sorted(records.items())))
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    before = commands.add_parser("inventory", help="Lokale Bestandsaufnahme")
    before.add_argument("--output", type=Path, default=LOCAL / "vorher.json")
    migration = commands.add_parser(
        "migrate", help="Bestand einlesen und fehlende Identitäten ergänzen"
    )
    switch = migration.add_mutually_exclusive_group(required=True)
    switch.add_argument("--dry-run", action="store_true")
    switch.add_argument("--apply", action="store_true")
    record = commands.add_parser(
        "record", help="Nach Prüfung geänderte Testdefinitionen vormerken"
    )
    record.add_argument("tests", nargs="+", help="Einzeln geprüfte TEST-IDs")
    for name in ("build", "check", "export"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--base-ref", default="HEAD")
        if name == "export":
            cmd.add_argument("--output", type=Path, default=LOCAL / "export")
    compare = commands.add_parser(
        "compare", help="Verweise und Produktdateien vergleichen"
    )
    compare.add_argument("--baseline", type=Path, default=LOCAL / "vorher.json")
    compare.add_argument("--output", type=Path, default=LOCAL / "vergleich.json")
    args = parser.parse_args()
    if args.action == "inventory":
        require(
            not args.output.exists(),
            f"{args.output} existiert bereits. Anderes Ziel wählen.",
        )
        data = snapshot()
        write({args.output: encode(data)}, apply=True)
        print(totals(data))
    elif args.action == "compare":
        delta = difference(
            json.loads(args.baseline.read_text(encoding="utf-8")), snapshot()
        )
        write({args.output: encode(delta)}, apply=True)
        print({key: (v["vorher"], v["nachher"]) for key, v in delta["Bestand"].items()})
        require(
            not delta["Produktabweichungen"],
            "Dateien des Produkts oder Golden-Werte verändert",
        )
    elif args.action == "record":
        checked(record=args.tests)
        print("Quellstand aktualisiert", args.tests)
    elif args.action == "migrate":
        changes = write(migrate(), apply=args.apply)
        print("Änderungen" if args.apply else "Vorschau", changes)
    else:
        if args.action == "build":
            # Never include the old derived files among the inputs.
            links = {
                p: update(p)
                for p in sorted(BASE.glob("*.md"))
                if p.name not in {"pruefregister.md", "gesamt.md"}
            }
            write(links, apply=True)
            files = generated(checked(args.base_ref))
            for text in files.values():
                public(text)
            print("Erzeugt", write(files, apply=True))
        graph = check(args.base_ref)
        if args.action == "export":
            export(graph, args.output)
        print(graph.totals(), graph.evidence())


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        OSError,
        KeyError,
        csv.Error,
        subprocess.CalledProcessError,
    ) as error:
        raise SystemExit(f"Anforderungsprüfung fehlgeschlagen: {error}") from error
