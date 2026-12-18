import { useEffect, useState } from "react";
import { api, type WorkspaceEntry, type WorkspaceFile } from "../api";
import { fmtBytes, fmtWhen } from "../format";
import type { Feed } from "../trace";
import { useAsync } from "../useAsync";
import { Md } from "./Md";

export type PanelTab = "plan" | "notes" | "files" | "cost";

const TABS: [PanelTab, string][] = [
  ["plan", "Plan"],
  ["notes", "Notes"],
  ["files", "Files"],
  ["cost", "Cost"],
];

/** The right-hand panel of an investigation: plan, notes, files and cost, all live. */
export function RunPanels({
  id,
  feed,
  tab,
  setTab,
  notesVersion,
  usageVersion,
  openFile,
  setOpenFile,
}: {
  id: string;
  feed: Feed;
  tab: PanelTab;
  setTab: (t: PanelTab) => void;
  notesVersion: number;
  usageVersion: number;
  openFile: string | null;
  setOpenFile: (p: string | null) => void;
}) {
  return (
    <section className="ecard runp" aria-label="Plan, notes, files and cost">
      <div className="runp-tabs" role="tablist">
        {TABS.map(([key, label]) => (
          <button
            key={key}
            role="tab"
            aria-selected={tab === key}
            className={`runp-tab${tab === key ? " on" : ""}`}
            onClick={() => setTab(key)}
          >
            {label}
            {key === "plan" && feed.plan.length > 0 && (
              <span className="runp-n">
                {feed.plan.filter((p) => p.status === "completed").length}/{feed.plan.length}
              </span>
            )}
          </button>
        ))}
      </div>
      <div className="runp-body" role="tabpanel">
        {tab === "plan" && <PlanTab plan={feed.plan} />}
        {tab === "notes" && <NotesTab id={id} version={notesVersion} />}
        {tab === "files" && <FilesTab id={id} openFile={openFile} setOpenFile={setOpenFile} />}
        {tab === "cost" && <CostTab id={id} version={usageVersion} />}
      </div>
    </section>
  );
}

function PlanTab({ plan }: { plan: Feed["plan"] }) {
  if (!plan.length) return <p className="muted">The agent hasn't written a plan yet.</p>;
  return (
    <ol className="plan">
      {plan.map((p, i) => (
        <li key={i} className={`plan-${p.status}`}>
          <span className="plan-mark" aria-hidden="true">
            {p.status === "completed" ? "✓" : p.status === "in_progress" ? "●" : "○"}
          </span>
          <span>{p.content}</span>
          <span className="sr">
            {p.status === "completed" ? "done" : p.status === "in_progress" ? "in progress" : "not started"}
          </span>
        </li>
      ))}
    </ol>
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
          {n.path.endsWith(".md") ? <Md text={n.content} /> : <pre>{n.content}</pre>}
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
}: {
  id: string;
  openFile: string | null;
  setOpenFile: (p: string | null) => void;
}) {
  const [dir, setDir] = useState("/");
  const listing = useAsync(() => api.workspace(id, dir), [id, dir]);
  const [file, setFile] = useState<WorkspaceFile | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!openFile) {
      setFile(null);
      return;
    }
    setError(null);
    api.workspaceFile(id, openFile).then(setFile, (e: Error) => setError(e.message));
  }, [id, openFile]);

  if (openFile) {
    return (
      <div className="fview">
        <div className="fview-h">
          <button className="ebtn" onClick={() => setOpenFile(null)}>
            Back
          </button>
          <span className="mono">{openFile}</span>
          <a href={api.workspaceDownloadUrl(id, openFile)}>Download</a>
        </div>
        {error && <p className="error">{error}</p>}
        {file && (
          <>
            {file.truncated && (
              <p className="muted">Showing the first 2 MB of {fmtBytes(file.size)}. Download for all of it.</p>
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
              <span className="mono nm">{e.name}</span>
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
      {t.cost_missing && (
        <p className="muted" style={{ fontSize: 12.5 }}>
          * The proxy didn't report a cost for some calls; they count as 0.
        </p>
      )}
    </div>
  );
}
