"""Line links in the active requirements must still identify their tests."""

from scripts.update_test_references import LINK, ROOT, update


def test_named_test_references_have_current_line_numbers():
    docs = list((ROOT / "docs/anforderungen").glob("*.md"))
    assert any(LINK.search(doc.read_text()) for doc in docs)
    assert [doc.name for doc in docs if update(doc) != doc.read_text()] == [], (
        "Run python scripts/update_test_references.py"
    )
