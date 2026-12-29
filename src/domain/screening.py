"""The verdict of a prompt-injection screening (ADR 0007)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Screening:
    """``reason`` is written by the detector for the person who reviews the text. It may quote
    the text, so it is as untrusted as the text itself: never put it in a prompt."""

    suspicious: bool
    reason: str = ""
