import { Fragment, useEffect, useState, type ReactNode } from "react";
import {
  api,
  EVENT_LABEL_TEXT,
  type FaultTreeAnalysis,
  type FaultTreeData,
  type FlowStage,
  type FtStage,
  type ReportBrief,
  type WorkspaceEntry,
  type WorkspaceFile,
} from "../api";
import { fmtBytes, fmtWhen } from "../format";
import type { Feed, PlanItem } from "../trace";
import { useAsync } from "../useAsync";
import { logPage } from "../logPlace";
import { CodeTab } from "./CodeTab";
import { GoodRunTab } from "./GoodRun";
import { LabelChip } from "./LabelChip";
import { LogLink, LogText } from "./LogLink";
import { Md } from "./Md";
import { Stages } from "./Stages";

export type PanelTab = "plan" | "code" | "tree" | "good" | "notes" | "files" | "cost";

const TABS: [PanelTab, string][] = [
  ["plan", "Plan"],
  ["code", "Code"],
  ["tree", "Fault tree"],
  ["good", "Good run"],
  ["notes", "Notes"],
  ["files", "Files"],
  ["cost", "Cost"],
];

/** The right-hand panel of an investigation: plan, notes, files and cost, all live. */
export function RunPanels({
  id,
  feed,
  tab: chosen,
  setTab,
  notesVersion,
  usageVersion,
  openFile,
  setOpenFile,
  fta = false,
  stages = [],
  report,
  treeVersion = 0,
  filesVersion = 0,
  filesTop,
  hidden = false,
}: {
  id: string;
  feed: Feed;
  tab: PanelTab;
  setTab: (t: PanelTab) => void;
  notesVersion: number;
  usageVersion: number;
  openFile: string | null;
  setOpenFile: (p: string | null) => void;
  /** It has a fault tree: show its tab. */
  fta?: boolean;
  /** Of the one flow; none for the older agents. */
  stages?: FlowStage[];
  /** The latest one. */
  report?: ReportBrief;
  treeVersion?: number;
  /** Counts up when the agent's folder got new files. */
  filesVersion?: number;
  /** What stands above the list of files. */
  filesTop?: ReactNode;
  /** Hidden by the button in the header; what is open in it stays. */
  hidden?: boolean;
}) {
  const there: Partial<Record<PanelTab, boolean>> = {
    code: (feed.source !== null && !feed.source.off) || feed.code.some((c) => c.what === "read"),
    tree: fta,
    good: feed.compared.length > 0,
  };
  const tabs = TABS.filter(([key]) => there[key] ?? true);
  const tab = there[chosen] === false ? "plan" : chosen;
  const found = feed.compared.reduce((n, c) => n + (c.first ? 1 : 0) + c.follows.length + c.set_aside.length, 0);
  const planned = feed.planRows.filter((p): p is PlanItem => "status" in p && p.status !== "dropped");
  return (
    <section className="ecard runp" id="side-panel" aria-label="Plan, notes, files and cost" hidden={hidden}>
      <div className={`runp-tabs${tabs.length > 5 ? " many" : ""}`} role="tablist">
        {tabs.map(([key, label]) => (
          <button
            key={key}
            role="tab"
            aria-selected={tab === key}
            className={`runp-tab${tab === key ? " on" : ""}`}
            onClick={() => setTab(key)}
          >
            {label}
            {key === "plan" && planned.length > 0 && (
              <span className="runp-n">
                {planned.filter((p) => p.status === "completed").length}/{planned.length}
              </span>
            )}
            {key === "good" && found > 0 && <span className="runp-n">{found}</span>}
          </button>
        ))}
      </div>
      <div className="runp-body" role="tabpanel">
        {tab === "plan" && <PlanTab rows={feed.planRows} stages={stages} />}
        {tab === "code" && <CodeTab id={id} feed={feed} report={report} />}
        {tab === "tree" && fta && <TreeTab id={id} version={treeVersion} setOpenFile={setOpenFile} setTab={setTab} />}
        {tab === "good" && <GoodRunTab id={id} compared={feed.compared} />}
        {tab === "notes" && <NotesTab id={id} version={notesVersion} />}
        {tab === "files" && (
          <FilesTab id={id} openFile={openFile} setOpenFile={setOpenFile} version={filesVersion} top={filesTop} />
        )}
        {tab === "cost" && <CostTab id={id} version={usageVersion} />}
      </div>
    </section>
  );
}

/** How an item of the plan is marked, and what a screen reader says. */
const PLAN_MARK: Record<string, [string, string]> = {
  completed: ["✓", "done"],
  in_progress: ["●", "in progress"],
  dropped: ["–", "dropped"],
};

function PlanTab({ rows, stages }: { rows: Feed["planRows"]; stages: FlowStage[] }) {
  const left = stages.filter((s) => !s.runs);
  return (
    <>
      <PlanRows rows={rows} />
      {stages.length > 0 && (
        <details className="stg-d" open={!rows.length}>
          <summary>
            Stages <span className="muted">{stages.length - left.length} of {stages.length} run, from the files there are</span>
          </summary>
          <Stages stages={stages} />
          {left.length > 0 && <p className="muted">Add the files later, and LUMINA does the stages that are left out.</p>}
        </details>
      )}
    </>
  );
}

function PlanRows({ rows }: { rows: Feed["planRows"] }) {
  if (!rows.length) return <p className="muted">The agent hasn't written a plan yet.</p>;
  return (
    <ol className="plan">
      {rows.map((p, i) => {
        if ("note" in p) {
          return (
            <li key={i}>
              <span className="rd-new">{p.note}</span>
            </li>
          );
        }
        const [mark, says] = PLAN_MARK[p.status] ?? ["○", "not started"];
        return (
          <li key={i} className={`plan-${p.status}`}>
            <span className="plan-mark" aria-hidden="true">
              {mark}
            </span>
            <span>{p.content}</span>
            <span className="sr">{says}</span>
          </li>
        );
      })}
    </ol>
  );
}

const GATE: Record<string, string> = { or: "OR", and: "AND", pand: "PAND" };
const CUT: Record<string, string> = { confirmed: "Confirmed", suspect: "Suspect", eliminated: "Eliminated" };

/** The fault tree as it is now: LUMINA reloads it when the agent changes it. */
function TreeTab({
  id,
  version,
  setOpenFile,
  setTab,
}: {
  id: string;
  version: number;
  setOpenFile: (p: string | null) => void;
  setTab: (t: PanelTab) => void;
}) {
  const ft = useAsync(() => api.faultTree(id), [id, version]);
  const [open, setOpen] = useState<string | null>(null);
  if (ft.error) return <p className="error">{ft.error}</p>;
  if (!ft.data) return <p className="muted">Loading…</p>;
  const tree = ft.data.tree;
  const a = ft.data.analysis;
  if (!tree || !a || !tree.top) {
    return (
      <p className="muted">
        No fault tree yet. The agent starts it with the observed failure, then breaks it down into
        causes; it shows here as it grows.
      </p>
    );
  }
  const counts: Record<string, number> = {};
  for (const e of Object.values(tree.events)) counts[e.label] = (counts[e.label] ?? 0) + 1;
  const conflicts = tree.conflicts.filter((c) => c.open);
  return (
    <div className="ftp">
      <div className="ftp-sum">
        <span>
          <b>{Object.keys(tree.events).length}</b> events
        </span>
        {(["confirmed", "hypothesis", "ruled_out", "no_data", "open"] as const).map(
          (l) =>
            counts[l] ? (
              <span key={l} className={`ftp-c ${l}`}>
                {counts[l]} {EVENT_LABEL_TEXT[l].toLowerCase()}
              </span>
            ) : null,
        )}
        {conflicts.length > 0 && <span className="ftp-c conflict">{conflicts.length} open conflicts</span>}
        <button className="lk" onClick={() => { setOpenFile("/notes/fault-tree.json"); setTab("files"); }}>
          JSON
        </button>
      </div>
      {tree.stages.length > 0 && <TreePath investigation={id} tree={tree} />}
      <TreeOutline investigation={id} tree={tree} analysis={a} open={open} setOpen={setOpen} />
      {a.cut_sets.length > 0 && (
        <>
          <h3 className="ftp-h">Minimal cut sets</h3>
          <ul className="ftp-cuts">
            {a.cut_sets.slice(0, 30).map((c, n) => (
              <li key={n} className={c.status}>
                <span className="mono">MCS{n + 1}</span> {c.events.join(" + ")}
                {c.ordered && <span className="muted"> (in order)</span>}
                <span className={`ftp-cs ${c.status}`}>{CUT[c.status]}</span>
              </li>
            ))}
          </ul>
          {a.cut_sets.length > 30 && <p className="muted">… {a.cut_sets.length - 30} more</p>}
        </>
      )}
      {(a.errors.length > 0 || a.warnings.length > 0 || conflicts.length > 0) && (
        <>
          <h3 className="ftp-h">Before a report</h3>
          <ul className="ftp-todo">
            {a.errors.slice(0, 20).map((e, n) => (
              <li key={`e${n}`}>{e}</li>
            ))}
            {a.warnings.slice(0, 10).map((w, n) => (
              <li key={`w${n}`} className="muted">
                {w}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

const STEP: Record<FtStage["status"], string> = { healthy: "Works", diverged: "Went wrong", no_data: "No data" };

/** "2 of 3 lines in the logs, 3 of 3 in the good run" */
function seenText(s: FtStage): string {
  const said = (["found", "good"] as const).flatMap((side) => {
    const counts = (s.lines ?? []).map((l) => l[side]).filter((n) => n !== null);
    if (!counts.length) return [];
    return `${counts.filter((n) => n > 0).length} of ${counts.length} ${side === "found" ? "in the logs" : "in the good run"}`;
  });
  return said.length ? `Its lines: ${said.join(", ")}` : "";
}

/** The expected path. A click on a step shows the lines that it should print, and who has them. */
function TreePath({ investigation, tree }: { investigation: string; tree: FaultTreeData }) {
  const [open, setOpen] = useState<string | null>(null);
  const step = tree.stages.find((s) => s.id === open);
  const refs = [...(step?.refs ?? []), ...(step?.good_refs ?? [])];
  return (
    <>
      <div className="ftp-path" role="group" aria-label="Expected path">
        {tree.stages.map((s) => (
          <button
            key={s.id}
            type="button"
            className={`ftp-st ${s.status}`}
            aria-expanded={open === s.id}
            title={[`${s.component}.${s.function}: ${STEP[s.status].toLowerCase()}`, seenText(s)].filter(Boolean).join(". ")}
            onClick={() => setOpen(open === s.id ? null : s.id)}
          >
            <b className="mono">{s.id}</b> {s.component}
            {tree.fence?.last_healthy === s.id && <span className="ftp-fence" aria-label="failure fence"> ┃</span>}
          </button>
        ))}
      </div>
      {step && (
        <div className="ftp-detail">
          <div>
            <b>{STEP[step.status]}</b> <span className="mono">{step.function}</span>
          </div>
          {step.note && <p>{step.note}</p>}
          {!!step.lines?.length && (
            <table className="ftp-lines">
              <thead>
                <tr>
                  <th scope="col">Should print</th>
                  <th scope="col">In the logs</th>
                  <th scope="col">Good run</th>
                </tr>
              </thead>
              <tbody>
                {step.lines.map((l, n) => (
                  <tr key={n}>
                    <td className="mono">{l.text}</td>
                    <td title={l.when || undefined}>{l.found ?? "–"}</td>
                    <td>{l.good ?? "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {refs.length > 0 && (
            <div className="mono ftp-refs">
              {refs.map((r, n) => (
                <Fragment key={r}>
                  {n > 0 && " · "}
                  <LogLink id={investigation} at={r} />
                </Fragment>
              ))}
            </div>
          )}
        </div>
      )}
    </>
  );
}

function TreeOutline({
  investigation,
  tree,
  analysis,
  open,
  setOpen,
}: {
  investigation: string;
  tree: FaultTreeData;
  analysis: FaultTreeAnalysis;
  open: string | null;
  setOpen: (id: string | null) => void;
}) {
  const suspect = new Set(analysis.suspect_path);
  const rows: { id: string; depth: number }[] = [];
  const walk = (eid: string, depth: number, seen: Set<string>) => {
    if (!tree.events[eid] || seen.has(eid)) return;
    rows.push({ id: eid, depth });
    const next = new Set(seen).add(eid);
    for (const c of tree.events[eid].children) walk(c, depth + 1, next);
  };
  if (tree.top) walk(tree.top, 0, new Set());
  return (
    <ul className="ftp-tree" aria-label="Fault tree">
      {rows.map(({ id, depth }) => {
        const e = tree.events[id];
        const derived = analysis.derived[id];
        return (
          <li key={id} style={{ paddingLeft: depth * 16 }} className={suspect.has(id) ? "sp" : ""}>
            <button className="ftp-row" aria-expanded={open === id} onClick={() => setOpen(open === id ? null : id)}>
              <span className="mono ftp-id">{id}</span>
              {e.gate && <span className="ftp-gate">{GATE[e.gate]}</span>}
              {e.kind === "undeveloped" && <span className="ftp-gate">◇</span>}
              <span className={`ftp-t${e.label === "ruled_out" ? " ro" : ""}`} title={e.title}>
                {e.title}
              </span>
              <LabelChip label={e.label} />
            </button>
            {open === id && (
              <div className="ftp-detail">
                <div className="muted">
                  {e.kind}
                  {e.category && ` · ${e.category.replace("_", " ")}`}
                  {e.stage && ` · ${e.stage}`}
                  {e.label !== "open" && ` · from ${e.source.replace("_", " ")}`}
                  {derived && derived !== e.label && ` · its causes say ${EVENT_LABEL_TEXT[derived]}`}
                </div>
                {e.description && <p>{e.description}</p>}
                {e.reasoning && <p>{e.reasoning}</p>}
                {e.would_decide && (
                  <p>
                    <b>Would decide it:</b> {e.would_decide}
                  </p>
                )}
                {e.refs.length > 0 && (
                  <div className="mono ftp-refs">
                    {e.refs.map((r, n) => (
                      <Fragment key={r}>
                        {n > 0 && " · "}
                        <LogLink id={investigation} at={r} />
                      </Fragment>
                    ))}
                  </div>
                )}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function NotesTab({ id, version }: { id: string; version: number }) {
  const notes = useAsync(() => api.notes(id), [id, version]);
  if (notes.error) return <p className="error">{notes.error}</p>;
  if (!notes.data) return <p className="muted">Loading…</p>;
  if (!notes.data.length) {
    return <p className="muted">No notes yet. The agent keeps its findings here as it works.</p>;
  }
  return (
    <div className="notes">
      {notes.data.map((n) => (
        <article key={n.path} className="note">
          <h3 className="mono">{n.path}</h3>
          {n.path.endsWith(".md") ? <Md text={n.content} log={id} /> : <pre><LogText id={id} text={n.content} /></pre>}
          {n.truncated && <p className="muted">Shortened; open it under Files for all of it.</p>}
        </article>
      ))}
    </div>
  );
}

function FilesTab({
  id,
  openFile,
  setOpenFile,
  version,
  top,
}: {
  id: string;
  openFile: string | null;
  setOpenFile: (p: string | null) => void;
  version: number;
  top?: ReactNode;
}) {
  const [dir, setDir] = useState("/");
  const listing = useAsync(() => api.workspace(id, dir), [id, dir, version]);
  const [file, setFile] = useState<WorkspaceFile | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!openFile) {
      setFile(null);
      return;
    }
    setError(null);
    setFile(null);
    let live = true; // someone may open another file before this one is there
    api.workspaceFile(id, openFile).then(
      (f) => live && setFile(f),
      (e: Error) => live && setError(e.message),
    );
    return () => {
      live = false;
    };
  }, [id, openFile]);

  if (openFile) {
    return (
      <div className="fview">
        <div className="fview-h">
          <button className="ebtn" onClick={() => setOpenFile(null)}>
            Back
          </button>
          <span className="mono">{openFile}</span>
          {file && (
            <a href={logPage(id, openFile)} target="_blank" rel="noopener" title="All lines, with line numbers and a search">
              Open in a tab
            </a>
          )}
          <a href={api.workspaceDownloadUrl(id, openFile)}>Download</a>
        </div>
        {error && <p className="error">{error}</p>}
        {!file && !error && <p className="muted">Loading…</p>}
        {file && (
          <>
            {file.truncated && (
              <p className="muted">Showing the first 2 MB of {fmtBytes(file.size)}. Open it in a tab for all of it.</p>
            )}
            <pre className="fview-body">{file.content}</pre>
          </>
        )}
      </div>
    );
  }
  const parts = dir.split("/").filter(Boolean);
  return (
    <div className="files">
      {top}
      <nav className="crumbs" aria-label="Folder">
        <button className="lkr" onClick={() => setDir("/")}>
          investigation
        </button>
        {parts.map((p, i) => (
          <span key={i}>
            {" / "}
            <button className="lkr" onClick={() => setDir("/" + parts.slice(0, i + 1).join("/"))}>
              {p}
            </button>
          </span>
        ))}
      </nav>
      {listing.error && <p className="error">{listing.error}</p>}
      <ul className="flist2">
        {(listing.data ?? []).map((e: WorkspaceEntry) => (
          <li key={e.path}>
            <button
              className="frow"
              onClick={() => (e.type === "dir" ? setDir(e.path) : setOpenFile(e.path))}
            >
              <span aria-hidden="true">{e.type === "dir" ? "📁" : "📄"}</span>
              <span className="mono nm" title={e.name}>
                {e.name}
              </span>
              <span className="muted">{e.type === "dir" ? "" : fmtBytes(e.size)}</span>
              <span className="muted">{fmtWhen(e.modified)}</span>
            </button>
          </li>
        ))}
        {listing.data?.length === 0 && <li className="muted">Empty.</li>}
      </ul>
      {dir === "/" && (
        <p className="muted" style={{ fontSize: 12.5 }}>
          inputs: the files the agent reads · notes: its notes · history: the full result of every
          tool call.
        </p>
      )}
    </div>
  );
}

export const money = (n: number) =>
  n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: n < 1 ? 4 : 2 });
const tok = (n: number) => n.toLocaleString("en-US");

function CostTab({ id, version }: { id: string; version: number }) {
  const usage = useAsync(() => api.usage(id), [id, version]);
  if (usage.error) return <p className="error">{usage.error}</p>;
  const u = usage.data;
  if (!u) return <p className="muted">Loading…</p>;
  if (!u.total.calls) return <p className="muted">No model calls yet.</p>;
  const rows = (title: string, list: typeof u.turns) => (
    <table className="et cost-t">
      <thead>
        <tr>
          <th scope="col">{title}</th>
          <th scope="col" className="num">
            Calls
          </th>
          <th scope="col" className="num">
            In
          </th>
          <th scope="col" className="num">
            Out
          </th>
          <th scope="col" className="num">
            Cost
          </th>
        </tr>
      </thead>
      <tbody>
        {list.map((r) => (
          <tr key={r.key}>
            <th scope="row">{r.key}</th>
            <td className="num mono">{r.calls}</td>
            <td className="num mono">{tok(r.input_tokens)}</td>
            <td className="num mono">{tok(r.output_tokens)}</td>
            <td className="num mono">
              {money(r.cost)}
              {r.cost_missing && " *"}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
  const t = u.total;
  return (
    <div className="cost">
      <div className="cost-tiles">
        <div>
          <span className="muted">Cost</span>
          <strong className="mono">{money(t.cost)}</strong>
        </div>
        <div>
          <span className="muted">Tokens in</span>
          <strong className="mono">{tok(t.input_tokens)}</strong>
          <small className="muted">{tok(t.cached_tokens)} cached</small>
        </div>
        <div>
          <span className="muted">Tokens out</span>
          <strong className="mono">{tok(t.output_tokens)}</strong>
          <small className="muted">{tok(t.reasoning_tokens)} reasoning</small>
        </div>
        <div>
          <span className="muted">Model calls</span>
          <strong className="mono">{t.calls}</strong>
        </div>
      </div>
      {rows("Turn", u.turns)}
      {rows("Model", u.models)}
      {u.agents.length > 1 && rows("Agent", u.agents)}
      {t.cost_missing && (
        <p className="muted" style={{ fontSize: 12.5 }}>
          * Some calls came back without a cost; they count as 0.
        </p>
      )}
    </div>
  );
}
