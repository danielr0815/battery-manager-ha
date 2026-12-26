"""Verify the documented test identities against the current JUnit results."""

import argparse
import csv
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from scripts.update_test_references import LINK, ROOT

Identity = tuple[str, str]
Reports = dict[str, Counter[Identity]]


def results(path: Path, suite: str) -> Counter[Identity]:
    """Fail closed on skipped or failed variants, including parametrized tests."""
    passed: Counter[Identity] = Counter()
    for case in ET.parse(path).iter("testcase"):
        title = case.attrib["name"]
        source = case.get("classname", "")
        if any(case.find(tag) is not None for tag in ("failure", "error", "skipped")):
            raise ValueError(f"{path}: incomplete result {source} {title}")
        if suite == "pytest":
            title = title.partition("[")[0]
        elif suite == "node":
            # Node's built-in JUnit reporter only supplies classname="test".
            source = ""
        passed[source, title] += 1
    if not passed:
        raise ValueError(f"{path}: empty test report")
    return passed


def targets(title: str, ref: str) -> tuple[str, list[Identity]]:
    path = Path(ref.removeprefix("../../"))
    if path.suffix == ".py":
        return "pytest", [(".".join(path.with_suffix("").parts), title)]
    suite = "browser" if path.parent.name == "browser" else "node"
    source = path.name if suite == "browser" else ""
    if "${language}" in title:
        return suite, [
            (source, title.replace("${language}", lang)) for lang in ("de", "en")
        ]
    if "${width}" in title:
        return suite, [
            (source, "dashboard layout › " + title.replace("${width}", str(width)))
            for width in (320, 390, 768, 960, 1200)
        ]
    return suite, [(source, title)]


def verify(row: str, reports: Reports) -> tuple[int, list[str]]:
    count = 0
    missing = []
    for title, ref, _ in LINK.findall(row):
        suite, ids = targets(title, ref)
        if suite not in reports:
            continue
        for key in ids:
            matches = reports[suite][key]
            if not matches or (suite == "node" and matches != 1):
                missing.append(f"{ref} {key[1]} ({matches})")
            count += matches
    return count, missing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for suite in ("pytest", "node", "browser"):
        parser.add_argument(f"--{suite}", type=Path)
    parser.add_argument("--csv", type=Path, help="write the per-rule execution record")
    args = parser.parse_args()
    reports = {
        group: results(path, group)
        for group, path in vars(args).items()
        if path and group != "csv"
    }
    if not reports or (args.csv and len(reports) != 3):
        parser.error(
            "Provide JUnit reports for the relevant suites (all three for CSV)"
        )
    evidence = ROOT / "docs/anforderungen"
    rows = []
    errors = 0
    for doc in sorted(evidence.glob("*.md")):
        for index, row in enumerate(doc.read_text(encoding="utf-8").splitlines(), 1):
            count, missing = verify(row, reports)
            for problem in missing:
                print(f"{doc.name}:{index}: no unique passing proof for {problem}")
                errors += 1
            if row.startswith("| <a id="):
                code = row.split("</a>", 1)[1].split(" · ", 1)[0]
            elif doc.name == "befunde-079.md" and LINK.search(row):
                code = row.split("|")[1].strip()
            else:
                continue
            if args.csv and count == 0:
                print(f"{code}: no passing test")
                errors += 1
            rows.append(
                (
                    code,
                    doc.name,
                    index,
                    count,
                    "offen" if missing or not count else "bestanden",
                )
            )
    if args.csv:
        with args.csv.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file, delimiter=";")
            writer.writerow(("ID", "Quelle", "Zeile", "Prüffälle", "Software"))
            writer.writerows(rows)
    print(f"{len(rows)} rules and findings, {errors} errors ({', '.join(reports)})")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
