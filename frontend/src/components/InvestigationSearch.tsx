import { useEffect, useState } from "react";
import { AGENT_LABELS, api, type AgentType, type SearchParams } from "../api";
import { useAsync } from "../useAsync";
import { useShell } from "./AppShell";
import { InvestigationsTable, STATUS_LABELS } from "./InvestigationsTable";

const PAGE = 50;

/** Filters, search and paging over every investigation; only the table box scrolls. */
export function InvestigationSearch({
  initial = {},
  showProject = true,
  lockProject,
  short = false,
}: {
  initial?: SearchParams;
  showProject?: boolean;
  lockProject?: string;
  /** Fewer columns, and no filters for agent and root cause: everywhere but on a project's page. */
  short?: boolean;
}) {
  const { projects, investigations, reloadInvestigations } = useShell();
  const [f, setF] = useState<SearchParams>({ ...initial, project: lockProject ?? initial.project });
  const [q, setQ] = useState(initial.q ?? "");
  const [offset, setOffset] = useState(0);

  // Search as you type, a moment after the last key.
  useEffect(() => {
    const t = window.setTimeout(() => {
      setF((p) => ({ ...p, q }));
      setOffset(0);
    }, 300);
    return () => window.clearTimeout(t);
  }, [q]);

  // Follow the shell's list, which reloads when runs start or finish.
  const result = useAsync(
    () => api.search({ ...f, limit: PAGE, offset }),
    [JSON.stringify(f), offset, investigations.data],
  );
  const set = (patch: SearchParams) => {
    setF((p) => ({ ...p, ...patch }));
    setOffset(0);
  };
  const total = result.data?.total ?? 0;
  const filtered = Boolean(
    f.q || (!lockProject && f.project) || f.agent || f.status || f.label || f.started_by || f.days,
  );

  return (
    <>
      <div className="filters" role="search">
        <input
          className="fsearch"
          type="search"
          aria-label="Search investigations"
          placeholder="Search ticket, title, root cause, description, name…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        {!lockProject && (
          <select aria-label="Project" value={f.project ?? ""} onChange={(e) => set({ project: e.target.value })}>
            <option value="">All projects</option>
            {(projects.data ?? []).map((p) => (
              <option key={p.key} value={p.key}>
                {p.name}
              </option>
            ))}
          </select>
        )}
        {!short && (
          <select
            aria-label="Agent"
            value={f.agent ?? ""}
            onChange={(e) => set({ agent: e.target.value as AgentType | "" })}
          >
            <option value="">Any agent</option>
            {(Object.keys(AGENT_LABELS) as AgentType[]).map((a) => (
              <option key={a} value={a}>
                {AGENT_LABELS[a]}
              </option>
            ))}
          </select>
        )}
        <select aria-label="Status" value={f.status ?? ""} onChange={(e) => set({ status: e.target.value })}>
          <option value="">Any status</option>
          <option value="active">Active</option>
          {Object.entries(STATUS_LABELS).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        {!short && (
          <select
            aria-label="Root cause"
            value={f.label ?? ""}
            onChange={(e) => set({ label: e.target.value as SearchParams["label"] })}
          >
            <option value="">Any root cause</option>
            <option value="confirmed">Confirmed</option>
            <option value="hypothesis">Hypothesis</option>
            <option value="none">No report yet</option>
          </select>
        )}
        <select
          aria-label="Started"
          value={f.days ?? ""}
          onChange={(e) => set({ days: e.target.value ? Number(e.target.value) : null })}
        >
          <option value="">Any time</option>
          <option value="1">Last 24 hours</option>
          <option value="7">Last 7 days</option>
          <option value="30">Last 30 days</option>
          <option value="90">Last 90 days</option>
        </select>
        <input
          className="fwho"
          aria-label="Started by"
          placeholder="Started by"
          value={f.started_by ?? ""}
          onChange={(e) => set({ started_by: e.target.value })}
        />
        {filtered && (
          <button
            className="elk"
            onClick={() => {
              setQ("");
              setF({ project: lockProject });
              setOffset(0);
            }}
          >
            Clear filters
          </button>
        )}
      </div>
      {result.error && <div className="notice">{result.error}</div>}
      <InvestigationsTable
        items={result.data?.items ?? []}
        showProject={showProject}
        short={short}
        onDeleted={() => {
          result.reload();
          reloadInvestigations();
        }}
        empty={
          result.loading && !result.data
            ? "Loading…"
            : filtered
              ? "No investigation matches these filters."
              : "No investigations yet. Start one with New investigation."
        }
      />
      {total > PAGE && (
        <div className="pager">
          <span className="muted">
            {offset + 1}–{Math.min(offset + PAGE, total)} of {total}
          </span>
          <button className="ebtn sm" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
            Newer
          </button>
          <button
            className="ebtn sm"
            disabled={offset + PAGE >= total}
            onClick={() => setOffset(offset + PAGE)}
          >
            Older
          </button>
        </div>
      )}
    </>
  );
}
