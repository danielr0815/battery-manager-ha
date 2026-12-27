"""Validate the decision register and export searchable local trace tables."""

import argparse
import csv
import io
import re
from collections import defaultdict
from functools import cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

from scripts.check_test_execution import Identity, inventory
from scripts.requirements.privacy import public
from scripts.update_test_references import (
    LINK,
    ROOT,
    javascript,
    python_declarations,
    update,
)

BASE = ROOT / "docs/anforderungen"


@cache
def symbols(path: Path) -> dict[str, int]:
    """Resolve declarations, not references, in the project's source formats."""
    if path.suffix == ".py":
        return python_declarations(path)
    source = path.read_text(encoding="utf-8")
    found = {}
    if path.suffix == ".js":
        source = javascript(source)
        owner = ""
        for line, text in enumerate(source.splitlines(), 1):
            if match := re.match(r"^(?:export )?class (\w+)", text):
                owner = match[1]
            elif text.startswith("}"):
                owner = ""
            elif match := re.match(r"^(?:export )?(?:async )?function (\w+)\(", text):
                found[match[1]] = line
            elif owner and (match := re.match(r"^  (?:(?:async|set) )?(\w+)\(", text)):
                found[f"{owner}.{match[1]}"] = line
    elif path.suffix == ".yaml":
        block = ""
        for line, text in enumerate(source.splitlines(), 1):
            if match := re.match(r"^(\w+):", text):
                block = match[1]
                if block == "actions":
                    found[block] = line
            if block == "triggers" and (match := re.match(r"^    id: (\w+)$", text)):
                found[f"triggers.{match[1]}"] = line
    return found


def decisions(path: Path, rules: set[str]):
    primary = {}
    entries = {}
    supplementary = False
    for line, row in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if row.startswith("## Ergänzende Entscheidungen"):
            supplementary = True
        if not row.startswith("| ADR-"):
            continue
        adr, title, context, impact, ids, refs = (
            part.strip() for part in row.strip("|").split("|")
        )
        if (
            adr in entries
            or not re.fullmatch(r"ADR-\d{3}", adr)
            or not all((title, context, impact, ids, refs))
        ):
            raise ValueError(f"{path}:{line}: invalid decision {adr}")
        for code in ids.split():
            if code not in rules or (not supplementary and code in primary):
                raise ValueError(f"{path}:{line}: invalid or duplicate rule {code}")
            if not supplementary:
                primary[code] = adr
        locations = []
        for ref in refs.split():
            file, name = ref.split("#")
            # Standalone chapters may resolve siblings. The project register
            # only accepts relative names in the four implementation trees.
            target = (ROOT / file).resolve()
            if path.resolve().is_relative_to(ROOT):
                allowed = (
                    bool(Path(file).parts)
                    and Path(file).parts[0]
                    in {"scripts", "custom_components", "frontend", "blueprints"}
                    and ".." not in Path(file).parts
                    and target.is_relative_to(ROOT)
                )
            else:
                allowed = target.parent == path.resolve().parent
            if not allowed:
                raise ValueError(f"{path}:{line}: invalid implementation path {file}")
            number = symbols(target).get(name)
            if not number:
                raise ValueError(f"{path}:{line}: unknown symbol {ref}")
            locations.append(f"{file}:{number}#{name}")
        entries[adr] = (title, line, ids, " ".join(locations))
    if missing := rules - primary.keys():
        raise ValueError(f"missing decisions for {sorted(missing)}")
    return primary, entries


def assignments(
    path: Path, tests: dict[Identity, int], direct: set[Identity], valid: set[str]
):
    related = {}
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream, delimiter="\t")
        if next(reader, None) != ["Datei", "Test", "Entscheidung"]:
            raise ValueError(f"{path}: invalid header")
        for file, name, adr in reader:
            key = file, name
            if key not in tests or key in direct or key in related or adr not in valid:
                raise ValueError(
                    f"{path}:{reader.line_num}: invalid assignment {key} {adr}"
                )
            related[key] = adr
    if missing := tests.keys() - direct - related.keys():
        raise ValueError(f"unassigned tests: {sorted(missing)}")
    return related


@cache
def _anchor_index(file: Path, changed: int, size: int):
    # A generated compendium can link to the same chapter thousands of times.
    text = file.read_text(encoding="utf-8")
    headings = {
        re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-")
        for heading in re.findall(r"^#+ (.+)$", text, re.M)
    }
    headings.update(re.findall(r'<a id="([^"]+)"></a>', text))
    return len(text.splitlines()), headings


def check_anchors(doc: Path, text: str) -> None:
    """Check local chapter references, files and same-document jumps."""
    for link in set(re.findall(r"\]\(([^)\n]*)\)", text)):
        target = urlsplit(link)
        if target.scheme or target.netloc:
            continue
        file = doc.parent / unquote(target.path) if target.path else doc
        if not file.is_file():
            raise ValueError(f"{doc}: missing local target {link}")
        if not target.fragment:
            continue
        mark = unquote(target.fragment)
        stat = file.stat()
        count, headings = _anchor_index(file, stat.st_mtime_ns, stat.st_size)
        if file.suffix != ".md":
            if re.fullmatch(r"L[1-9]\d*", mark) and int(mark[1:]) <= count:
                continue
            raise ValueError(f"{doc}: broken line anchor {link}")
        if mark not in headings:
            raise ValueError(f"{doc}: broken anchor {link}")


def check_source_rules(root: Path, rules: set[str]) -> None:
    """Find explicit requirement IDs even outside the chapter tables."""
    unknown = []
    for folder in (
        "docs",
        "tests",
        "custom_components",
        "frontend",
        "blueprints",
        "scripts",
    ):
        for path in sorted((root / folder).rglob("*")):
            if path == BASE / "gesamt.md":
                continue
            if (
                path.suffix not in {".md", ".py", ".js", ".mjs", ".yaml", ".yml"}
                or not path.is_file()
            ):
                continue
            text = path.read_text(encoding="utf-8")
            for code in sorted(set(re.findall(r"\bBM-[A-Z]+-\d+\b", text)) - rules):
                unknown.append(f"{path.relative_to(root)}: {code}")
    if unknown:
        raise ValueError(f"unregistered requirements: {unknown}")


def collect(*, validate_docs=True, retired=frozenset()):
    """One resolution path for legacy exports and the new documentation checks."""
    _anchor_index.cache_clear()
    tests = inventory({"pytest", "node", "browser"})
    rules = {}
    direct = defaultdict(list)
    for doc in sorted(BASE.glob("*.md")):
        text = doc.read_text(encoding="utf-8")
        if validate_docs and update(doc) != text:
            raise ValueError(f"{doc}: run scripts/update_test_references.py")
        if validate_docs:
            check_anchors(doc, text)
        if not doc.name.startswith("0"):
            continue
        for line, row in enumerate(text.splitlines(), 1):
            if not row.startswith("| <a id="):
                continue
            code = row.split("</a>", 1)[1].split(" · ", 1)[0]
            if code in rules or f'id="{code.lower()}"' not in row:
                raise ValueError(f"{doc}:{line}: duplicate or mistyped ID {code}")
            rules[code] = f"{doc.relative_to(ROOT)}:{line}"
            for name, ref, number in LINK.findall(row):
                key = ref.removeprefix("../../"), name
                if tests.get(key) != int(number):
                    raise ValueError(f"{doc}:{line}: unknown test {key}")
                direct[key].append(code)
    check_source_rules(ROOT, set(rules) | set(retired))
    primary, entries = decisions(BASE / "entscheidungen.md", set(rules))
    related = assignments(BASE / "entwurfsbezug.tsv", tests, set(direct), set(entries))
    return tests, rules, direct, primary, entries, related


def trace(output: Path | None = None) -> None:
    with (BASE / "register/ids.tsv").open(encoding="utf-8") as file:
        retired = {
            row["ID"]
            for row in csv.DictReader(file, delimiter="\t")
            if row["Status"] != "aktiv"
        }
    tests, rules, direct, primary, entries, related = collect(retired=retired)
    if output is None:
        return
    tables = {}
    primary_ids = set(primary.values())
    by_test = []
    by_rule = []
    for (file, name), line in sorted(tests.items()):
        key = file, name
        for code in direct.get(key, [""]):
            adr = primary[code] if code else related[key]
            title, number, context, locations = entries[adr]
            decision = [adr, title, f"docs/anforderungen/entscheidungen.md:{number}"]
            source = [f"{file}:{line}", name]
            proof = [code, rules.get(code, "")]
            by_test.append(source + proof + decision + [context, locations])
            if code:
                by_rule.append(proof + decision + source + [locations])
    by_symbol = [
        [
            adr,
            title,
            f"docs/anforderungen/entscheidungen.md:{line}",
            codes,
            " ".join(rules[code] for code in codes.split()),
            symbol,
            "primär" if adr in primary_ids else "ergänzend",
        ]
        for adr, (title, line, codes, locations) in entries.items()
        for symbol in locations.split()
    ]
    for filename, columns, rows in [
        (
            "entscheidungen.tsv",
            [
                "ADR",
                "Entscheidung",
                "ADR-Ort",
                "BM-Kontext",
                "Regelorte",
                "Code",
                "Zuordnung",
            ],
            by_symbol,
        ),
        (
            "tests.tsv",
            [
                "Testort",
                "Test",
                "Direkte BM-ID",
                "Regelort",
                "ADR",
                "Entscheidung",
                "ADR-Ort",
                "ADR-Kontext",
                "Code",
            ],
            by_test,
        ),
        (
            "regeln.tsv",
            [
                "BM-ID",
                "Regelort",
                "ADR",
                "Entscheidung",
                "ADR-Ort",
                "Testort",
                "Direkter Test",
                "Code",
            ],
            sorted(by_rule),
        ),
    ]:
        stream = io.StringIO()
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)
        public(stream.getvalue())
        tables[filename] = stream.getvalue()
    output.mkdir(parents=True, exist_ok=True)
    for filename, content in tables.items():
        (output / filename).write_text(content, encoding="utf-8", newline="\n")
    print(
        f"{len(rules)} rules, {len(entries)} decisions, {len(tests)} definitions, {len(direct)} directly linked, {len(related)} by decision, {len(by_rule)} direct links"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / ".codex-artifacts/trace")
    trace(parser.parse_args().output)
