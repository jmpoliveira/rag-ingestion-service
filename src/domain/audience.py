"""Whether a document is still valid, and who may read it (ADR 0009).

Neither can be read from a vector: an outdated policy is written almost like the current one,
so similarity search finds both. They are facts about the document, stored on every chunk and
applied as a filter *before* the search ranks anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath


class Status(StrEnum):
    CURRENT = "current"
    ARCHIVED = "archived"  # kept in the index, left out of normal searches


class Access(StrEnum):
    PUBLIC = "public"
    RESTRICTED = "restricted"  # needs a caller who is allowed to read it


@dataclass(frozen=True, slots=True)
class SearchScope:
    """Which chunks a search may return. The default is the safe one: a reader that says
    nothing gets neither outdated nor restricted text."""

    statuses: frozenset[Status] = frozenset({Status.CURRENT})
    access: frozenset[Access] = frozenset({Access.PUBLIC})

    def __post_init__(self) -> None:
        if not self.statuses or not self.access:
            raise ValueError("a search scope needs at least one status and one access level")


DEFAULT_SCOPE = SearchScope()
EVERYTHING = SearchScope(frozenset(Status), frozenset(Access))


@dataclass(frozen=True, slots=True)
class FolderRules:
    """Classifies a document by the folders in its id (names are lowercase).

    A folder works for every format and needs no change to the documents, and whoever moves a
    file into it makes the decision where everybody can see it.
    """

    archived: frozenset[str] = frozenset()
    restricted: frozenset[str] = frozenset()

    @property
    def fingerprint(self) -> str:
        """Part of every document version: changing the rules classifies everything again."""
        archived, restricted = (",".join(sorted(x)) for x in (self.archived, self.restricted))
        return f"archived={archived};restricted={restricted}"

    def status(self, document_id: str) -> Status:
        return Status.ARCHIVED if _folders(document_id) & self.archived else Status.CURRENT

    def access(self, document_id: str) -> Access:
        return Access.RESTRICTED if _folders(document_id) & self.restricted else Access.PUBLIC


def _folders(document_id: str) -> frozenset[str]:
    # Any level and any case: "HR/Internal/x.md" must not become public because of a capital.
    return frozenset(part.lower() for part in PurePosixPath(document_id).parts[:-1])
