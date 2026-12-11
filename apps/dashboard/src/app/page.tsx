"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

type Checkpoint = {
  checkpoint_id: string;
  run_id: string;
  branch_id: string;
  parent_checkpoint_id: string | null;
  step: number;
  reason: string;
  created_at: number;
  manifest_hash: string;
  agent_state?: { blob_hash: string };
  workspace?: { snapshot_hash: string };
};
type EffectRecord = {
  operation_id: string;
  run_id: string;
  branch_id: string;
  provider: string;
  operation: string;
  state: string;
  attempt_count: number;
  created_at: number;
};
type CostRecord = {
  run_id: string;
  branch_id: string;
  step: number;
  input_tokens: number;
  output_tokens: number;
  model: string | null;
  estimated_cost: string | null;
  actual_cost: string | null;
  currency: string | null;
  created_at: number;
};
type Overview = {
  checkpoints: Checkpoint[];
  effects: EffectRecord[];
  costs: CostRecord[];
  branch_records: { branch_id: string; run_id: string; parent_branch: string | null; checkpoint_id: string | null; created_at: number }[];
  runs: string[];
  branches: string[];
  store: string;
};
type Inspection = {
  checkpoint_id: string;
  integrity_verified: boolean;
  workspace_drift: string[];
  unresolved_effects: EffectRecord[];
  ready: boolean;
};

const unresolvedStates = new Set(["INTENT", "DISPATCHED", "UNKNOWN", "RECONCILING", "MANUAL_REVIEW_REQUIRED"]);
const money = (amount: string | null, currency: string | null) => amount === null ? "Not recorded" : `${currency ?? "Unknown currency"} ${amount}`;
const dateTime = (value: number) => new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value * 1000));

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { ...init, headers: { "Content-Type": "application/json", ...init?.headers }, cache: "no-store" });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error ?? `Request failed (${response.status})`);
  return body as T;
}

function Icon({ name }: { name: "overview" | "runs" | "checkpoints" | "recovery" | "effects" | "costs" | "docs" | "search" | "sun" | "moon" | "refresh" | "arrow" | "close" | "branch" | "clock" | "check" | "warning" | "database" }) {
  const paths: Record<string, React.ReactNode> = {
    overview: <><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></>,
    runs: <><path d="M4 5h16M4 12h16M4 19h10"/><circle cx="7" cy="5" r="1" fill="currentColor"/><circle cx="7" cy="12" r="1" fill="currentColor"/><circle cx="7" cy="19" r="1" fill="currentColor"/></>,
    checkpoints: <><path d="M5 4v16m0-12h14l-3 4 3 4H5"/></>,
    recovery: <><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5m4-1v5l3 2"/></>,
    effects: <><path d="M8 7h12M4 7h.01M8 12h12M4 12h.01M8 17h12M4 17h.01"/><circle cx="5" cy="7" r="2"/><circle cx="5" cy="12" r="2"/><circle cx="5" cy="17" r="2"/></>,
    costs: <><path d="M12 2v20m5-15c0-1.7-2.2-3-5-3S7 5.3 7 7s2.2 3 5 3 5 1.3 5 3-2.2 3-5 3-5-1.3-5-3"/></>,
    docs: <><path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 13h7M9 17h7"/></>,
    search: <><circle cx="10.8" cy="10.8" r="6.8"/><path d="m16 16 5 5"/></>,
    sun: <><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></>,
    moon: <path d="M20.8 14.1A8.5 8.5 0 0 1 9.9 3.2 8.5 8.5 0 1 0 20.8 14Z"/>,
    refresh: <><path d="M20 7v5h-5"/><path d="M4.9 9A7.5 7.5 0 0 1 18 6l2 2M4 17v-5h5"/><path d="M19.1 15A7.5 7.5 0 0 1 6 18l-2-2"/></>,
    arrow: <><path d="M5 12h14M13 6l6 6-6 6"/></>,
    close: <><path d="m6 6 12 12M18 6 6 18"/></>,
    branch: <><circle cx="6" cy="6" r="2"/><circle cx="18" cy="18" r="2"/><circle cx="18" cy="6" r="2"/><path d="M8 6h4a6 6 0 0 1 6 6v4m-12-8v10a2 2 0 0 0 2 2h8"/></>,
    clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
    check: <><path d="m5 12 4 4L19 6"/></>,
    warning: <><path d="m12 3 10 18H2L12 3Z"/><path d="M12 9v5m0 3h.01"/></>,
    database: <><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/></>,
  };
  return <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">{paths[name]}</svg>;
}

function SectionTitle({ eyebrow, title, description, action }: { eyebrow: string; title: string; description: string; action?: React.ReactNode }) {
  return <div className="section-title"><div><div className="eyebrow">{eyebrow}</div><h1>{title}</h1><p>{description}</p></div>{action}</div>;
}

export default function Dashboard() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<Checkpoint | null>(null);
  const [inspection, setInspection] = useState<Inspection | null>(null);
  const [inspectBusy, setInspectBusy] = useState(false);
  const [forkName, setForkName] = useState("recovery");
  const [effect, setEffect] = useState<EffectRecord | null>(null);
  const [effectHistory, setEffectHistory] = useState<unknown[] | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const [mobileNav, setMobileNav] = useState(false);
  const [search, setSearch] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try { setData(await request<Overview>("/api/overview")); setError(null); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "The local runtime API could not be reached."); }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => { const saved = window.localStorage.getItem("rewind-theme"); if (saved === "light" || saved === "dark") setTheme(saved); }, []);
  useEffect(() => { document.documentElement.dataset.theme = theme; window.localStorage.setItem("rewind-theme", theme); }, [theme]);
  useEffect(() => { if (!message) return; const timer = window.setTimeout(() => setMessage(null), 4000); return () => window.clearTimeout(timer); }, [message]);

  const checkpoints = useMemo(() => [...(data?.checkpoints ?? [])].sort((a, b) => b.created_at - a.created_at), [data]);
  const unresolved = useMemo(() => (data?.effects ?? []).filter((item) => unresolvedStates.has(item.state)), [data]);
  const totalTokens = useMemo(() => (data?.costs ?? []).reduce((sum, item) => sum + item.input_tokens + item.output_tokens, 0), [data]);
  const inputTokens = useMemo(() => (data?.costs ?? []).reduce((sum, item) => sum + item.input_tokens, 0), [data]);
  const outputTokens = totalTokens - inputTokens;
  const branchLatest = useMemo(() => {
    const groups = new Map<string, Checkpoint[]>();
    for (const cp of data?.checkpoints ?? []) groups.set(cp.branch_id, [...(groups.get(cp.branch_id) ?? []), cp]);
    return [...groups.entries()].map(([branch, items]) => ({ branch, items: items.sort((a, b) => a.step - b.step) }));
  }, [data]);
  const filteredCheckpoints = useMemo(() => checkpoints.filter((item) => `${item.checkpoint_id} ${item.run_id} ${item.branch_id} ${item.reason}`.toLowerCase().includes(search.toLowerCase())), [checkpoints, search]);

  async function inspectCheckpoint() {
    if (!selected) return;
    setInspectBusy(true); setInspection(null);
    try { setInspection(await request<Inspection>("/api/recovery-inspect", { method: "POST", body: JSON.stringify({ checkpoint_id: selected.checkpoint_id }) })); }
    catch (reason) { setMessage(reason instanceof Error ? reason.message : "Recovery inspection failed."); }
    finally { setInspectBusy(false); }
  }

  async function forkCheckpoint() {
    if (!selected || !forkName.trim()) return;
    try { const result = await request<{ branch_id: string }>("/api/fork", { method: "POST", body: JSON.stringify({ checkpoint_id: selected.checkpoint_id, name: forkName.trim() }) }); setMessage(`Created branch ${result.branch_id}`); await load(); }
    catch (reason) { setMessage(reason instanceof Error ? reason.message : "Could not create branch."); }
  }

  async function showEffect(item: EffectRecord) {
    setEffect(item); setEffectHistory(null);
    try { const result = await request<{ history: unknown[] }>(`/api/effects/${encodeURIComponent(item.operation_id)}`); setEffectHistory(result.history); }
    catch (reason) { setMessage(reason instanceof Error ? reason.message : "Could not load effect history."); }
  }

  return <div className="app-shell" data-theme={theme}>
    <aside className={`sidebar ${mobileNav ? "sidebar-open" : ""}`}>
      <a className="brand" href="#overview" onClick={() => setMobileNav(false)}><span className="brand-mark"><span/></span><span>rewind<span className="brand-period">.</span></span><span className="brand-version">LOCAL</span></a>
      <div className="workspace-select" aria-label="Current workspace"><span className="workspace-avatar">R</span><span className="workspace-copy"><strong>Local workspace</strong><small>Personal environment</small></span></div>
      <div className="nav-label">WORKSPACE</div>
      <nav aria-label="Workspace navigation" className="nav-list">
        <a className="nav-item active" href="#overview" onClick={() => setMobileNav(false)}><Icon name="overview"/><span>Overview</span></a>
        <a className="nav-item" href="#runs" onClick={() => setMobileNav(false)}><Icon name="runs"/><span>Agent runs</span><span className="nav-count">{data?.runs.length ?? "—"}</span></a>
        <a className="nav-item" href="#checkpoints" onClick={() => setMobileNav(false)}><Icon name="checkpoints"/><span>Checkpoints</span></a>
        <a className="nav-item" href="#recovery" onClick={() => setMobileNav(false)}><Icon name="recovery"/><span>Recovery center</span>{unresolved.length > 0 && <span className="nav-alert">{unresolved.length}</span>}</a>
      </nav>
      <div className="nav-label nav-spaced">DIAGNOSTICS</div>
      <nav aria-label="Diagnostics navigation" className="nav-list">
        <a className="nav-item" href="#effects" onClick={() => setMobileNav(false)}><Icon name="effects"/><span>Effect ledger</span></a>
        <a className="nav-item" href="#costs" onClick={() => setMobileNav(false)}><Icon name="costs"/><span>Cost explorer</span></a>
        <span className="nav-item nav-disabled" title="Not available in this release"><Icon name="branch"/><span>Failure memory</span><small>PLANNED</small></span>
      </nav>
      <div className="nav-label nav-spaced">EVALUATION</div>
      <nav aria-label="Evaluation navigation" className="nav-list"><span className="nav-item nav-disabled" title="No benchmark results are available"><Icon name="runs"/><span>Benchmarks</span><small>PLANNED</small></span></nav>
      <div className="sidebar-bottom"><div className="connection"><span className={`connection-dot ${error ? "offline" : ""}`}/><span>{error ? "Runtime disconnected" : "Local runtime"}</span></div><a className="docs-link" href="https://github.com/ranajahanzaib/long-horizon-agent-rewind#readme" target="_blank" rel="noreferrer"><Icon name="docs"/><span>Documentation</span><Icon name="arrow"/></a><div className="user-row"><span className="user-avatar">RJ</span><span><strong>Local operator</strong><small>Single-user mode</small></span><span className="more">···</span></div></div>
    </aside>

    {mobileNav && <button className="mobile-scrim" aria-label="Close navigation" onClick={() => setMobileNav(false)}/>}
    <main className="main-column" id="overview">
      <header className="topbar"><button className="mobile-menu" aria-label="Open navigation" onClick={() => setMobileNav(true)}><span/><span/><span/></button><div className="breadcrumbs"><span>Workspace</span><span className="crumb-slash">/</span><strong>Overview</strong></div><div className="top-actions"><div className="runtime-pill"><span className={`connection-dot ${error ? "offline" : ""}`}/>{error ? "Disconnected" : "Connected"}</div><button className="icon-button" aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`} title="Switch theme" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}><Icon name={theme === "dark" ? "sun" : "moon"}/></button><button className="icon-button" aria-label="Refresh runtime data" title="Refresh data" onClick={() => void load()}><Icon name="refresh"/></button><span className="top-avatar">RJ</span></div></header>
      <div className="content">
        <SectionTitle eyebrow="RUNTIME OVERVIEW" title="Execution health" description="A live view of your local checkpoint store and recovery safety." action={<button className="button button-secondary refresh-action" onClick={() => void load()} disabled={loading}><Icon name="refresh"/>{loading ? "Refreshing" : "Refresh data"}</button>}/>
        {error && <div className="alert-banner" role="alert"><Icon name="warning"/><div><strong>Could not connect to the Rewind runtime.</strong><span>{error} Start `rewind-dashboard` on port 3000, then refresh.</span></div><button onClick={() => void load()}>Retry</button></div>}
        <div className="metrics-grid" aria-label="Runtime metrics">
          <Metric label="Committed checkpoints" value={loading ? "—" : String(data?.checkpoints.length ?? 0)} note="Records in the active store" icon="checkpoints" tone="blue"/>
          <Metric label="Observed runs" value={loading ? "—" : String(data?.runs.length ?? 0)} note="Distinct run identifiers" icon="runs" tone="violet"/>
          <Metric label="Branches" value={loading ? "—" : String(data?.branches.length ?? 0)} note="Recorded execution lineage" icon="branch" tone="green"/>
          <Metric label="Effects to review" value={loading ? "—" : String(unresolved.length)} note="Unresolved ledger states" icon="warning" tone={unresolved.length ? "amber" : "green"}/>
        </div>

        <div className="section-anchor" id="runs"><div className="section-heading"><div><div className="eyebrow">ACTIVITY</div><h2>Checkpoint timeline</h2></div><span className="section-meta">Step boundaries by recorded branch</span></div>
          <section className="panel timeline-panel" aria-label="Checkpoint timeline"><Timeline groups={branchLatest} onSelect={(cp) => { setSelected(cp); setInspection(null); }}/><div className="timeline-foot"><span><i className="legend-dot legend-current"/>Committed checkpoints</span><span className="timeline-source"><Icon name="database"/> Derived from local runtime records</span></div></section>
        </div>

        <div className="section-anchor" id="checkpoints"><div className="section-heading"><div><div className="eyebrow">EXECUTION HISTORY</div><h2>Recent checkpoints</h2></div><div className="table-tools"><label className="search-box"><Icon name="search"/><input aria-label="Search checkpoints" placeholder="Search checkpoints" value={search} onChange={(event) => setSearch(event.target.value)}/></label><span className="section-meta">{filteredCheckpoints.length} records</span></div></div>
          <section className="panel table-panel"><div className="table-scroll"><table><thead><tr><th>Checkpoint</th><th>Run / branch</th><th>Step</th><th>Reason</th><th>Created</th><th><span className="sr-only">Select</span></th></tr></thead><tbody>{loading ? <tr><td colSpan={6}><div className="table-empty">Loading runtime records…</div></td></tr> : filteredCheckpoints.length ? filteredCheckpoints.slice(0, 20).map((cp) => <tr key={cp.checkpoint_id} className={selected?.checkpoint_id === cp.checkpoint_id ? "row-selected" : ""} onClick={() => { setSelected(cp); setInspection(null); }} tabIndex={0} onKeyDown={(event) => { if (event.key === "Enter") { setSelected(cp); setInspection(null); } }}><td><span className="checkpoint-glyph"><Icon name="checkpoints"/></span><span className="mono primary-id">{cp.checkpoint_id}</span><span className="integrity-mark" title="Committed manifest record"><Icon name="check"/></span></td><td><span className="mono subtle-id">{cp.run_id}</span><span className="table-subtext">{cp.branch_id}</span></td><td><span className="step-value">{cp.step}</span></td><td><span className="reason-pill">{cp.reason || "Checkpoint"}</span></td><td className="time-cell">{dateTime(cp.created_at)}</td><td><button className="row-action" aria-label={`Select ${cp.checkpoint_id}`} onClick={(event) => { event.stopPropagation(); setSelected(cp); setInspection(null); }}><Icon name="arrow"/></button></td></tr>) : <tr><td colSpan={6}><div className="table-empty"><span className="empty-icon"><Icon name="checkpoints"/></span><strong>{search ? "No matching checkpoints" : "No checkpoints yet"}</strong><span>{search ? "Try another checkpoint, run, or branch identifier." : "Committed checkpoint records will appear here when the runtime saves its first boundary."}</span></div></td></tr>}</tbody></table></div><div className="table-footer"><span>Showing up to 20 of {filteredCheckpoints.length} records</span><span>Records are loaded from this machine</span></div></section>
        </div>

        <div className="content-grid">
          <div className="section-anchor" id="recovery"><div className="section-heading"><div><div className="eyebrow">SAFETY REVIEW</div><h2>Recovery center</h2></div><span className="section-meta">Inspection does not resume an agent</span></div>
            <section className="panel recovery-panel"><div className="recovery-intro"><span className="recovery-symbol"><Icon name="recovery"/></span><div><strong>Inspect a committed boundary</strong><span>Verify checkpoint integrity, compare current workspace files, and surface unresolved effects.</span></div></div>{selected ? <div className="selected-checkpoint"><span className="selected-label">Selected checkpoint</span><strong className="mono">{selected.checkpoint_id}</strong><span>Run {selected.run_id} <b>·</b> branch {selected.branch_id} <b>·</b> step {selected.step}</span></div> : <div className="select-hint"><Icon name="checkpoints"/>Select a checkpoint from the table to begin a safety inspection.</div>}
              {inspection && <div className={`inspection-result ${inspection.ready ? "result-ready" : "result-review"}`} role="status"><div className="result-heading"><span className="result-icon"><Icon name={inspection.ready ? "check" : "warning"}/></span><div><strong>{inspection.ready ? "Ready for review" : "Manual review required"}</strong><span>{inspection.integrity_verified ? "Checkpoint content verified" : "Checkpoint integrity could not be verified"}</span></div></div><div className="result-stats"><span><b>{inspection.workspace_drift.length}</b> workspace differences</span><span><b>{inspection.unresolved_effects.length}</b> unresolved effects</span></div>{inspection.workspace_drift.length > 0 && <ul className="drift-list">{inspection.workspace_drift.slice(0, 5).map((item) => <li key={item} className="mono">{item}</li>)}</ul>}</div>}
              <div className="recovery-actions"><button className="button button-primary" disabled={!selected || inspectBusy} onClick={() => void inspectCheckpoint()}>{inspectBusy ? "Inspecting…" : "Inspect recovery safety"}<Icon name="arrow"/></button><div className="fork-control"><label htmlFor="branch-name">Branch from checkpoint</label><div><input id="branch-name" value={forkName} onChange={(event) => setForkName(event.target.value)} maxLength={48}/><button className="button button-secondary" disabled={!selected || !forkName.trim()} onClick={() => void forkCheckpoint()}><Icon name="branch"/>Fork</button></div></div></div>
            </section>
          </div>
          <div className="section-anchor" id="effects"><div className="section-heading"><div><div className="eyebrow">EXTERNAL ACTIONS</div><h2>Effect ledger</h2></div><span className="section-meta">History is preserved across branches</span></div><section className="panel effects-panel">{data?.effects.length ? [...data.effects].reverse().slice(0, 7).map((item) => <button className="effect-row" key={item.operation_id} onClick={() => void showEffect(item)}><span className={`effect-state ${unresolvedStates.has(item.state) ? "state-warn" : "state-good"}`}/><span className="effect-copy"><strong>{item.operation}<small>{item.provider}</small></strong><span className="effect-meta"><span>{item.operation_id}</span><span>{item.attempt_count} attempts</span></span></span><span className={`status-pill ${unresolvedStates.has(item.state) ? "pill-warn" : "pill-good"}`}>{item.state.replaceAll("_", " ")}</span></button>) : <div className="inline-empty"><span className="empty-icon"><Icon name="effects"/></span><strong>No external effects recorded</strong><span>Effect operations will appear when the SDK routes an action through its ledger.</span></div>}{effect && <div className="effect-detail"><div className="effect-detail-head"><div><div className="eyebrow">OPERATION DETAIL</div><strong className="mono">{effect.operation_id}</strong></div><button className="icon-button" aria-label="Close effect detail" onClick={() => { setEffect(null); setEffectHistory(null); }}><Icon name="close"/></button></div><div className="effect-detail-grid"><span>Operation<strong>{effect.operation}</strong></span><span>Provider<strong>{effect.provider}</strong></span><span>Run / branch<strong>{effect.run_id} / {effect.branch_id}</strong></span><span>Current state<strong>{effect.state}</strong></span></div><h3>State transition evidence</h3><pre>{effectHistory ? JSON.stringify(effectHistory, null, 2) : "Loading effect history…"}</pre>{unresolvedStates.has(effect.state) && <p className="caution-copy">Uncertain effects need reconciliation or an auditable human resolution. Rewind will not redispatch this operation.</p>}</div>}</section></div>
        </div>

        <div className="section-anchor" id="costs"><div className="section-heading"><div><div className="eyebrow">RESOURCE ACCOUNTING</div><h2>Recorded usage</h2></div><span className="section-meta">Unknown amounts remain unknown</span></div><section className="panel cost-panel"><div className="usage-total"><span className="usage-icon"><Icon name="costs"/></span><span><small>Total recorded tokens</small><strong>{loading ? "—" : totalTokens.toLocaleString()}</strong></span><span className="usage-divider"/><span className="usage-breakdown"><small>Input</small><strong>{inputTokens.toLocaleString()}</strong></span><span className="usage-breakdown"><small>Output</small><strong>{outputTokens.toLocaleString()}</strong></span></div><div className="cost-records">{data?.costs.length ? [...data.costs].reverse().slice(0, 5).map((item, index) => <div className="cost-row" key={`${item.run_id}-${item.branch_id}-${item.step}-${index}`}><div className="cost-main"><strong>{item.model ?? "Model not specified"}</strong><span>{item.run_id} / {item.branch_id} · step {item.step}</span></div><div className="cost-amounts"><span>Estimated <b>{money(item.estimated_cost, item.currency)}</b></span><span>Actual <b>{money(item.actual_cost, item.currency)}</b></span></div><span className="cost-date">{dateTime(item.created_at)}</span></div>) : <div className="inline-empty cost-empty"><span className="empty-icon"><Icon name="database"/></span><strong>No usage records yet</strong><span>Token totals and costs appear when the SDK records provider usage. No pricing is inferred.</span></div>}</div></section></div>

        <footer className="footer"><span>Rewind local control plane <b>·</b> Data comes from the active SQLite store</span><span>Recovery inspection is read-only</span></footer>
      </div>
    </main>
    {message && <div className="toast" role="status">{message}</div>}
  </div>;
}

function Metric({ label, value, note, icon, tone }: { label: string; value: string; note: string; icon: React.ComponentProps<typeof Icon>["name"]; tone: string }) {
  return <section className="metric-card"><div className="metric-top"><span>{label}</span><span className={`metric-icon tone-${tone}`}><Icon name={icon}/></span></div><strong className="metric-value">{value}</strong><span className="metric-note"><span className="metric-dot"/>{note}</span></section>;
}

function Timeline({ groups, onSelect }: { groups: { branch: string; items: Checkpoint[] }[]; onSelect: (checkpoint: Checkpoint) => void }) {
  if (groups.length === 0) return <div className="timeline-empty"><div className="timeline-empty-grid"/><span className="empty-icon"><Icon name="clock"/></span><strong>No execution timeline yet</strong><span>The chart will show checkpoint steps after the first run is recorded.</span></div>;
  const width = 1000; const height = 230; const all = groups.flatMap((group) => group.items); const maxStep = Math.max(1, ...all.map((item) => item.step));
  return (
    <div className="timeline-chart-wrap">
      <div className="timeline-y-axis"><span>{maxStep}</span><span>{Math.round(maxStep / 2)}</span><span>0</span></div>
      <div className="timeline-chart">
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Checkpoint step progression across branches" preserveAspectRatio="none">
          <defs><pattern id="timeline-grid" width="100" height="57.5" patternUnits="userSpaceOnUse"><path d="M 100 0 L 0 0 0 57.5" fill="none" className="grid-stroke" strokeWidth="1" strokeDasharray="3 5"/></pattern></defs>
          <rect width={width} height={height} fill="url(#timeline-grid)"/>
          {groups.map((group, groupIndex) => {
            const color = `var(--chart-${groupIndex % 4})`;
            const coords = group.items.map((item, index) => ({
              item,
              x: group.items.length === 1 ? 500 : 26 + (index * (width - 52)) / (group.items.length - 1),
              y: height - 18 - (item.step / maxStep) * (height - 42),
            }));
            return (
              <g key={group.branch}>
                <polyline points={coords.map(({ x, y }) => `${x},${y}`).join(" ")} fill="none" stroke={color} strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" opacity=".85"/>
                {coords.map(({ item, x, y }) => (
                  <g key={item.checkpoint_id} className="chart-point" role="button" tabIndex={0} aria-label={`${item.checkpoint_id}, step ${item.step}, branch ${group.branch}`} onClick={() => onSelect(item)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelect(item); } }}>
                    <circle cx={x} cy={y} r="11" className="point-hit"/><circle cx={x} cy={y} r="5" fill={color} className="point-dot"/><circle cx={x} cy={y} r="2" className="point-core"/>
                  </g>
                ))}
              </g>
            );
          })}
        </svg>
        <div className="timeline-x-axis"><span>Earlier boundaries</span><span>Checkpoint sequence</span><span>Recent</span></div>
      </div>
      <div className="timeline-legend">{groups.map((group, index) => <span key={group.branch}><i style={{ background: `var(--chart-${index % 4})` }}/>{group.branch}<small>{group.items.length} checkpoints</small></span>)}</div>
    </div>
  );
}
