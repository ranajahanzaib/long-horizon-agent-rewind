from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def estimate_tokens(text: str) -> int:
    """Deterministic rough estimate; use provider tokenizers for exact budgets."""
    return max(1, (len(text) + 3) // 4) if text else 0


@dataclass
class DistilledContext:
    objective: str
    acceptance_criteria: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    completed: list[str] = field(default_factory=list)
    remaining: list[str] = field(default_factory=list)
    observations: list[dict[str, Any]] = field(default_factory=list)
    failures: list[dict[str, Any]] = field(default_factory=list)
    effects: list[dict[str, Any]] = field(default_factory=list)
    source_event_ids: list[str] = field(default_factory=list)

    def compact(self, *, max_tokens: int) -> dict[str, Any]:
        """Keep structured facts and trim only the oldest observations/failures."""
        if max_tokens < 1:
            raise ValueError("max_tokens must be positive")
        result = self.to_dict()
        while estimate_tokens(str(result)) > max_tokens and result["observations"]:
            result["observations"].pop(0)
        while estimate_tokens(str(result)) > max_tokens and result["failures"]:
            result["failures"].pop(0)
        if estimate_tokens(str(result)) > max_tokens:
            raise ValueError("essential distilled context exceeds the token budget")
        result["token_estimate"] = estimate_tokens(str(result))
        result["discarded_observations"] = len(self.observations) - len(result["observations"])
        result["discarded_failures"] = len(self.failures) - len(result["failures"])
        return result

    def to_dict(self) -> dict[str, Any]:
        return {"objective": self.objective, "acceptance_criteria": list(self.acceptance_criteria),
                "constraints": list(self.constraints), "completed": list(self.completed),
                "remaining": list(self.remaining), "observations": list(self.observations),
                "failures": list(self.failures), "effects": list(self.effects),
                "source_event_ids": list(self.source_event_ids)}


@dataclass
class FailureMemory:
    """Evidence-carrying lessons that can be copied into a recovery branch."""
    lessons: list[dict[str, Any]] = field(default_factory=list)

    def add(self, *, category: str, signature: str, evidence: str,
            lesson: str, verified: bool = False, source_checkpoint: str | None = None) -> None:
        self.lessons.append({"category": category, "signature": signature,
                             "evidence": evidence, "lesson": lesson,
                             "verified": verified, "source_checkpoint": source_checkpoint})

    def applicable(self, category: str) -> list[dict[str, Any]]:
        return [lesson for lesson in self.lessons if lesson["category"] == category]
