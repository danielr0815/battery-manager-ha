"""One checked, bidirectional graph. A link never implies a passing assertion."""

import json
import re
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit

from scripts.check_traceability import BASE, collect
from scripts.update_test_references import LINK, ROOT

from .register import EFFECTS, ID, TEST_HEADER, require, rows, test_identities, unique


@dataclass
class Entry:
    kind: str
    title: str
    source: str
    details: dict[str, str] = field(default_factory=dict)
    links: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))


@dataclass
class Catalog:
    entries: dict[str, Entry] = field(default_factory=dict)
    edges: set[tuple[str, str, str]] = field(default_factory=set)

    def add(self, key: str, kind: str, title: str, source: str, **details):
        require(key not in self.entries, f"{source}: doppelte ID {key}")
        require(kind == "Code" or ID.fullmatch(key), f"{source}: ungültige ID {key}")
        require(
            title and all(details.values()), f"{source}: Pflichtfeld fehlt bei {key}"
        )
        self.entries[key] = Entry(kind, title, source, details)

    def link(self, a, label, b, reverse):
        require(
            a in self.entries and b in self.entries and a != b,
            f"{a} → {b}: unbekanntes oder identisches Ziel",
        )
        require((a, label, b) not in self.edges, f"{a} → {b}: doppelter Bezug")
        self.entries[a].links[label].add(b)
        self.entries[b].links[reverse].add(a)
        self.edges.add((a, label, b))

    def of(self, kind):
        return {k: e for k, e in self.entries.items() if e.kind == kind}

    def active(self):
        return {
            k for k, e in self.entries.items() if e.kind not in {"Code", "Stillgelegt"}
        }

    def totals(self):
        return dict(sorted(Counter(e.kind for e in self.entries.values()).items()))

    def evidence(self):
        return dict(
            sorted(
                Counter(
                    e.details["Art"]
                    for e in self.entries.values()
                    if e.kind in ("Erwartung", "Prüfpunkt")
                ).items()
            )
        )


def markdown_cells(row: str) -> list[str]:
    contents = row.strip().removeprefix("|").removesuffix("|")
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", contents)]


def check_adr_tables(
    lines: list[str], *, columns: int, heading: str, row_prefix: str, table: str
) -> None:
    """Require a GFM table header and an unbroken block for each ADR row."""
    delimiter = re.compile(r":?-{3,}:?")
    header_prefix = f"| {heading} |"
    in_table = False
    for number, line in enumerate(lines, 1):
        if line.startswith(row_prefix):
            require(in_table, f"Zeile {number}: außerhalb der {table}")
            continue
        in_table = False
        if line.startswith(header_prefix):
            separator = markdown_cells(lines[number]) if number < len(lines) else []
            require(
                len(markdown_cells(line)) == columns
                and len(separator) == columns
                and all(delimiter.fullmatch(cell) for cell in separator),
                f"{table}, Zeile {number}: Kopf und Trenner brauchen {columns} Spalten",
            )
        elif number > 1 and lines[number - 2].startswith(header_prefix):
            in_table = True


def anchored(path: Path, columns: int, prefix: str):
    lines = path.read_text(encoding="utf-8").splitlines()
    if prefix == "ADR":
        check_adr_tables(
            lines,
            columns=columns,
            heading="Entscheidung",
            row_prefix="| <a id=",
            table="Kontexttabelle",
        )
    for line, row in enumerate(lines, 1):
        if not row.startswith("| <a id="):
            continue
        location = f"{path.relative_to(ROOT)}:{line}"
        parts = markdown_cells(row)
        require(
            len(parts) == columns and all(parts),
            f"{location}: {columns} gefüllte Spalten erwartet",
        )
        match = re.fullmatch(
            r'<a id="([a-z0-9-]+)"></a>([A-Z0-9-]+)(?: · (.+))?', parts[0]
        )
        require(
            match
            and match[1] == match[2].lower()
            and match[2].startswith(prefix + "-"),
            f"{location}: falsche ID oder Sprungmarke",
        )
        yield match[2], match[3], location, parts[1:]


def business(graph):
    for path in sorted(BASE.glob("0[1-6]-*.md")):
        for code, title, location, (rule, criterion, origin, flags, proof) in anchored(
            path, 6, "BM"
        ):
            require(
                re.fullmatch(r"[BIE]/(?:R|L|T|\?|79|80)", flags),
                f"{code}: ungültige Einstufung {flags}",
            )
            require(LINK.search(proof), f"{code}: fehlender Softwarebezug")
            graph.add(
                code,
                "Anforderung",
                title,
                location,
                Vertrag=rule,
                Abnahmekriterium=criterion,
                Quelle=origin,
                Stand=flags,
                Prüfhinweis=proof,
            )
    for path in sorted((BASE / "anwendungsfaelle").glob("*.md")):
        for code, title, location, (
            actor,
            goal,
            pre,
            trigger,
            normal,
            error,
            result,
            targets,
        ) in anchored(path, 9, "UC"):
            graph.add(
                code,
                "Anwendungsfall",
                title,
                location,
                Akteur=actor,
                Ziel=goal,
                Voraussetzungen=pre,
                Auslöser=trigger,
                Normalablauf=normal,
                Fehlerpfade=error,
                Ergebnis=result,
            )
            for target in targets.split():
                require(
                    target.startswith("BM-"), f"{code}: ungültiges Regelziel {target}"
                )
                graph.link(code, "Anforderungen", target, "Anwendungsfälle")
    for code, entry in graph.of("Anforderung").items():
        require(entry.links.get("Anwendungsfälle"), f"{code}: kein Anwendungsfall")
    for code, title, location, (
        severity,
        refs,
        source,
        impact,
        method,
        expected,
    ) in anchored(BASE / "offene-punkte.md", 7, "GAP"):
        kind = method.split(" · ", 1)[0].lower()
        require(
            kind in {"manuell", "extern", "offen", "belegt"}
            and severity in {"P1", "P2", "P3"},
            f"{code}: Prüfart oder Priorität fehlt",
        )
        graph.add(
            code,
            "Prüfpunkt",
            title,
            location,
            Priorität=severity,
            Art=kind,
            Bezug=refs,
            Quelle=source,
            Auswirkung=impact,
            Verfahren=method,
            Erwartung=expected,
        )
        targets = set(re.findall(r"\bBM-[A-Z]+-\d+\b", refs))
        require(targets, f"{code}: kein Regelbezug")
        for target in sorted(targets):
            graph.link(code, "Betroffene Regeln", target, "Weitere Prüfungen")


def decision_sections(lines: list[str]) -> dict[str, bool]:
    """Keep a syntactically valid decision row from disappearing in Markdown."""
    check_adr_tables(
        lines, columns=6, heading="ADR", row_prefix="| ADR-", table="Beschlusstabelle"
    )
    quality = False
    sections = {}
    for line in lines:
        if line.startswith("## "):
            quality = line == "## Ergänzende Entscheidungen zur Qualitätssicherung"
        if line.startswith("| ADR-"):
            key = line.split("|")[1].strip()
            sections[key] = quality
    return sections


def check_decision_context(
    key: str,
    title: str,
    context: str,
    source: str,
    state: str,
    rules: dict[str, Entry],
    *,
    quality: bool,
) -> None:
    """A rule citation or a mixed status must not silently change the decision."""
    require(context.startswith(f"**{title}.** "), f"{key}: abweichender Kontexttitel")
    cited = set(re.findall(r"\bBM-[A-Z]+-\d+\b", source))
    unrelated = cited - rules.keys()
    require(not unrelated, f"{key}: fremde Regelbelege {sorted(unrelated)}")
    for code, link in re.findall(r"\[(BM-[A-Z]+-\d+)\]\(([^)\n]*)\)", source):
        target = urlsplit(link)
        chapter = Path(rules[code].source.rsplit(":", 1)[0]).name
        anchor = code.lower()
        require(
            not target.scheme
            and not target.netloc
            and Path(unquote(target.path)) == Path(chapter)
            and unquote(target.fragment) == anchor,
            f"{key}: Regellink {code} erwartet {chapter}#{anchor}, erhalten {link}",
        )
    levels = {rule.details["Stand"].split("/")[0] for rule in rules.values()}
    if quality:
        expected = "Aktiv · Qualitätssicherung"
    elif levels == {"B"}:
        expected = "Aktiv · belegter Fachvertrag"
    elif "B" in levels:
        expected = "Aktiv dokumentiert · Fachstatus je Regel"
    else:
        expected = "Aktiv dokumentiert · fachliche Validierung offen"
    require(state == expected, f"{key}: Entscheidungsstatus erwartet {expected}")


def architecture(graph, entries, primary):
    more = unique(
        (
            (k, where, *data)
            for k, _, where, data in anchored(BASE / "adr-kontext.md", 5, "ADR")
        ),
        "ADR-Kontext",
    )
    require(
        more.keys() == entries.keys(),
        f"Abweichender ADR-Kontext: {sorted(more.keys() ^ entries.keys())}",
    )
    lines = (BASE / "entscheidungen.md").read_text(encoding="utf-8").splitlines()
    sections = decision_sections(lines)
    for key, (title, line, rules, symbols) in entries.items():
        where, state, context, alternatives, source = more[key]
        check_decision_context(
            key,
            title,
            context,
            source,
            state,
            {code: graph.entries[code] for code in rules.split()},
            quality=sections[key],
        )
        _, _, decision, consequence, _, _ = map(
            str.strip, lines[line - 1].strip("|").split("|")
        )
        graph.add(
            key,
            "Entscheidung",
            title,
            f"docs/anforderungen/entscheidungen.md:{line}",
            Status=state,
            Kontext=context,
            Alternativen=alternatives,
            Beschluss=decision,
            Folgen=consequence,
            Grundlage=source,
            Details=where,
        )
        for code in rules.split():
            role = "Primäre ADR" if primary[code] == key else "Ergänzende ADR"
            graph.link(key, "Betroffene Regeln", code, role)
        for ref in symbols.split():
            file, number, name = re.fullmatch(r"(.+):(\d+)#(.+)", ref).groups()
            require(
                file.split("/")[0]
                in {"scripts", "custom_components", "frontend", "blueprints"}
                and (ROOT / file).resolve().is_relative_to(ROOT)
                and ".." not in Path(file).parts,
                f"{key}: unzulässiger Pfad {file}",
            )
            stable = f"{file}#{name}"
            if stable not in graph.entries:
                graph.add(stable, "Code", name, f"{file}:{number}")
            graph.link(key, "Implementierung", stable, "Entscheidungen")
            for code in rules.split():
                if stable not in graph.entries[code].links["Code im ADR-Kontext"]:
                    graph.link(
                        code, "Code im ADR-Kontext", stable, "Regeln im ADR-Kontext"
                    )


def add_tests(graph, tests, direct, primary, related, previous):
    registry = unique(rows("tests.tsv", TEST_HEADER), "Tests")
    id_for = test_identities(tests, registry, previous)
    expected = defaultdict(set)
    for key, ident in sorted(registry.items()):
        file, name = ident
        graph.add(key, "Test", name, f"{file}:{tests[ident]}")
        targets = direct.get(ident) or [related[ident]]
        decisions = {primary[code] for code in direct.get(ident, ())} or {
            related.get(ident)
        }
        for adr in sorted(decisions):
            graph.link(key, "Entwurfsbezug", adr, "Zugeordnete Tests")
        expected[key].update(targets)
    for test, adr, reason in rows("zusatzbezug.tsv", ("Test", "ADR", "Begründung")):
        require(
            test in expected and adr in graph.of("Entscheidung") and reason,
            f"{test}: ungültiger Zusatzbezug {adr}",
        )
        graph.link(test, "Entwurfsbezug", adr, "Zugeordnete Tests")
        graph.entries[test].details[f"Bezug zu {adr}"] = reason
        expected[test].add(adr)
    for file in ("befunde-079.md",):
        for row in (BASE / file).read_text(encoding="utf-8").splitlines():
            if row.startswith("| ") and LINK.search(row):
                for name, ref, _ in LINK.findall(row):
                    entry = graph.entries[id_for[ref[6:], name]]
                    entry.details["Historischer Befund"] = (
                        entry.details.get("Historischer Befund", "")
                        + " "
                        + row.split("|")[1].strip()
                    ).strip()
    check_effects(graph, expected, rows("erwartungen.tsv", EFFECTS))


def check_effects(graph, expected, records):
    seen = defaultdict(set)
    for key, targets, kind, variant, effect, related in records:
        test = key.partition(".E")[0]
        require(
            ".E" in key
            and test in expected
            and kind in {"direkt", "teilweise", "thematisch"},
            f"{key}: ungültiger Test- oder Nachweistyp",
        )
        require(
            targets and variant and effect and all(variant.split(" | ")),
            f"{key}: unvollständiger Nachweis",
        )
        graph.add(
            key,
            "Erwartung",
            effect,
            graph.entries[test].source,
            Art=kind,
            Varianten=variant,
        )
        graph.link(test, "Erwartungen", key, "Testdefinition")
        for target in targets.split():
            require(
                target in expected[test]
                or target in graph.entries[test].links.get("Entwurfsbezug", ()),
                f"{key}: kein Kapitel- oder Entwurfsbezug zu {target}",
            )
            require(
                (kind == "thematisch") == target.startswith("ADR-"),
                f"{key}: falsche Belegart für {target}",
            )
            seen[test].add(target)
            graph.link(key, "Zuordnung", target, "Erwartungen · " + kind)
        for other in related.split():
            require(
                other.startswith("TEST-") and ".E" not in other and other != test,
                f"{key}: ungültiger verwandter Test",
            )
            graph.link(key, "Verwandte Tests", other, "Verwandte Erwartungen")
    missing = {
        t: sorted(targets - seen[t])
        for t, targets in expected.items()
        if targets - seen[t]
    }
    require(not missing, f"Unbegründete Testbezüge: {list(missing.items())[:5]}")
    for code, entry in graph.of("Anforderung").items():
        require(
            entry.links.get("Erwartungen · direkt")
            or entry.links.get("Erwartungen · teilweise"),
            f"{code}: keine konkret zugeordnete Erwartung",
        )


def check_javascript(graph):
    paths = {
        e.source.rsplit(":", 1)[0]
        for e in graph.entries.values()
        if e.kind in {"Test", "Code"}
        and e.source.rpartition(":")[0].endswith((".js", ".mjs"))
    }
    parsed = json.loads(
        subprocess.run(
            ["node", "scripts/check_javascript.mjs"],
            input=json.dumps(sorted(paths)),
            text=True,
            check=True,
            capture_output=True,
            cwd=ROOT,
        ).stdout
    )
    actual = Counter(
        (path, name, line)
        for path, obj in parsed.items()
        for name, line in obj["tests"]
    )
    expected = Counter(
        (p, e.title, int(n))
        for e in graph.of("Test").values()
        for p, n in [e.source.rsplit(":", 1)]
        if p.endswith(".mjs")
    )
    require(
        actual == expected,
        f"Acorn und Testinventar weichen ab: {list((actual - expected) or (expected - actual))[:3]}",
    )
    for key, e in graph.of("Code").items():
        file, line = e.source.rsplit(":", 1)
        if file.endswith(".js"):
            require(
                [e.title, int(line)] in parsed[file]["symbols"],
                f"{key}: kein passendes JavaScript-Symbol",
            )

    return parsed


def load(previous_tests=None, retired=frozenset()):
    tests, rules, direct, primary, entries, related = collect(
        validate_docs=False, retired=retired
    )
    graph = Catalog()
    business(graph)
    require(
        graph.of("Anforderung").keys() == rules.keys(), "Abweichender Kapitelbestand"
    )
    architecture(graph, entries, primary)
    add_tests(graph, tests, direct, primary, related, previous_tests)
    for code, entry in graph.of("Prüfpunkt").items():
        text = " ".join(entry.details.values())
        for ref in sorted(set(re.findall(r"\b(?:ADR|TEST)-[\w.-]*\w\b", text))):
            label = "Prüffälle" if ref.startswith("TEST-") else "Entscheidungen"
            graph.link(code, label, ref, "Weitere Prüfungen")
    for code, entry in graph.of("Entscheidung").items():
        require(entry.links.get("Zugeordnete Tests"), f"{code}: kein zugeordneter Test")
    return graph


def add_retirements(graph, records):
    """Expose durable redirects after checking that no retired key is active."""
    for line, (code, (state, _, reason)) in enumerate(records.items(), 2):
        if state != "aktiv":
            graph.add(
                code,
                "Stillgelegt",
                state,
                f"docs/anforderungen/register/ids.tsv:{line}",
                Grund=reason,
            )
    for code in graph.of("Stillgelegt"):
        for target in records[code][1].split():
            graph.link(code, "Nachfolger", target, "Vorgänger")
