from __future__ import annotations

import pytest

from src.domain.audience import (
    DEFAULT_SCOPE,
    EVERYTHING,
    Access,
    FolderRules,
    SearchScope,
    Status,
)
from src.domain.documents import document_title, section_name

RULES = FolderRules(archived=frozenset({"archive"}), restricted=frozenset({"internal"}))


@pytest.mark.parametrize(
    ("document_id", "status", "access"),
    [
        ("refunds.md", Status.CURRENT, Access.PUBLIC),
        ("archive/refunds.md", Status.ARCHIVED, Access.PUBLIC),
        ("hr/INTERNAL/2024/pay.pdf", Status.CURRENT, Access.RESTRICTED),
        ("internal/archive/old.md", Status.ARCHIVED, Access.RESTRICTED),
        # Only whole folder names count, never the file name or a part of a name.
        ("archive.md", Status.CURRENT, Access.PUBLIC),
        ("internal-news/archived/a.md", Status.CURRENT, Access.PUBLIC),
    ],
)
def test_folders_decide_status_and_access(document_id: str, status: Status, access: Access):
    assert RULES.status(document_id) is status
    assert RULES.access(document_id) is access


def test_the_fingerprint_depends_on_the_rules_and_not_on_their_order():
    one = FolderRules(archived=frozenset({"a", "b"}))
    assert one.fingerprint == FolderRules(archived=frozenset({"b", "a"})).fingerprint
    assert one.fingerprint != FolderRules(restricted=frozenset({"a", "b"})).fingerprint


def test_the_default_scope_is_the_safe_one():
    assert SearchScope(frozenset({Status.CURRENT}), frozenset({Access.PUBLIC})) == DEFAULT_SCOPE
    assert EVERYTHING.statuses == set(Status)
    with pytest.raises(ValueError, match="at least one"):
        SearchScope(statuses=frozenset())


@pytest.mark.parametrize(
    ("document_id", "headings", "title"),
    [
        ("a.md", [("Refund policy",), ("Refund policy", "Annual")], "Refund policy"),
        ("a.md", [(), ("Refund policy", "Annual")], "Refund policy"),  # text before the title
        ("guides/first_steps.md", [("Install",), ("Run",)], "First steps"),
        ("security-whitepaper.pdf", [(), ()], "Security whitepaper"),
    ],
)
def test_document_title(document_id: str, headings: list[tuple[str, ...]], title: str):
    assert document_title(document_id, headings) == title


@pytest.mark.parametrize(
    ("headings", "section"),
    [
        (("Refund policy", "Annual", "Limits"), "Annual > Limits"),
        (("Refund policy",), ""),
        ((), ""),
        (("Install", "Linux"), "Install > Linux"),
    ],
)
def test_section_name(headings: tuple[str, ...], section: str):
    assert section_name("Refund policy", headings) == section
