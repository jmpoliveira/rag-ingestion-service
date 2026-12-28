from __future__ import annotations

import pytest

from src.domain.documents import Page, ParsedDocument, SourceDocument, TextSpan
from src.infrastructure.chunking.markdown import MarkdownHeadingChunker
from src.infrastructure.chunking.recursive import RecursiveChunker

ARTICLE = """# Refund policy

Intro text.

## Annual

Refundable within 30 days.

## Monthly

Not refunded.

### Exceptions

None.
"""


def _document(text: str, media_type: str = "text/markdown") -> ParsedDocument:
    return ParsedDocument(SourceDocument("a.md", media_type, "h", 1), (Page(1, text),))


def _split(
    text: str, *, context: bool, size: int = 1000, media_type: str = "text/markdown"
) -> list[TextSpan]:
    recursive = RecursiveChunker(chunk_size=size, chunk_overlap=0)
    chunker = MarkdownHeadingChunker(recursive, heading_context=context)
    return list(chunker.split(_document(text, media_type)))


def test_each_section_is_one_chunk_with_its_own_heading():
    assert [span.text for span in _split(ARTICLE, context=False)] == [
        "# Refund policy\n\nIntro text.",
        "## Annual\n\nRefundable within 30 days.",
        "## Monthly\n\nNot refunded.",
        "### Exceptions\n\nNone.",
    ]


def test_with_context_each_chunk_starts_with_the_path_of_headings():
    assert [span.text for span in _split(ARTICLE, context=True)] == [
        "Refund policy\n\nIntro text.",
        "Refund policy > Annual\n\nRefundable within 30 days.",
        "Refund policy > Monthly\n\nNot refunded.",
        "Refund policy > Monthly > Exceptions\n\nNone.",
    ]


@pytest.mark.parametrize("context", [False, True])
def test_start_index_points_at_the_text_in_the_page(context: bool):
    for span in _split(ARTICLE, context=context):
        body = span.text.split("\n\n", 1)[1] if context else span.text
        assert ARTICLE[span.start_index :].startswith(body)


def test_every_piece_of_a_long_section_keeps_the_context():
    # Arrange
    text = "# Guide\n\n## Roles\n\n" + " ".join(f"word{i}" for i in range(60))

    # Act
    spans = _split(text, context=True, size=100)

    # Assert
    assert len(spans) > 1
    assert all(span.text.startswith("Guide > Roles\n\n") for span in spans)


def test_a_new_heading_replaces_the_deeper_ones():
    spans = _split("# A\n\n### Deep\n\nx\n\n## B\n\ny", context=True)
    assert [span.text for span in spans] == ["A > Deep\n\nx", "A > B\n\ny"]


def test_text_before_the_first_heading_is_kept():
    spans = _split("Preface.\n\n# Title\n\nBody.", context=True)
    assert [span.text for span in spans] == ["Preface.", "Title\n\nBody."]


def test_hash_lines_inside_code_fences_are_not_headings():
    # Arrange
    text = "# Setup\n\n```bash\n# a comment\nmake\n```\n\nDone."

    # Act
    spans = _split(text, context=True)

    # Assert
    assert len(spans) == 1
    assert "# a comment" in spans[0].text


def test_an_unclosed_fence_loses_no_text():
    spans = _split("# A\n\n```\n# not a heading\nend", context=False)
    assert [span.text for span in spans] == ["# A\n\n```\n# not a heading\nend"]


@pytest.mark.parametrize("line", ["#hashtag", "#### Too deep", "# " + "x" * 200])
def test_lines_that_do_not_cut_stay_as_text(line: str):
    # Arrange / Act
    spans = _split(f"# Title\n\nBefore.\n\n{line}\n\nAfter.", context=True)

    # Assert
    assert len(spans) == 1
    assert line in spans[0].text


def test_a_document_with_only_headings_is_not_lost():
    assert [span.text for span in _split("# One\n\n## Two", context=True)] == ["# One\n\n## Two"]


@pytest.mark.parametrize("media_type", ["text/plain", "application/pdf"])
def test_other_formats_are_cut_by_length(media_type: str):
    spans = _split(ARTICLE, context=True, media_type=media_type)
    assert [span.text for span in spans] == [ARTICLE.strip()]


def test_fingerprints_tell_the_strategies_apart():
    # Arrange
    recursive = RecursiveChunker(chunk_size=1000, chunk_overlap=200)

    # Act
    names = {
        recursive.fingerprint,
        MarkdownHeadingChunker(recursive, heading_context=False).fingerprint,
        MarkdownHeadingChunker(recursive, heading_context=True).fingerprint,
    }

    # Assert
    assert len(names) == 3
    assert "heading-context:v1;recursive:1000:200" in names
