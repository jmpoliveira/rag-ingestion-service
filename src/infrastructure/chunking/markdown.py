"""Chunking Markdown by heading: one section, one chunk.

Cutting by length packs unrelated text together: with 500-character chunks the "Escalation"
section of the SLA article shared its chunk with the business hours, and the question about
escalating stopped finding it (evals/EXPERIMENTS.md, E2). Here a chunk never crosses a
heading, so its vector describes one subject. A section longer than ``chunk_size`` is still
split by length, inside the section.

Two variants, so the evals can tell which part of the idea helps:

- without context: the section keeps its own heading line, as written;
- with context: every chunk starts with the path of headings above it (``Refund policy >
  Monthly Pro subscriptions``), including the later pieces of a long section, which would
  otherwise say "they are not refunded" without saying what.

Only Markdown has headings: other media types use the splitter given as ``fallback``.
A small parser instead of LangChain's ``MarkdownHeaderTextSplitter`` because that one drops the
position of each section in the page (``start_index``).
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from src.domain.documents import Page, ParsedDocument, TextSpan
from src.infrastructure.chunking.recursive import RecursiveChunker

MARKDOWN = "text/markdown"
# Bump when the way sections are cut changes: it is part of every document version.
_RULES_VERSION = 1
# Deeper headings (####) stay inside their section: on their own they give tiny chunks.
_MAX_LEVEL = 3
# Documents are untrusted: a huge "heading" repeated on every chunk would multiply the index.
# A longer line is treated as ordinary text, so nothing is lost.
_MAX_HEADING_CHARS = 120
_HEADING = re.compile(rf"^(#{{1,{_MAX_LEVEL}}}) +(\S.*?)(?: +#+)?$")
_FENCE = re.compile(r"^(`{3,}|~{3,})")


@dataclass(frozen=True, slots=True)
class _Section:
    path: tuple[str, ...]
    start: int  # position of the heading line (or of the text, before the first heading)
    body_start: int
    end: int


class MarkdownHeadingChunker:
    def __init__(self, fallback: RecursiveChunker, *, heading_context: bool) -> None:
        self._splitter = fallback
        self._context = heading_context

    @property
    def fingerprint(self) -> str:
        name = "heading-context" if self._context else "heading"
        return f"{name}:v{_RULES_VERSION};{self._splitter.fingerprint}"

    def split(self, document: ParsedDocument) -> Sequence[TextSpan]:
        if document.source.media_type != MARKDOWN:
            return self._splitter.split(document)
        spans = [span for page in document.pages for span in self._split_page(page)]
        # A document made only of headings has no section text, but it is not empty.
        return spans or self._splitter.split(document)

    def _split_page(self, page: Page) -> Iterator[TextSpan]:
        for section in _sections(page.text):
            if not page.text[section.body_start : section.end].strip():
                continue  # a title followed directly by a sub-heading: nothing to retrieve
            start = section.body_start if self._context else section.start
            prefix = " > ".join(section.path) + "\n\n" if self._context and section.path else ""
            for piece in self._splitter.split_text(page.text[start : section.end]):
                position = -1 if piece.start_index < 0 else start + piece.start_index
                yield TextSpan(page.number, position, prefix + piece.text, section.path)


def _sections(text: str) -> Iterator[_Section]:
    """Cut at each heading up to ``_MAX_LEVEL``, ignoring ``#`` lines inside code fences."""
    path: dict[int, str] = {}
    start = body_start = position = 0
    fence: str | None = None
    for line in text.splitlines(keepends=True):
        content = line.rstrip("\n")
        marker = _FENCE.match(content)
        if marker and fence is None:
            fence = marker.group(1)
        elif marker and fence is not None and content.strip().startswith(fence):
            fence = None
        elif fence is None and (heading := _HEADING.match(content)):
            title = heading.group(2)
            if len(title) <= _MAX_HEADING_CHARS:
                yield _Section(tuple(path.values()), start, body_start, position)
                level = len(heading.group(1))
                path = {above: name for above, name in path.items() if above < level}
                path[level] = title
                start, body_start = position, position + len(line)
        position += len(line)
    yield _Section(tuple(path.values()), start, body_start, position)
