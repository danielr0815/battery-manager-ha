"""Stable keys and lossless import from the original evidence tables."""

import csv
import io
import re
import subprocess
from collections import defaultdict
from pathlib import Path

from scripts.check_traceability import BASE
from scripts.update_test_references import LINK, ROOT

from .inventory import chapters

REGISTER = BASE / "register"
TEST_HEADER = ("ID", "Datei", "Test")
LIFECYCLE = ("ID", "Status", "Nachfolger", "Grund")
HISTORY = ("Abschnitt", "ID", "Vorher", "F/U", "Hinweis")
EFFECTS = (
    "Erwartung",
    "Ziele",
    "Art",
    "Varianten",
    "Erwarteter Effekt",
    "Verwandte Tests",
)
ID = re.compile(
    r"(?:BM-(?:ANL|PLAN|ENER|LAST|BET|SIG)-\d{3}|BM-PRESENCE-(?:\d{2}|[1-9]\d{2})|ADR-\d{3}|UC-\d{4}|GAP-\d{4}|TEST-\d{5}(?:\.E(?:\d{2}|[1-9]\d{2,}))?)"
)


def require(ok, message: str):
    if not ok:
        raise ValueError(message)


def parse(text: str, header: tuple, source: str):
    reader = csv.reader(io.StringIO(text), delimiter="\t", strict=True)
    require(next(reader, None) == list(header), f"{source}: ungültiger Tabellenkopf")
    for row in reader:
        require(
            len(row) == len(header)
            and all(
                (v == v.strip() or name == "Varianten")
                and "\n" not in v
                and "\r" not in v
                for name, v in zip(header, row, strict=True)
            ),
            f"{source}:{reader.line_num}: ungültige Spalten",
        )
        yield row


def rows(file: str, header: tuple):
    return parse((REGISTER / file).read_text(encoding="utf-8"), header, file)


def tsv(header, entries):
    out = io.StringIO()
    writer = csv.writer(out, delimiter="\t", lineterminator="\n")
    writer.writerow(header)
    writer.writerows(entries)
    return out.getvalue()


def unique(entries, label):
    mapping = {}
    for key, *values in entries:
        require(key and key not in mapping, f"{label}: doppelte oder leere ID {key}")
        mapping[key] = tuple(values)
    return mapping


def validate_history(records: dict, active: set[str], previous: dict):
    """Retirement cannot be reversed. Missing numbers also stay reserved."""
    maximum = defaultdict(int)
    for code, (state, *_) in previous.items():
        require(code in records, f"{code}: ID gelöscht")
        if state != "aktiv":
            require(
                records[code] == previous[code],
                f"{code}: stillgelegte ID wiederverwendet oder verändert",
            )
        prefix, num = re.fullmatch(r"(.+?)(\d+)", code).groups()
        maximum[prefix] = max(maximum[prefix], int(num))
    for code, (state, successors, reason) in records.items():
        require(
            ID.fullmatch(code) and int(re.search(r"\d+$", code)[0]) > 0,
            f"Ungültige ID {code}",
        )
        prefix, num = re.fullmatch(r"(.+?)(\d+)", code).groups()
        require(
            code in previous or int(num) > maximum[prefix],
            f"{code}: reservierter Nummernbereich",
        )
        if state == "aktiv":
            require(
                code in active and not successors and not reason,
                f"{code}: aktive ID ohne Quelle oder mit Ablösung",
            )
            continue
        targets = successors.split()
        require(
            code not in active
            and reason
            and state in {"zurückgezogen", "ersetzt", "aufgeteilt"},
            f"{code}: ungültige Stilllegung",
        )
        require(
            {
                "zurückgezogen": not targets,
                "ersetzt": len(targets) == 1,
                "aufgeteilt": len(targets) >= 2,
            }[state],
            f"{code}: unpassende Anzahl Nachfolger",
        )
        require(
            len(set(targets)) == len(targets)
            and all(
                t in records
                and t.partition("-")[0] == code.partition("-")[0]
                and (".E" in t) == (".E" in code)
                for t in targets
            ),
            f"{code}: ungültiger Nachfolger",
        )
    require(
        active <= records.keys(),
        f"IDs nicht registriert: {sorted(active - records.keys())[:5]}",
    )

    def visit(code, trail):
        require(code not in trail, f"{code}: zyklische Nachfolge")
        for child in records[code][1].split():
            visit(child, trail | {code})

    for code in records:
        visit(code, set())


def prior(ref, file):
    """Read an immutable revision. Only a genuine first migration may lack a registry."""
    if not (ROOT / ".git").exists() and ref == "HEAD":
        return None
    commit = subprocess.run(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    rel = (REGISTER / file).relative_to(ROOT).as_posix()
    name = subprocess.run(
        ["git", "ls-tree", "--name-only", commit, "--", rel],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    if not name:
        return None
    return subprocess.run(
        ["git", "show", f"{commit}:{rel}"],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout


def test_identities(actual: dict, records: dict, old: dict | None = None):
    seen = {}
    for code, key in records.items():
        require(
            re.fullmatch(r"TEST-\d{5}", code) and key in actual and key not in seen,
            f"{code}: fehlende oder doppelte Definition {key}",
        )
        seen[key] = code
    require(
        actual.keys() == seen.keys(),
        f"Tests ohne ID: {sorted(actual.keys() - seen.keys())[:4]}",
    )
    for code, key in (old or {}).items():
        require(
            key not in seen or seen[key] == code,
            f"{code}: bestehende Definition neu nummeriert",
        )
    return seen


def assign(tests: dict, existing: dict, reserved=()):
    """Never infer a rename from similarity or silently recycle a removed key."""
    missing = set(existing.values()) - tests.keys()
    require(
        not missing,
        f"Umbenennung oder Entfall ausdrücklich pflegen: {sorted(missing)[:3]}",
    )
    next_id = (
        max(
            (
                int(key[5:])
                for key in set(existing) | set(reserved)
                if re.fullmatch(r"TEST-\d{5}", key)
            ),
            default=0,
        )
        + 1
    )
    result = dict(existing)
    for i, test in enumerate(sorted(tests.keys() - set(existing.values())), next_id):
        result[f"TEST-{i:05}"] = test
    test_identities(tests, result)
    return tsv(TEST_HEADER, ((key, *vals) for key, vals in sorted(result.items())))


def historical_inputs(text: str):
    """Retain the three release sections and their original assessments exactly."""
    lines = []
    meta = []
    section = 0
    in_table = False
    for line in text.splitlines():
        if line.startswith("| [BM-"):
            if not in_table:
                section += 1
                lines.append(f"<!-- Regeln {section} -->")
            in_table = True
            parts = line[2:-2].split(" | ")
            require(len(parts) in (3, 6), f"Unbekanntes Registerformat: {line[:55]}")
            key = parts[0].split(" · ")[0][1:]
            a, b, note = (
                (parts[1], parts[2], parts[5].strip())
                if len(parts) == 6
                else ("", "", "")
            )
            meta.append((section, key, a, b, note))
        else:
            lines.append(line)
            in_table = False
    require(meta and section == 3, "Historische Registerabschnitte fehlen")
    return "\n".join(lines) + "\n", tsv(HISTORY, meta)


def render_register(template: str, metadata, retired=None) -> str:
    retired = retired or {}
    tests = {"core": "Kern", "ha": "HA", "browser": "Browser", "frontend": "Node"}
    by_section = defaultdict(list)
    refs = {}
    for doc, _, row in chapters():
        label = row.split("</a>", 1)[1].split(" | ", 1)[0]
        code = label.split(" · ", 1)[0]
        links = LINK.findall(row)
        names = [
            suite
            for folder, suite in tests.items()
            if any(Path(p).parent.name == folder for _, p, _ in links)
        ]
        require(
            code not in refs and names and len(set(links)) == len(links),
            f"Prüfregister: ungültige Bezüge {code}",
        )
        refs[code] = (f"[{label}]({doc.name}#{code.lower()})", names, len(links))
    seen = set()
    for section, key, old, fu, note in metadata:
        require(
            section in {"1", "2", "3"}
            and key not in seen
            and (key in refs or key in retired),
            f"Falscher Registereintrag {key}",
        )
        seen.add(key)
        if key in retired:
            title = f"[Archiv · {key}](gesamt.md#{key.lower()})"
            suites, n = [retired[key][0]], 0
        else:
            title, suites, n = refs.pop(key)
        if section == "3":
            cells = [title, old, fu, " + ".join(suites), str(n), note]
        else:
            cells = [title, " und ".join(suites), str(n)]
        by_section[section].append("| " + " | ".join(cells) + " |")
    for number, items in by_section.items():
        mark = f"<!-- Regeln {number} -->"
        require(template.count(mark) == 1, f"Fehlender Registerabschnitt {number}")
        template = template.replace(mark, "\n".join(items))
    if refs:
        template += "\n## Weitere Nachweise\n\n| Regel | Prüfsuite | Testdefinitionen |\n|---|---|---:|\n"
        for _key, (title, names, n) in sorted(refs.items()):
            template += f"| {title} | {' und '.join(names)} | {n} |\n"
    return template
