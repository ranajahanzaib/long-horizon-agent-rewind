from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class CheckpointPolicy:
    every_steps: int = 1

    def __post_init__(self) -> None:
        if self.every_steps < 1:
            raise ValueError("every_steps must be at least 1")

    @classmethod
    def every_n_steps(cls, count: int) -> "CheckpointPolicy":
        return cls(count)

    def should_checkpoint(self, step: int) -> bool:
        return step > 0 and step % self.every_steps == 0


@dataclass
class RecoveryReport:
    checkpoint_id: str
    integrity_verified: bool
    workspace_drift: list[str] = field(default_factory=list)
    unresolved_effects: list[dict[str, Any]] = field(default_factory=list)
    ready: bool = False
