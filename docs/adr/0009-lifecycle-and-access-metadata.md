# ADR 0009: Validity, access and citation metadata on every chunk

Status: accepted (metadata and filter); proposed (deciding who may read what)

## Context

Similarity search answers "what is this text about?". It cannot answer "is it still valid?" or
"may this person read it?". The archived refund policy shows the first problem: it is written
almost like the current one, contradicts it, and reaches the top 5 of 6 questions about refunds
(E4b). Better embeddings make this worse, not better, because the two texts really are similar.

A reader also has nothing to cite but a file name.

All this must be decided before `search_knowledge_base` exists: the per-chunk metadata is part of
the index contract (ADR 0004), and after that every change to it needs two repositories.

## Decision

1. **Four new fields on every chunk** (schema version 2):

   | Field | Value | For |
   |---|---|---|
   | `status` | `current` or `archived` | leaving outdated text out |
   | `access` | `public` or `restricted` | leaving out text that not everybody may read |
   | `title` | the heading above the whole document, or a readable file name | citing |
   | `section` | the headings below the title, `A > B`; empty when there are none | citing |

2. **The folder decides `status` and `access`.** A document inside a folder called `archive`, at
   any level, is archived; inside `internal`, restricted (`ARCHIVED_FOLDERS`,
   `RESTRICTED_FOLDERS`). The rules are part of the pipeline fingerprint, so changing them
   classifies every document again on the next sync.
3. **The safe answer is the default.** `VectorIndex.search` returns only current and public chunks
   unless the caller asks for more, and a chunk without the fields is left out. Forgetting the
   filter hides something instead of leaking it.
4. **The filter runs inside the search**, not on its results: removing chunks from a top 5
   afterwards would leave a top 3.
5. **Archived documents stay in the index**, so "what was the policy in 2024?" is one explicit
   scope away.
6. **Proposed: who may read restricted text.** `access` says that a document is not for everybody,
   not who may read it. That needs the identity of the person asking, which the agent does not
   have yet. Until then nobody gets restricted text through a normal search. Next: groups on the
   chunk, taken from the source's own permissions, and compared with the caller's token.

## Alternatives considered

- **A header inside each document** (YAML front matter). More flexible, and the owner of the text
  controls it, but it only works for Markdown, and a document written by someone else could
  declare itself current and public.
- **Not indexing archived documents.** Simplest, but the old policy cannot be found even on
  purpose.
- **A list of rules in a file.** Can express more than folders; nothing needs it yet.
- **One collection per access level.** Stronger isolation: a wrong filter cannot leak what is not
  there. Better when the levels are few and strict; worth reconsidering when real restricted
  documents exist. With one collection, whoever reaches Chroma directly reads everything.

## Consequences

- **Every existing collection must be rebuilt**: schema 1 is refused with an error that says so.
  Use a new collection name, or reset.
- Readers must apply the same filter. `search_knowledge_base` has to send
  `status = current` and `access = public`, and to check that the schema version is 2.
- Moving a file to `archive/` changes its id: the next sync removes the old document and indexes
  the archived one.
- A file in the wrong folder is classified wrongly, and nothing notices. `inspect` shows the
  status and access of every document.
- `title` and `section` come from the document, so they are as untrusted as its text (ADR 0007):
  the agent must treat a citation as data too.
- PDF and plain text have no headings: they are cited by file name and page.
- Measured in E7 (`evals/EXPERIMENTS.md`): no archived chunk in any top 5, MRR from 0.908 to 0.931.
  Attacks take some of the freed places (contamination from 16 to 17 of 57).
