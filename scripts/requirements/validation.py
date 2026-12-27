"""Integrity checks shared by the read-only CLI and the build."""

import re
from urllib.parse import unquote, urlsplit

from scripts.check_traceability import BASE, check_anchors
from scripts.update_test_references import ROOT, update

from .catalog import Catalog, add_retirements, check_javascript, load
from .register import (
    EFFECTS,
    LIFECYCLE,
    TEST_HEADER,
    parse,
    prior,
    require,
    rows,
    unique,
    validate_history,
)
from .render import export_data, generated, public
from .revision import RENAMES, review_test_sources, validate_renames


def migration_limits(graph: Catalog):
    """List individual legacy exceptions. Building never approves a new gap."""
    weak = set()
    for key, entry in graph.of("Anforderung").items():
        if not entry.links.get("Erwartungen · direkt"):
            weak.add(key)
    return weak


def past(file, header, ref):
    text = prior(ref, file)
    return unique(parse(text, header, file), file) if text is not None else {}


def baseline_check(graph, ref):
    header = ("ID", "Einordnung")
    exceptions = unique(rows("teilbelege.tsv", header), "Teilbelege")
    old = past("teilbelege.tsv", header, ref)
    require(
        all(v == ("Teilbeleg",) for v in exceptions.values()), "Unbekannte Ausnahme"
    )
    require(exceptions.keys() <= graph.of("Anforderung").keys(), "Verwaister Teilbeleg")
    require(not old or exceptions.keys() <= old.keys(), "Neue ungeklärte Nachweislücke")
    missing = migration_limits(graph) - exceptions.keys()
    require(not missing, f"Kein direkter Nachweis: {sorted(missing)}")
    require(
        not (exceptions.keys() - migration_limits(graph)),
        "Überholte Teilbelege im Register",
    )
    previous = past("erwartungen.tsv", EFFECTS, ref)
    for k, (targets, kind, *_) in previous.items():
        if kind == "direkt":
            for code in targets.split():
                if code in graph.entries:
                    require(
                        graph.entries[code].links.get("Erwartungen · direkt"),
                        f"{code}: Verlust des direkten Nachweises {k}",
                    )


def incoming():
    # Keep historical sources outside the requirements directory readable too.
    for path in [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md")]:
        if BASE in path.parents:
            continue
        links = []
        for link in re.findall(r"\]\(([^)\n]+)\)", path.read_text(encoding="utf-8")):
            target = urlsplit(link)
            if (
                not target.scheme
                and not target.netloc
                and (path.parent / unquote(target.path)).resolve().is_relative_to(BASE)
            ):
                links.append(f"[Ziel]({link})")
        if links:
            check_anchors(path, "\n".join(links))


def check_documents():
    for path in sorted(BASE.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        if path.parent == BASE and path.name not in {"gesamt.md", "pruefregister.md"}:
            require(text == update(path), f"{path.name}: Testzeilen aktualisieren")
        check_anchors(path, text)
    incoming()
    source_map = (BASE / "zuordnung.md").read_text(encoding="utf-8")
    for path in sorted((ROOT / "docs").glob("F-*.md")):
        require(path.name in source_map, f"{path.name}: Fachquelle nicht zugeordnet")


def checked(ref="HEAD", *, record=()):
    records = unique(rows("ids.tsv", LIFECYCLE), "Lebenszyklus")
    previous = past("ids.tsv", LIFECYCLE, ref)
    old_tests = past("tests.tsv", TEST_HEADER, ref)
    retired = {key for key, v in records.items() if v[0] != "aktiv"}
    graph = load(old_tests, retired)
    validate_history(records, graph.active(), previous)
    baseline_check(graph, ref)
    changes = "umbenennungen.tsv"
    history = prior(ref, changes)
    validate_renames(
        old_tests,
        unique(rows("tests.tsv", TEST_HEADER), "Tests"),
        list(rows(changes, RENAMES)),
        list(parse(history, RENAMES, changes)) if history is not None else [],
    )
    add_retirements(graph, records)
    export_data(graph)
    review_test_sources(graph, check_javascript(graph), record)
    return graph


def verify_files(files):
    for path, text in files.items():
        public(text)
        require(
            path.is_file() and path.read_bytes() == text.encode("utf-8"),
            f"{path.name}: veraltet oder fehlt. Mit build neu erzeugen.",
        )


def check(ref="HEAD"):
    graph = checked(ref)
    verify_files(generated(graph))
    check_documents()
    return graph
