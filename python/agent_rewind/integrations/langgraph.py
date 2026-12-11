from __future__ import annotations

from typing import Any

from ..runtime import RewindRuntime


class RewindGraph:
    """Small LangGraph-compatible wrapper for invoke/ainvoke boundaries."""

    def __init__(self, graph: Any, runtime: RewindRuntime):
        self.graph = graph
        self.runtime = runtime

    def invoke(self, input: Any, config: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        result = self.graph.invoke(input, config=config or {}, **kwargs)
        self.runtime.checkpoint(result, context={"input": input}, step=1, reason="langgraph.invoke")
        return result

    async def ainvoke(self, input: Any, config: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        result = await self.graph.ainvoke(input, config=config or {}, **kwargs)
        self.runtime.checkpoint(result, context={"input": input}, step=1, reason="langgraph.ainvoke")
        return result

    def __getattr__(self, name: str) -> Any:
        return getattr(self.graph, name)


def wrap_graph(graph: Any, runtime: RewindRuntime) -> RewindGraph:
    return RewindGraph(graph, runtime)
