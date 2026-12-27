"""Lossless Markdown views and a portable, data-only local export."""

import json
import re
from pathlib import Path

from scripts.check_traceability import BASE, trace

from .catalog import Catalog
from .inventory import encode
from .privacy import public
from .register import EFFECTS, HISTORY, REGISTER, render_register, rows, tsv


def jump(code):
    return f"[{code}](#{code.lower()})"


def overview(graph: Catalog) -> str:
    out = [
        "# Battery Manager · Fachvertrag",
        "",
        "<!-- Erzeugt mit python -m scripts.requirements build. Änderungen gehören in die verlinkten Quellen. -->",
        "",
        "[Einstieg und Begriffe](README.md) · [Prüfregister](pruefregister.md) · [Pflege](pflege.md) · [Abnahme](abnahme.md)",
        "",
        "Der Fachstatus steht bei der einzelnen Regel. B bezeichnet einen belegten Vertrag, I eine Rekonstruktion und E einen Vorschlag. Die zweite Angabe hält den historischen Umsetzungsstand fest. Ein Testverweis allein erteilt keine Freigabe.",
        "",
    ]
    sections = {
        "Anwendungsfall": "Anwendungsfälle",
        "Anforderung": "Fachanforderungen",
        "Entscheidung": "Architekturentscheidungen",
        "Prüfpunkt": "Offene Punkte und zusätzliche Prüfungen",
    }
    if graph.of("Stillgelegt"):
        sections["Stillgelegt"] = "Stillgelegte Kennungen"
        expectation_lines = {
            code: n for n, (code, *_) in enumerate(rows("erwartungen.tsv", EFFECTS), 2)
        }
    out += [
        f"- [{label}](#teil-{i}) · {len(graph.of(kind))}"
        for i, (kind, label) in enumerate(sections.items(), 1)
    ]
    for i, (kind, label) in enumerate(sections.items(), 1):
        out.extend(["", f'<a id="teil-{i}"></a>', f"## {label}"])
        last = None
        for key, item in graph.of(kind).items():
            file = item.source.split(":")[0].removeprefix("docs/anforderungen/")
            if kind == "Anforderung" and file != last:
                last = file
                out.extend(
                    [
                        "",
                        f"### {(BASE / file).read_text(encoding='utf-8').splitlines()[0][2:]}",
                    ]
                )
            mark = f"#{key.lower()}" if kind != "Entscheidung" else ""
            if kind == "Stillgelegt":
                mark = "#L" + item.source.rsplit(":", 1)[1]
            out.extend(
                [
                    "",
                    f'<a id="{key.lower()}"></a>',
                    f"#### {key} · {item.title}",
                    "",
                    f"[Quelle]({file}{mark})",
                ]
            )
            for name, value in item.details.items():
                if name == "Details":
                    value = f"[Entscheidungsgrundlage](adr-kontext.md#{key.lower()})"
                if file.startswith("anwendungsfaelle/"):
                    value = value.replace("](../", "](")
                out.extend(["", f"**{name}** {value}"])
            for relation, targets in item.links.items():
                links = []
                for target in sorted(targets):
                    entry = graph.entries[target]
                    if entry.kind in sections:
                        links.append(jump(target))
                    elif kind == "Stillgelegt" and relation == "Nachfolger":
                        # Only definitions have named inline test links. A
                        # statement points to the exact row of its register.
                        if entry.kind == "Test":
                            file, line = entry.source.rsplit(":", 1)
                            links.append(
                                f"{target} · [{entry.title}](../../{file}#L{line})"
                            )
                        else:
                            links.append(
                                f"[{target}](register/erwartungen.tsv#L{expectation_lines[target]})"
                            )
                if links:
                    out.extend(["", f"**{relation}** " + ", ".join(links)])
            if kind == "Prüfpunkt" and item.links.get("Prüffälle"):
                refs = []
                for test in sorted(item.links["Prüffälle"]):
                    record = graph.entries[test]
                    target, line = record.source.rsplit(":", 1)
                    refs.append(f"{test} · [{record.title}](../../{target}#L{line})")
                out.extend(["", "**Prüffälle** " + ", ".join(refs)])
            if kind == "Entscheidung":
                refs = []
                for name in sorted(item.links["Implementierung"]):
                    target, line = graph.entries[name].source.rsplit(":", 1)
                    refs.append(f"[`{name.split('#')[1]}`](../../{target}#L{line})")
                out.extend(["", "**Implementierung** " + ", ".join(refs)])
    return "\n".join(out) + "\n"


def generated(graph):
    template = (REGISTER / "pruefregister.vorlage").read_text(encoding="utf-8")
    return {
        BASE / "pruefregister.md": render_register(
            template,
            rows("historie.tsv", HISTORY),
            {k: (e.title,) for k, e in graph.of("Stillgelegt").items()},
        ),
        BASE / "gesamt.md": overview(graph),
    }


def plain(text):
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text).replace("`", "")


def export_data(graph: Catalog):
    # Explicit public fields only. Runtime observations and JUnit output stay local.
    items = {}
    flat = []
    for key, item in sorted(graph.entries.items()):
        title = (
            item.title
            if item.kind in {"Test", "Erwartung", "Code"}
            else plain(item.title)
        )
        details = {
            n: (v if item.kind == "Erwartung" else plain(v))
            for n, v in item.details.items()
        }
        links = {name: sorted(ids) for name, ids in sorted(item.links.items())}
        items[key] = {
            "typ": item.kind,
            "titel": title,
            "ort": item.source,
            "felder": details,
            "bezüge": links,
        }
        flat.append(
            (
                key,
                item.kind,
                title,
                item.source,
                details.get("Art", ""),
                details.get("Varianten", ""),
            )
        )
    payload = {
        "schema": 1,
        "inventar": graph.totals(),
        "nachweise": graph.evidence(),
        "einträge": items,
    }
    content = encode(payload)
    public(content)
    html = Path(__file__).with_name("suche.html").read_text(encoding="utf-8")
    # JSON is a text node. No input can close the element or become markup.
    inline = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    files = {
        "index.html": html.replace("<!--DATEN-->", inline),
        "katalog.json": content,
        "katalog.tsv": tsv(("ID", "Typ", "Titel", "Fundort", "Art", "Varianten"), flat),
        "beziehungen.tsv": tsv(("Von", "Beziehung", "Nach"), sorted(graph.edges)),
    }
    return files


def export(graph: Catalog, directory: Path):
    files = export_data(graph)
    directory.mkdir(exist_ok=True, parents=True)
    for name, value in files.items():
        (directory / name).write_text(value, encoding="utf-8", newline="\n")
    trace(directory)
