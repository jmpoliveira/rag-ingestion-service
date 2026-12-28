# ADR 0008: Markdown is chunked by heading, with the heading path on every chunk

Status: accepted

## Context

A chunk decides two things at once: what one vector describes, and what text the agent reads.
Cutting by length (1000 characters, overlap 200) ignores the document's structure, so one
chunk often mixes subjects. Cutting shorter (500, experiment E2) did not fix that: it only
moved the borders, and short pieces lost the title that told what they were about.

Most of a knowledge base is written in sections with headings. That structure is already the
author's answer to "what belongs together".

## Decision

1. **One Markdown section, one chunk** (`MarkdownHeadingChunker`): a chunk never crosses a
   heading of level 1 to 3. A section longer than `CHUNK_SIZE` is split by length inside itself.
2. **Every chunk starts with the path of headings above it**, for example
   `Support response times (SLA) > Escalation`. It is part of the stored text, so it shapes
   the vector and the agent reads it. It is added on top of `CHUNK_SIZE`.
3. **PDF and plain text keep the length-based cut**: they have no reliable headings. PDF chunks
   still never cross a page.
4. **`CHUNK_STRATEGY` selects it** (`heading_context` by default; `heading` and `recursive`
   remain, to repeat the experiments). It is part of the pipeline fingerprint, so changing it
   re-ingests every document on the next sync.
5. **Headings are untrusted input.** A line over 120 characters is not treated as a heading, so
   a huge title cannot be repeated on every chunk. Lines inside code fences are ignored.

## Evidence

Retrieval evals, `bge-m3`, dataset v5, 57 questions (`evals/EXPERIMENTS.md`, E4):

| | By length | By heading | By heading, with path |
|---|---|---|---|
| MRR | 0.868 | 0.879 | **0.908** |
| hit@5 | 98.2% | 100% | **100%** |
| contamination | 35.1% | 28.1% | 28.1% |

Cutting by section was not enough on its own; the added path is what passed the rule.

## Alternatives considered

- **LangChain's `MarkdownHeaderTextSplitter`.** Does not report where each section starts, and
  the index stores that position. The parser needed is small.
- **Merging short sections up to a minimum size.** Fewer tiny chunks, but it mixes subjects
  again. To be measured if short chunks become a problem.
- **Search small, deliver large** (retrieve a section, give the agent its whole parent). Promising
  and compatible with this decision; it belongs to the retriever.
- **An LLM-written summary of context for each chunk.** Often effective, but it costs a model
  call per chunk and puts generated text in the index.

## Consequences

- The index has about twice as many chunks (101 instead of 54) and five of them carry about a
  third less text, so the agent receives less context for the same k.
- A chunk's text is no longer always a literal slice of the page: `start_index` points at the
  page's own text, after the path.
- **A planted paragraph with its own heading becomes easier to retrieve**, not harder: it went
  from 1 question to 7 (see ADR 0007). Total contamination fell only because the spam post
  was retrieved less.
- Headings written with underlines (`===`) are not recognised; such a document is cut by length.
