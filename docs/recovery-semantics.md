# Recovery semantics

`RewindRuntime.resume(checkpoint_id)` validates the manifest and every referenced content blob, compares the observed workspace tree to the saved tree, and identifies unresolved effect states. It returns the saved state and a report. It does not execute the agent, acquire an execution lease, restore files in place, or decide what an external provider did.

Call `restore_workspace(checkpoint_id, destination)` to materialize the workspace into a new or empty directory. Review the report and reconcile unresolved effects through provider-specific evidence before running an agent again. Completed effects remain in the store regardless of branch selection.

The graph adapter checkpoints after `invoke`/`ainvoke` returns. Agents needing intermediate durable boundaries should call `checkpoint()` at quiescent points or use `run_steps()`.
