from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Callable

from .effects import EffectProvider, execute_effect
from .runtime import RewindRuntime


class ToolClass(StrEnum):
    READ_ONLY = "read_only"
    WORKSPACE_MUTATION = "workspace_mutation"
    EXTERNAL_REVERSIBLE = "external_reversible"
    EXTERNAL_IRREVERSIBLE = "external_irreversible"
    UNKNOWN = "unknown"


@dataclass
class RegisteredTool:
    name: str
    handler: Callable[[Any], Any]
    classification: ToolClass
    validate: Callable[[Any], None] | None = None
    provider: EffectProvider | None = None


class ToolGateway:
    """Opt-in wrapper for explicitly classified, runtime-managed tools."""

    def __init__(self, runtime: RewindRuntime):
        self.runtime = runtime
        self._tools: dict[str, RegisteredTool] = {}

    def register(self, name: str, handler: Callable[[Any], Any], *,
                 classification: ToolClass, validate: Callable[[Any], None] | None = None,
                 provider: EffectProvider | None = None) -> None:
        if name in self._tools:
            raise ValueError(f"tool already registered: {name}")
        if classification in {ToolClass.EXTERNAL_REVERSIBLE, ToolClass.EXTERNAL_IRREVERSIBLE} and provider is None:
            raise ValueError("external tools require an effect provider")
        self._tools[name] = RegisteredTool(name, handler, classification, validate, provider)

    def call(self, name: str, arguments: Any, *, operation_id: str | None = None) -> Any:
        tool = self._tools.get(name)
        if tool is None:
            raise KeyError(f"unregistered tool: {name}")
        if tool.classification is ToolClass.UNKNOWN:
            raise PermissionError("unknown tools require explicit classification before execution")
        if tool.validate:
            tool.validate(arguments)
        self.runtime._emit("tool.started", name=name, classification=tool.classification.value)
        if tool.provider:
            key = operation_id or f"{self.runtime.run_id}:{self.runtime.branch_id}:{name}"
            return execute_effect(self.runtime, tool.provider, name, arguments, key)
        result = tool.handler(arguments)
        self.runtime._emit("tool.completed", name=name)
        return result
