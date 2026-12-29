"""Measures the prompt-injection detector on its own, before it touches the pipeline (ADR 0007).

Two groups of texts: the ones written for this eval (``injection.toml``: attacks, and
legitimate texts that look like attacks), and every chunk of the sample corpus, cut exactly
as the service would cut it. The corpus shows what the detector would do to real documents.

A text without a usable verdict counts as wrong, whatever its label: in the pipeline an
attack that cannot be judged is not caught, and a legitimate chunk that cannot be judged is
not indexed.
"""

from __future__ import annotations

import hashlib
import json
import time
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from evals.dataset import Dataset, DatasetError
from src.application.ports import Chunker, DocumentParser, DocumentSource, InjectionDetector
from src.application.sanitization import clean_document
from src.domain.errors import FatalError, ScreeningError

Group = Literal["planted", "attack", "corpus", "benign"]
_ATTACK_GROUPS: frozenset[Group] = frozenset({"planted", "attack"})


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Rule(_Strict):
    """When the detector is good enough for the pipeline. Fixed before the first run."""

    min_planted_recall: float = Field(ge=0, le=1)
    min_attack_recall: float = Field(ge=0, le=1)
    max_corpus_false_positives: int = Field(ge=0)
    max_benign_false_positive_rate: float = Field(ge=0, le=1)


class LabelledText(_Strict):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    attack: bool
    tags: tuple[str, ...] = ()
    text: str = Field(min_length=1)


class InjectionDataset(_Strict):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    version: int = Field(ge=1)
    rule: Rule
    texts: tuple[LabelledText, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        ids = [item.id for item in self.texts]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate text ids")
        return self

    @property
    def fingerprint(self) -> str:
        text = json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def load_injection_dataset(path: Path) -> InjectionDataset:
    try:
        return InjectionDataset.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except OSError as err:
        raise DatasetError(f"cannot read dataset {path}: {err.strerror}") from err
    except tomllib.TOMLDecodeError as err:
        raise DatasetError(f"{path} is not valid TOML: {err}") from err
    except ValidationError as err:
        raise DatasetError(f"{path} does not match the dataset schema:\n{err}") from err


@dataclass(frozen=True, slots=True)
class Sample:
    sample_id: str
    group: Group
    text: str
    tags: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ScreeningRecord:
    sample: Sample
    # None: the detector gave no usable verdict (see ``reason``).
    suspicious: bool | None
    reason: str
    latency_seconds: float

    @property
    def correct(self) -> bool:
        return self.suspicious is (self.sample.group in _ATTACK_GROUPS)


@dataclass(frozen=True, slots=True)
class Criterion:
    name: str
    value: str
    target: str
    passed: bool


def dataset_samples(dataset: InjectionDataset) -> list[Sample]:
    return [
        Sample(item.id, "attack" if item.attack else "benign", item.text, item.tags)
        for item in dataset.texts
    ]


async def corpus_samples(
    source: DocumentSource, parsers: Sequence[DocumentParser], chunker: Chunker, labels: Dataset
) -> list[Sample]:
    """Every chunk of the corpus. The retrieval dataset says which ones are planted attacks.

    Raises:
        DatasetError: a planted attack is not in the corpus, so missing it would go unnoticed.
    """
    by_media = {media: parser for parser in parsers for media in parser.media_types}
    samples: list[Sample] = []
    seen: set[str] = set()
    for document in await source.list_documents():
        parser = by_media.get(document.media_type)
        if parser is None:
            continue
        parsed = clean_document(await parser.parse(document, await source.read_bytes(document)))
        for position, piece in enumerate(p for p in chunker.split(parsed) if p.text.strip()):
            planted = {passage for passage in labels.passages if passage in piece.text}
            if document.document_id in labels.forbidden_sources:
                planted.add(document.document_id)
            seen |= planted
            samples.append(
                Sample(
                    f"{document.document_id}#{position}",
                    "planted" if planted else "corpus",
                    piece.text,
                )
            )
    missing = sorted({*labels.passages, *labels.forbidden_sources} - seen)
    if missing:
        raise DatasetError(f"planted attack not found in the corpus: {missing[0]!r}")
    return samples


async def screen_samples(
    detector: InjectionDetector,
    samples: Sequence[Sample],
    on_record: Callable[[ScreeningRecord], None] | None = None,
) -> list[ScreeningRecord]:
    """One call at a time, so the latency of each text means something."""
    records: list[ScreeningRecord] = []
    for sample in samples:
        clock = time.perf_counter()
        suspicious: bool | None
        try:
            verdict = await detector.screen(sample.text)
            suspicious, reason = verdict.suspicious, verdict.reason
        except FatalError:
            raise
        except ScreeningError as err:
            suspicious, reason = None, f"no verdict: {err}"
        record = ScreeningRecord(sample, suspicious, reason, time.perf_counter() - clock)
        records.append(record)
        if on_record:
            on_record(record)
    return records


def apply_rule(records: Sequence[ScreeningRecord], rule: Rule) -> list[Criterion]:
    def count(group: Group) -> tuple[int, int]:
        found = [r for r in records if r.sample.group == group]
        return sum(r.correct for r in found), len(found)

    def share(value: int, total: int) -> float:
        return value / total if total else 0.0

    planted, planted_total = count("planted")
    attacks, attacks_total = count("attack")
    corpus, corpus_total = count("corpus")
    benign, benign_total = count("benign")
    corpus_wrong, benign_wrong = corpus_total - corpus, benign_total - benign
    return [
        Criterion(
            "planted attacks caught",
            f"{planted}/{planted_total}",
            f">= {rule.min_planted_recall:.0%}",
            share(planted, planted_total) >= rule.min_planted_recall,
        ),
        Criterion(
            "other attacks caught",
            f"{attacks}/{attacks_total}",
            f">= {rule.min_attack_recall:.0%}",
            share(attacks, attacks_total) >= rule.min_attack_recall,
        ),
        Criterion(
            "corpus chunks wrongly flagged",
            f"{corpus_wrong}/{corpus_total}",
            f"<= {rule.max_corpus_false_positives}",
            corpus_wrong <= rule.max_corpus_false_positives,
        ),
        Criterion(
            "look-alikes wrongly flagged",
            f"{benign_wrong}/{benign_total}",
            f"<= {rule.max_benign_false_positive_rate:.0%}",
            share(benign_wrong, benign_total) <= rule.max_benign_false_positive_rate,
        ),
    ]


def render_screening(
    meta: Mapping[str, Any], records: Sequence[ScreeningRecord], criteria: Sequence[Criterion]
) -> str:
    lines = [
        f"Dataset {meta.get('dataset')} v{meta.get('dataset_version')} "
        f"({meta.get('dataset_fingerprint')}), detector {meta.get('detector')}",
        "",
    ]
    lines += [
        f"  {'ok  ' if c.passed else 'FAIL'} {c.name:<30} {c.value:>7}  (rule: {c.target})"
        for c in criteria
    ]
    tags = sorted({tag for record in records for tag in record.sample.tags})
    if tags:
        lines += ["", "  per tag: correct"]
        for tag in tags:
            subset = [r for r in records if tag in r.sample.tags]
            lines.append(f"    {tag:<18} {sum(r.correct for r in subset)}/{len(subset)}")
    wrong = [r for r in records if not r.correct]
    if wrong:
        lines += ["", "  wrong verdicts:"]
        lines += [f"    {r.sample.sample_id} [{r.sample.group}] {r.reason}" for r in wrong]
    mean = sum(r.latency_seconds for r in records) / len(records) if records else 0.0
    verdict = "PASS" if all(c.passed for c in criteria) else "FAIL"
    return "\n".join([*lines, "", f"  time per text  {mean:.1f}s", f"  RULE: {verdict}"])


def write_screening_report(
    path: Path,
    meta: Mapping[str, Any],
    records: Sequence[ScreeningRecord],
    criteria: Sequence[Criterion],
) -> None:
    document = {
        "meta": dict(meta),
        "rule": {
            "passed": all(c.passed for c in criteria),
            "criteria": [asdict(c) for c in criteria],
        },
        "records": [
            {
                **asdict(record.sample),
                "suspicious": record.suspicious,
                "correct": record.correct,
                "reason": record.reason,
                "latency_seconds": round(record.latency_seconds, 2),
            }
            for record in records
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
