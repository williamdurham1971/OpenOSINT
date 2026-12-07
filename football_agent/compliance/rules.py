"""Typed view of data/compliance/ffar_research.json. Nothing is added here:
the loader only types what the research file says."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

RESEARCH_FILE = Path(__file__).resolve().parent.parent / "data" / "compliance" / "ffar_research.json"

STATUSES = {"in_force", "suspended", "unknown"}
CONFIDENCES = {"high", "medium", "low"}


@dataclass(frozen=True)
class Rule:
    rule_id: str
    topic: str
    statement: str
    status: str
    applies_to: str
    numbers: dict[str, Any]
    sources: tuple[str, ...]
    as_of: str
    confidence: str
    notes: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def verified(self) -> bool:
        """True only when status is known and confidence is not low."""
        return self.status != "unknown" and self.confidence != "low"

    def citation(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "status": self.status,
            "confidence": self.confidence,
            "as_of": self.as_of,
            "sources": list(self.sources),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "topic": self.topic,
            "statement": self.statement,
            "status": self.status,
            "applies_to": self.applies_to,
            "numbers": dict(self.numbers),
            "sources": list(self.sources),
            "as_of": self.as_of,
            "confidence": self.confidence,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Rule":
        status = d.get("status") or "unknown"
        conf = d.get("confidence") or "low"
        if status not in STATUSES:
            raise ValueError(f"{d.get('rule_id')}: bad status {status!r}")
        if conf not in CONFIDENCES:
            raise ValueError(f"{d.get('rule_id')}: bad confidence {conf!r}")
        sources = tuple(d.get("sources") or ())
        if not sources:
            raise ValueError(f"{d.get('rule_id')}: rule without sources")
        if not d.get("as_of"):
            raise ValueError(f"{d.get('rule_id')}: rule without as_of")
        known = {"rule_id", "topic", "statement", "status", "applies_to", "numbers",
                 "sources", "as_of", "confidence", "notes"}
        return cls(
            rule_id=d["rule_id"],
            topic=d.get("topic", ""),
            statement=d.get("statement", ""),
            status=status,
            applies_to=d.get("applies_to", ""),
            numbers=dict(d.get("numbers") or {}),
            sources=sources,
            as_of=d["as_of"],
            confidence=conf,
            notes=d.get("notes") or "",
            extra={k: v for k, v in d.items() if k not in known},
        )


def load_rules(path: Path | str | None = None) -> dict[str, Rule]:
    if path is None:
        return dict(_cached())
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {r.rule_id: r for r in (Rule.from_dict(x) for x in data)}


@lru_cache(maxsize=1)
def _cached() -> dict[str, Rule]:
    data = json.loads(RESEARCH_FILE.read_text(encoding="utf-8"))
    return {r.rule_id: r for r in (Rule.from_dict(x) for x in data)}


def get_rule(rule_id: str, rules: dict[str, Rule] | None = None) -> Rule | None:
    return (rules if rules is not None else _cached()).get(rule_id)
