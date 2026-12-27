"""Contract checks for the requirements catalog on independent fixture data."""

import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import update_test_references
from scripts.requirements import __main__ as cli
from scripts.requirements import inventory, register, render, revision, validation
from scripts.requirements.catalog import Catalog, check_effects

RULE = "BM-ANL-001"
OTHER_RULE = "BM-ANL-002"
DECISION = "ADR-001"
OTHER_DECISION = "ADR-002"
TEST_ID = "TEST-00001"
OTHER_TEST = "TEST-00002"
EXPECTATION = f"{TEST_ID}.E01"
SOURCE = "tests/core/test_example.py"
ACTIVE = ("aktiv", "", "")


@pytest.fixture
def graph():
    catalog = Catalog()
    catalog.add(
        RULE, "Anforderung", "Anlage anlegen", "docs/anforderungen/01-anlage.md:2"
    )
    catalog.add(
        OTHER_RULE, "Anforderung", "Anlage öffnen", "docs/anforderungen/01-anlage.md:3"
    )
    catalog.add(DECISION, "Entscheidung", "Ein Haupteintrag", "entscheidungen.md:2")
    catalog.add(
        OTHER_DECISION, "Entscheidung", "Unabhängige ADR", "entscheidungen.md:3"
    )
    catalog.add(TEST_ID, "Test", "test_anlage", f"{SOURCE}:2")
    catalog.add(OTHER_TEST, "Test", "test_oeffnen", f"{SOURCE}:5")
    catalog.link(TEST_ID, "Entwurfsbezug", DECISION, "Zugeordnete Tests")
    return catalog


def proof(key=EXPECTATION, goal=RULE, kind="direkt", related=""):
    return key, goal, kind, "*", "Der Dialog erzeugt einen Eintrag.", related


def test_catalog_records_proof_targets_and_reverse_links(graph):
    check_effects(
        graph,
        {TEST_ID: {RULE}, OTHER_TEST: {OTHER_RULE}},
        [
            proof(related=OTHER_TEST),
            proof(f"{OTHER_TEST}.E01", OTHER_RULE, "teilweise"),
        ],
    )

    assert graph.entries[RULE].links["Erwartungen · direkt"] == {EXPECTATION}
    assert graph.entries[EXPECTATION].links["Testdefinition"] == {TEST_ID}
    assert graph.entries[EXPECTATION].links["Zuordnung"] == {RULE}
    assert graph.entries[OTHER_TEST].links["Verwandte Erwartungen"] == {EXPECTATION}
    assert graph.evidence() == {"direkt": 1, "teilweise": 1}


@pytest.mark.parametrize(
    ("arguments", "reason"),
    [
        ({"key": "TEST-99999.E01"}, "Test- oder Nachweistyp"),
        ({"key": "TEST-00001.E1"}, "ungültige ID"),
        ({"goal": ""}, "unvollständiger Nachweis"),
        ({"goal": OTHER_RULE}, "Kapitel- oder Entwurfsbezug"),
        ({"kind": "thematisch"}, "Belegart"),
        ({"goal": DECISION, "kind": "direkt"}, "Belegart"),
        ({"related": TEST_ID}, "verwandter Test"),
        ({"related": EXPECTATION}, "verwandter Test"),
        ({"related": "TEST-99999"}, "unbekanntes oder identisches Ziel"),
    ],
    ids=[
        "orphan-test",
        "invalid-expectation-id",
        "no-goal",
        "wrong-rule",
        "thematic-rule",
        "direct-decision",
        "related-self",
        "related-expectation",
        "unknown-related-test",
    ],
)
def test_catalog_rejects_invalid_expectation(graph, arguments, reason):
    with pytest.raises(ValueError, match=reason):
        check_effects(graph, {TEST_ID: {RULE}}, [proof(**arguments)])


def test_catalog_rejects_unrelated_architecture_target(graph):
    # An expectation cannot create the architectural association that
    # qualifies that same expectation for an otherwise independent ADR.
    with pytest.raises(ValueError, match=OTHER_DECISION):
        check_effects(
            graph,
            {TEST_ID: {RULE}, OTHER_TEST: {OTHER_RULE}},
            [
                proof(),
                proof(f"{OTHER_TEST}.E01", OTHER_RULE),
                proof(f"{TEST_ID}.E02", OTHER_DECISION, "thematisch"),
            ],
        )


def test_catalog_rejects_undocumented_expected_goal(graph):
    with pytest.raises(ValueError, match="Unbegründete Testbezüge"):
        check_effects(graph, {TEST_ID: {RULE, OTHER_RULE}}, [proof()])


@pytest.mark.parametrize(
    ("records", "live", "previous", "reason"),
    [
        ({}, {RULE}, {}, "IDs nicht registriert"),
        ({RULE: ACTIVE}, set(), {}, "aktive ID ohne Quelle"),
        ({RULE[:-1]: ACTIVE}, {RULE[:-1]}, {}, "Ungültige ID"),
        ({}, set(), {RULE: ACTIVE}, "ID gelöscht"),
        (
            {RULE: ACTIVE},
            {RULE},
            {RULE: ("zurückgezogen", "", "Der Vertrag ist entfallen.")},
            "stillgelegte ID",
        ),
        (
            {RULE: ("ersetzt", OTHER_RULE, "Vertrag übertragen.")},
            set(),
            {},
            "ungültiger Nachfolger",
        ),
        (
            {
                RULE: ("ersetzt", DECISION, "Vertrag übertragen."),
                DECISION: ACTIVE,
            },
            {DECISION},
            {},
            "ungültiger Nachfolger",
        ),
        (
            {
                RULE: ("aufgeteilt", OTHER_RULE, "Vertrag aufgeteilt."),
                OTHER_RULE: ACTIVE,
            },
            {OTHER_RULE},
            {},
            "Anzahl Nachfolger",
        ),
        (
            {
                RULE: ("ersetzt", OTHER_RULE, "Vertrag übertragen."),
                OTHER_RULE: ("ersetzt", RULE, "Vertrag zurückübertragen."),
            },
            set(),
            {},
            "zyklische Nachfolge",
        ),
        (
            {RULE: ACTIVE, OTHER_RULE: ACTIVE},
            {RULE, OTHER_RULE},
            {OTHER_RULE: ACTIVE},
            "reservierter Nummernbereich",
        ),
    ],
    ids=[
        "missing",
        "orphan",
        "malformed",
        "deleted",
        "revived",
        "unknown-successor",
        "wrong-successor-kind",
        "missing-split-successor",
        "successor-cycle",
        "reserved-number",
    ],
)
def test_lifecycle_rejects_inconsistent_ids(records, live, previous, reason):
    with pytest.raises(ValueError, match=reason):
        register.validate_history(records, live, previous)


def test_lifecycle_keeps_retired_id_and_checks_successor():
    register.validate_history(
        {
            RULE: ("ersetzt", OTHER_RULE, "Vertrag auf Nachfolger übertragen."),
            OTHER_RULE: ACTIVE,
        },
        {OTHER_RULE},
        {RULE: ACTIVE},
    )


def test_id_registry_requires_explicit_rename_and_preserves_identity():
    original = (SOURCE, "test_original")
    renamed = (SOURCE, "test_renamed")
    previous = {TEST_ID: original}

    with pytest.raises(
        ValueError, match="Umbenennung oder Entfall ausdrücklich pflegen"
    ):
        register.assign({renamed: 11}, previous)
    assert register.test_identities({renamed: 11}, {TEST_ID: renamed}, previous) == {
        renamed: TEST_ID
    }
    with pytest.raises(ValueError, match="neu nummeriert"):
        register.test_identities({original: 11}, {OTHER_TEST: original}, previous)


def test_id_registry_keeps_previous_numbers_and_skips_reserved_range():
    original = (SOURCE, "test_original")
    fresh = (SOURCE, "test_added")
    text = register.assign({fresh: 5, original: 10}, {TEST_ID: original}, [OTHER_TEST])

    assert list(register.parse(text, register.TEST_HEADER, "Tests")) == [
        [TEST_ID, *original],
        ["TEST-00003", *fresh],
    ]


def _snapshot(links, files=None, *, schema=1):
    return {
        "schema": schema,
        "Bestand": {"Kapitelbezüge": links},
        "Produktschutz": files or {},
    }


def test_inventory_compares_relationships_with_equal_total_and_product_hashes():
    before = _snapshot(["kept", "before"], {"core.py": "previous", "removed.js": "old"})
    after = _snapshot(["kept", "after"], {"core.py": "changed", "added.js": "new"})

    assert inventory.difference(before, after) == {
        "Bestand": {
            "Kapitelbezüge": {
                "vorher": 2,
                "nachher": 2,
                "entfernt": ["before"],
                "ergänzt": ["after"],
            }
        },
        "Produktabweichungen": ["added.js", "core.py", "removed.js"],
    }


@pytest.mark.parametrize(("before_version", "after_version"), [(2, 1), (1, 2)])
def test_inventory_rejects_unsupported_snapshot_schema(before_version, after_version):
    with pytest.raises(ValueError, match="Unvereinbare Inventare"):
        inventory.difference(
            _snapshot([], schema=before_version), _snapshot([], schema=after_version)
        )


def test_compare_cli_records_product_changes_and_returns_failure(tmp_path, monkeypatch):
    baseline, report = tmp_path / "baseline.json", tmp_path / "report.json"
    baseline.write_text(inventory.encode(_snapshot(["before"], {"test.py": "old"})))
    monkeypatch.setattr(
        cli, "snapshot", lambda: _snapshot(["after"], {"test.py": "new"})
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "requirements",
            "compare",
            "--baseline",
            str(baseline),
            "--output",
            str(report),
        ],
    )

    with pytest.raises(ValueError, match="Dateien des Produkts"):
        cli.main()
    assert json.loads(report.read_text())["Produktabweichungen"] == ["test.py"]
    assert json.loads(baseline.read_text()) == _snapshot(["before"], {"test.py": "old"})


@pytest.mark.parametrize(
    ("previous", "exceptions", "reason"),
    [
        ({}, {DECISION: ("Teilbeleg",)}, "Verwaister Teilbeleg"),
        (
            {RULE: ("Teilbeleg",)},
            {RULE: ("Teilbeleg",), OTHER_RULE: ("Teilbeleg",)},
            "Neue ungeklärte",
        ),
        ({}, {}, "Kein direkter Nachweis"),
    ],
    ids=["orphan-exception", "new-exception", "missing-direct-evidence"],
)
def test_baseline_rejects_invalid_legacy_exceptions(
    graph, monkeypatch, previous, exceptions, reason
):
    monkeypatch.setattr(
        validation, "rows", lambda *_: [(k, *v) for k, v in exceptions.items()]
    )
    monkeypatch.setattr(validation, "past", lambda *_: previous)

    with pytest.raises(ValueError, match=reason):
        validation.baseline_check(graph, "fixture")


def test_baseline_protects_previous_direct_evidence(graph, monkeypatch):
    monkeypatch.setattr(
        validation,
        "rows",
        lambda *_: [(RULE, "Teilbeleg"), (OTHER_RULE, "Teilbeleg")],
    )

    def past(file, *_):
        if file == "erwartungen.tsv":
            return {EXPECTATION: proof()[1:]}
        return {RULE: ("Teilbeleg",), OTHER_RULE: ("Teilbeleg",)}

    monkeypatch.setattr(validation, "past", past)
    with pytest.raises(ValueError, match="Verlust des direkten Nachweises"):
        validation.baseline_check(graph, "fixture")


@pytest.mark.parametrize(
    "private",
    [
        ".codex-artifacts/session.json",
        ".playwright-mcp/page.yml",
        "/home/fixture/report.json",
        "/Users/fixture/report.json",
        r"C:\Users\fixture\report.json",
        "/tmp/session.json",
        "-----BEGIN TEST PRIVATE KEY-----",
        "Bearer demo_unusable_dummy",
        "https://guest:example@sample.invalid",
        "http://127.0.0.1:8123",
        "http://[::1]:8123",
        "https://172.16.0.1:8123",
        "https://169.254.0.1:8123",
        "https://sample.invalid/?access_token=example",
        "file:///var/lib/homeassistant/.storage/auth",
        "dev_secrets/fixture.json",
        "local_config/report.json",
        "/root/report.json",
        "http://homeassistant:8123/config",
        "http://homeassistant.home.arpa:8123",
    ],
    ids=[
        "private-artifact",
        "browser-artifact",
        "linux-home",
        "mac-home",
        "windows-home",
        "tmp",
        "fake-key",
        "fake-bearer",
        "url-credential",
        "loopback",
        "loopback-ipv6",
        "private-network",
        "link-local",
        "token-query",
        "local-file-url",
        "secrets-directory",
        "local-configuration",
        "root-home",
        "local-ha-host",
        "local-ha-zone",
    ],
)
def test_public_guard_rejects_private_artifacts_paths_and_credentials(private):
    with pytest.raises(ValueError, match="Privater Inhalt"):
        render.public(private)


def test_export_blocks_private_fields_before_writing(tmp_path, graph, monkeypatch):
    trace = Mock()
    monkeypatch.setattr(render, "trace", trace)
    graph.entries[RULE].details["Quelle"] = ".codex-artifacts/fixture.json"
    destination = tmp_path / "export"

    with pytest.raises(ValueError, match="Privater Inhalt"):
        render.export(graph, destination)
    assert not destination.exists()
    trace.assert_not_called()


def test_export_escapes_inline_script_boundaries(tmp_path, graph, monkeypatch):
    trace = Mock()
    monkeypatch.setattr(render, "trace", trace)
    text = "</script><b>Text aus der Anforderung</b>"
    graph.entries[RULE].details["Vertrag"] = text
    expectation = (
        "Der Link [actual title](../../tests/view.mjs#L3) und `code` bleiben erhalten."
    )
    graph.add(EXPECTATION, "Erwartung", expectation, f"{SOURCE}:2", Art="direkt")

    render.export(graph, tmp_path)

    payload = json.loads((tmp_path / "katalog.json").read_text())
    assert payload["einträge"][RULE]["felder"]["Vertrag"] == text
    assert payload["einträge"][EXPECTATION]["titel"] == expectation
    html = (tmp_path / "index.html").read_text()
    assert text not in html
    assert r"\u003c/script>\u003cb>Text aus der Anforderung\u003c/b>" in html
    trace.assert_called_once_with(tmp_path)


def test_generated_views_checked_read_only_and_reproducible(
    tmp_path, graph, monkeypatch
):
    base = tmp_path / "docs" / "anforderungen"
    registry = base / "register"
    registry.mkdir(parents=True)
    (base / "01-anlage.md").write_text("# Anlage\n", encoding="utf-8")
    (registry / "pruefregister.vorlage").write_text(
        "# Prüfregister\n", encoding="utf-8"
    )
    monkeypatch.setattr(render, "BASE", base)
    monkeypatch.setattr(render, "REGISTER", registry)
    monkeypatch.setattr(render, "rows", lambda *_: [])
    monkeypatch.setattr(register, "chapters", lambda: iter(()))
    (base / "gesamt.md").write_text("Veraltete Ausgabe\n", encoding="utf-8")

    first = render.generated(graph)
    assert set(first) == {base / "gesamt.md", base / "pruefregister.md"}
    assert "Anlage anlegen" in first[base / "gesamt.md"]
    with pytest.raises(ValueError, match="veraltet oder fehlt"):
        validation.verify_files(first)
    assert (base / "gesamt.md").read_text() == "Veraltete Ausgabe\n"
    assert not (base / "pruefregister.md").exists()
    assert set(cli.write(first, apply=False)) == {"gesamt.md", "pruefregister.md"}
    assert not (base / "pruefregister.md").exists()

    cli.write(first, apply=True)
    validation.verify_files(first)
    assert render.generated(graph) == first
    assert cli.write(render.generated(graph), apply=True) == []


def test_writer_leaves_unchanged_file_with_same_basename_untouched(
    tmp_path, monkeypatch
):
    unchanged = tmp_path / "original" / "catalog.tsv"
    changed = tmp_path / "updated" / "catalog.tsv"
    unchanged.parent.mkdir()
    unchanged.write_text("unverändert\n", encoding="utf-8")
    writes = []
    original_write = Path.write_text

    def track(path, *args, **kwargs):
        writes.append(path)
        return original_write(path, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", track)
    cli.write({unchanged: "unverändert\n", changed: "aktuell\n"}, apply=True)

    assert writes == [changed]


def test_catalog_accepts_thematic_expectation_for_explicit_adr(graph):
    graph.link(TEST_ID, "Entwurfsbezug", OTHER_DECISION, "Zugeordnete Tests")
    thematic = f"{TEST_ID}.E02"
    check_effects(
        graph,
        {TEST_ID: {RULE, OTHER_DECISION}, OTHER_TEST: {OTHER_RULE}},
        [
            proof(),
            proof(thematic, OTHER_DECISION, "thematisch"),
            proof(f"{OTHER_TEST}.E01", OTHER_RULE),
        ],
    )

    assert graph.entries[OTHER_DECISION].links["Erwartungen · thematisch"] == {thematic}
    assert graph.entries[OTHER_DECISION].links["Zugeordnete Tests"] == {TEST_ID}
    assert graph.entries[RULE].links["Erwartungen · direkt"] == {EXPECTATION}


def test_migration_dry_run_is_read_only_and_apply_idempotent(tmp_path, monkeypatch):
    base = tmp_path / "anforderungen"
    base.mkdir()
    registry = base / "register"
    (base / "entscheidungen.md").write_text(
        f"| {DECISION} | Ein Haupteintrag |\n", encoding="utf-8"
    )
    legacy = base / "pruefregister.md"
    legacy_text = "\n\n".join(
        f"| [{RULE[:-1]}{i} · Altregel](01-anlage.md#{RULE[:-1].lower()}{i}) | HA | 1 |"
        for i in range(1, 4)
    )
    legacy.write_text(legacy_text, encoding="utf-8")
    monkeypatch.setattr(cli, "BASE", base)
    monkeypatch.setattr(cli, "REGISTER", registry)
    monkeypatch.setattr(register, "REGISTER", registry)
    monkeypatch.setattr(cli, "inventory", lambda _: {(SOURCE, "test_original"): 8})
    monkeypatch.setattr(
        cli,
        "chapters",
        lambda: [(base / "01-anlage.md", 2, f'<a id="bm-anl-001"></a>{RULE} · Titel')],
    )
    monkeypatch.setattr(sys, "argv", ["requirements", "migrate", "--dry-run"])

    cli.main()
    assert not registry.exists()
    assert legacy.read_text() == legacy_text

    monkeypatch.setattr(sys, "argv", ["requirements", "migrate", "--apply"])
    cli.main()
    outputs = {path.name: path.read_bytes() for path in registry.iterdir()}
    assert set(outputs) == {
        "ids.tsv",
        "tests.tsv",
        "historie.tsv",
        "pruefregister.vorlage",
    }
    assert list(register.rows("tests.tsv", register.TEST_HEADER)) == [
        [TEST_ID, SOURCE, "test_original"]
    ]
    assert {row[0] for row in register.rows("ids.tsv", register.LIFECYCLE)} == {
        RULE,
        DECISION,
        TEST_ID,
    }
    assert cli.write(cli.migrate(), apply=False) == []
    cli.main()
    assert {path.name: path.read_bytes() for path in registry.iterdir()} == outputs
    assert legacy.read_text() == legacy_text


def test_registry_rejects_duplicate_rows_and_orphan_test_ids():
    with pytest.raises(ValueError, match="doppelte oder leere ID"):
        register.unique([(TEST_ID, SOURCE), (TEST_ID, SOURCE)], "Tests")

    fixture = (SOURCE, "test_existing")
    with pytest.raises(ValueError, match="Tests ohne ID"):
        register.test_identities({fixture: 2}, {})
    with pytest.raises(ValueError, match="fehlende oder doppelte Definition"):
        register.test_identities(
            {fixture: 2},
            {TEST_ID: fixture, OTHER_TEST: (SOURCE, "test_missing")},
        )


@pytest.mark.parametrize(
    ("before", "after"),
    [("assert value == 1", "assert value <= 1"), ('"value", [1]', '"value", [0]')],
    ids=["body-change", "decorator-change"],
)
def test_revision_rejects_test_source_change_at_same_id_and_line(
    tmp_path, monkeypatch, before, after
):
    graph = Catalog()
    graph.add(TEST_ID, "Test", "test_value", f"{SOURCE}:2")
    monkeypatch.setattr(revision, "ROOT", tmp_path)
    source = tmp_path / SOURCE
    source.parent.mkdir(parents=True)
    original = '@pytest.mark.parametrize("value", [1])\ndef test_value(value):\n    assert value == 1\n'
    source.write_text(original, encoding="utf-8")
    saved = revision.signatures(graph, {})
    revision.compare_signatures(saved, saved)

    source.write_text(original.replace(before, after), encoding="utf-8")
    current = revision.signatures(graph, {})
    assert set(current) == {TEST_ID}
    assert graph.entries[TEST_ID].source == f"{SOURCE}:2"
    assert current[TEST_ID] != saved[TEST_ID]
    with pytest.raises(ValueError, match=f"Teststand geändert.*{TEST_ID}"):
        revision.compare_signatures(current, saved)


def test_revision_ignores_test_line_shift_without_source_change(tmp_path, monkeypatch):
    graph = Catalog()
    graph.add(TEST_ID, "Test", "test_value", f"{SOURCE}:2")
    monkeypatch.setattr(revision, "ROOT", tmp_path)
    source = tmp_path / SOURCE
    source.parent.mkdir(parents=True)
    definition = '@pytest.mark.parametrize("value", [1])\ndef test_value(value):\n    assert value == 1\n'
    source.write_text(definition, encoding="utf-8")
    saved = revision.signatures(graph, {})

    source.write_text(
        f"# Kommentar vor der Definition.\n\n{definition}", encoding="utf-8"
    )
    graph.entries[TEST_ID].source = f"{SOURCE}:4"
    assert revision.signatures(graph, {}) == saved


def test_revision_requires_a_matching_reasoned_rename_before_reusing_id():
    previous = {TEST_ID: (SOURCE, "test_original")}
    current = {TEST_ID: ("tests/core/test_moved.py", "test_renamed")}
    exact = [TEST_ID, *previous[TEST_ID], *current[TEST_ID]]

    with pytest.raises(ValueError, match=f"Fehlende Umbenennungen.*{TEST_ID}"):
        revision.validate_renames(previous, current, [], [])
    with pytest.raises(ValueError, match="unbelegte Umbenennung"):
        revision.validate_renames(previous, current, [[*exact, ""]], [])
    incorrect = [*exact[:-1], "test_other", "Datei und Testname aktualisiert."]
    with pytest.raises(ValueError, match="unbelegte Umbenennung"):
        revision.validate_renames(previous, current, [incorrect], [])

    revision.validate_renames(
        previous, current, [[*exact, "Test in neue Datei verschoben."]], []
    )
    # A PR may contain separate commits for the move and the rename.
    middle = (current[TEST_ID][0], previous[TEST_ID][1])
    history = [
        [TEST_ID, *previous[TEST_ID], *middle, "Datei verschoben."],
        [TEST_ID, *middle, *current[TEST_ID], "Test umbenannt."],
    ]
    revision.validate_renames(previous, current, history, [])
    with pytest.raises(ValueError, match="unbelegte Umbenennung"):
        revision.validate_renames(previous, current, history[::-1], [])


def test_revision_rejects_rewriting_existing_rename_history():
    previous = {TEST_ID: (SOURCE, "test_current")}
    old_history = [
        [TEST_ID, SOURCE, "test_original", SOURCE, "test_current", "Name präzisiert."]
    ]
    edited_history = [[*old_history[0][:-1], "Historische Begründung überschrieben."]]

    revision.validate_renames(previous, previous, old_history, old_history)
    with pytest.raises(ValueError, match="Namenshistorie verändert"):
        revision.validate_renames(previous, previous, edited_history, old_history)


@pytest.mark.parametrize(
    "key",
    ["-".join(("BM", "PRESENCE", "011")), f"{TEST_ID}.E001"],
    ids=["padded-presence-number", "padded-expectation-number"],
)
def test_registry_rejects_noncanonical_relation_ids(key):
    with pytest.raises(ValueError, match="(?i)ungültige ID"):
        register.validate_history({key: ACTIVE}, {key}, {})


def test_historical_register_displays_retired_row_without_active_link(monkeypatch):
    active_chapter = Path("01-anlage.md")
    active = (
        f'| <a id="{OTHER_RULE.lower()}"></a>{OTHER_RULE} · Aktiv | '
        f"[test_original](../../{SOURCE}#L8) |"
    )
    monkeypatch.setattr(
        register, "chapters", lambda: iter([(active_chapter, 3, active)])
    )
    rows = [
        ("3", RULE, "Früherer Status", "F/U", "Alter Prüfhinweis"),
        ("3", OTHER_RULE, "Heutiger Status", "U", "Weitere Probe"),
    ]

    text = register.render_register(
        "# Prüfregister\n<!-- Regeln 3 -->\n",
        rows,
        retired={RULE: ("ersetzt", OTHER_RULE, "Regel ist abgelöst.")},
    )

    (retired,) = [
        line for line in text.splitlines() if f"gesamt.md#{RULE.lower()}" in line
    ]
    assert not retired.startswith("| [BM-")
    assert "| Früherer Status | F/U |" in retired
    assert "Alter Prüfhinweis" in retired
    assert f"| [{OTHER_RULE} · Aktiv](01-anlage.md#{OTHER_RULE.lower()}) |" in text
    assert "<!-- Regeln 3 -->" not in text

    from scripts.requirements.catalog import add_retirements

    graph = Catalog()
    graph.add(OTHER_TEST, "Test", "test_new", f"{SOURCE}:5")
    successor = f"{OTHER_TEST}.E01"
    graph.add(successor, "Erwartung", "Neuer Wert", f"{SOURCE}:5", Art="direkt")
    add_retirements(
        graph,
        {
            TEST_ID: ("ersetzt", OTHER_TEST, "Test aufgeteilt."),
            EXPECTATION: ("ersetzt", successor, "Testnachweis übertragen."),
        },
    )
    monkeypatch.setattr(render, "rows", lambda *_: [proof(successor)])
    view = render.overview(graph)
    assert f"{OTHER_TEST} · [test_new](../../{SOURCE}#L5)" in view
    assert f"[{successor}](register/erwartungen.tsv#L2)" in view


def test_reference_update_resolves_python_symbols_and_rejects_bad_names(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(update_test_references, "ROOT", tmp_path)
    code_file = "custom_components/battery_manager/sample.py"
    source = tmp_path / code_file
    source.parent.mkdir(parents=True)
    source.write_text(
        "# Sample declarations\n"
        "MAX_BYTES = 100\n"
        "\n"
        "class ClassName:\n"
        "    def method(self):\n"
        "        pass\n"
        "\n"
        "class SecondClass:\n"
        "    def method(self):\n"
        "        pass\n"
        "\n"
        "    def unique(self):\n"
        "        pass\n"
        "\n"
        "def outer():\n"
        "    def inner():\n"
        "        pass\n",
        encoding="utf-8",
    )
    doc = tmp_path / "docs" / "anforderungen" / "probe.md"
    doc.parent.mkdir(parents=True)

    def link(name, line=1):
        return f"[`{name}`](../../{code_file}#L{line})\n"

    symbols = {
        "ClassName.method": 5,
        "MAX_BYTES": 2,
        "outer.inner": 16,
        "unique": 12,
    }
    original = "".join(link(name) for name in symbols)
    doc.write_text(original, encoding="utf-8")

    assert update_test_references.update(doc) == "".join(
        link(name, line) for name, line in symbols.items()
    )
    assert doc.read_text(encoding="utf-8") == original

    doc.write_text(link("missing_symbol"), encoding="utf-8")
    with pytest.raises(ValueError, match="missing_symbol"):
        update_test_references.update(doc)

    doc.write_text(link("method"), encoding="utf-8")
    with pytest.raises(ValueError, match="method"):
        update_test_references.update(doc)


def test_decision_section_rejects_an_orphan_after_a_table_break():
    from scripts.requirements.catalog import decision_sections

    header = [
        "| ADR | Titel | Kontext | Folgen | BM | Code |",
        "|---|---|---|---|---|---|",
    ]
    first = f"| {DECISION} | Titel | Kontext | Folgen | {RULE} | symbol |"
    second = first.replace(DECISION, OTHER_DECISION)
    assert decision_sections([*header, first, second]) == {
        DECISION: False,
        OTHER_DECISION: False,
    }
    with pytest.raises(ValueError, match="außerhalb der Beschlusstabelle"):
        decision_sections([*header, first, "", second])
    with pytest.raises(ValueError, match="Beschlusstabelle.*6 Spalten"):
        decision_sections([header[0].removesuffix(" Code |"), header[1], first])
    section = "## Ergänzende Entscheidungen zur Qualitätssicherung"
    assert decision_sections([section, *header, second]) == {OTHER_DECISION: True}


def test_decision_context_checks_title_references_and_status(graph, monkeypatch):
    from scripts.requirements.catalog import BASE, anchored, check_decision_context

    header = "| Entscheidung | Status | Kontext | Alternativen | Beleg |"
    separator = "|---|---|---|---|---|"
    first = (
        f'| <a id="{DECISION.lower()}"></a>{DECISION} | Aktiv | Anlage | Alt | Beleg |'
    )
    second = first.replace("001", "002")
    lines = [header, separator, first, second]
    monkeypatch.setattr(Path, "read_text", lambda *args, **kwargs: "\n".join(lines))
    assert [row[0] for row in anchored(BASE / "adr-kontext.md", 5, "ADR")] == [
        DECISION,
        OTHER_DECISION,
    ]
    lines.insert(3, "")
    with pytest.raises(ValueError, match="außerhalb der Kontexttabelle"):
        list(anchored(BASE / "adr-kontext.md", 5, "ADR"))
    lines.pop(3)
    lines[0] = header.removesuffix(" Beleg |")
    with pytest.raises(ValueError, match="Kontexttabelle.*5 Spalten"):
        list(anchored(BASE / "adr-kontext.md", 5, "ADR"))

    def validate(statuses, state, title="Anlage", source=RULE, *, quality=False):
        for code, status in statuses.items():
            graph.entries[code].details["Stand"] = status
        check_decision_context(
            DECISION,
            "Anlage",
            f"**{title}.** Eindeutige Zuordnung.",
            source,
            state,
            {code: graph.entries[code] for code in statuses},
            quality=quality,
        )

    firm = "Aktiv · belegter Fachvertrag"
    combined = "Aktiv dokumentiert · Fachstatus je Regel"
    validate({RULE: "B/R"}, firm)
    validate({RULE: "B/R"}, firm, source=f"[{RULE}](01-anlage.md#{RULE.lower()})")
    validate({RULE: "B/R"}, firm, source="[Fachquelle](../REQUIREMENTS.md)")
    validate({RULE: "I/R"}, "Aktiv dokumentiert · fachliche Validierung offen")
    validate({RULE: "B/R", OTHER_RULE: "E/?"}, combined)
    validate({RULE: "I/R"}, "Aktiv · Qualitätssicherung", quality=True)
    with pytest.raises(ValueError, match="Kontexttitel"):
        validate({RULE: "B/R"}, firm, title="Alte Anlage")
    with pytest.raises(ValueError, match="fremde Regelbelege"):
        validate({RULE: "B/R"}, firm, source=OTHER_RULE)
    with pytest.raises(ValueError, match=rf"Regellink {RULE}.*01-anlage.md"):
        validate(
            {RULE: "B/R"}, firm, source=f"[{RULE}](01-anlage.md#{OTHER_RULE.lower()})"
        )
    with pytest.raises(ValueError, match=rf"Regellink {RULE}.*01-anlage.md"):
        validate({RULE: "B/R"}, firm, source=f"[{RULE}](02-signale.md#{RULE.lower()})")
    with pytest.raises(ValueError, match="Entscheidungsstatus"):
        validate({RULE: "B/R", OTHER_RULE: "E/?"}, firm)
    with pytest.raises(ValueError, match="Entscheidungsstatus"):
        validate({RULE: "I/R"}, "Aktiv · Qualitätssicherung")
