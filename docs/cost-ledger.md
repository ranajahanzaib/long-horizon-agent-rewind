# Cost and usage ledger

`RewindRuntime.record_usage()` appends model/step token counts and optionally explicit estimated and actual decimal cost values. Any supplied amount requires a currency code. Values are stored as decimal strings rather than binary floating point; estimated and actual values remain separate. Checkpoint manifests capture the maximum cost event ID for that run at the checkpoint boundary.

```python
runtime.record_usage(
    step=12,
    model="provider/model-id",
    input_tokens=1400,
    output_tokens=280,
    estimated_cost="0.0042",
    currency="USD",
)
```

The local dashboard and `rewind costs` show only recorded values. Rewind does not infer a price schedule, fill missing actual costs, calculate recovery savings, or erase events when branching. This release does not include a provider pricing catalog or analytical comparison engine.
