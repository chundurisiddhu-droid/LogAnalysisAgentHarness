// A project's code graph page (phase 5): its Graph Manager or the LUMINA Admin uploads a
// Graphify graph, reads the checks and the changes against the live version, edits the notes
// for the agent, makes a version live or rolls back. Only the LUMINA Admin deletes a version
// or makes one live after a failed check. When LUMINA Admin has switched it on, graphs also come in
// by themselves: components/GraphUpdates.tsx.

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import {
  api,
  graphApi,
  graphSignIn,
  type CheckResult,
  type DiffCount,
  type GraphAccess,
  type GraphPage as Page,
  type GraphVersion,
} from "../api";
import { Dialog } from "../components/Dialog";
import { Arrivals, UpdatesCard } from "../components/GraphUpdates";
import { Logo } from "../components/Logo";
import { NoRole } from "../components/NoRole";
import { fmtBytes, fmtCount, fmtDate, fmtDay, fmtWhen } from "../format";
import { useAdminToken, useCompany, useGraphToken, useUserName } from "../identity";
import { uploadGraph, type UploadProgress } from "../uploader";

const RESULT_TEXT: Record<CheckResult, string> = {
  pass: "Pass",
  warn: "Warning",
  fail: "Failed",
  info: "Info",
};
const RESULT_TAG: Record<CheckResult, string> = { pass: "ok", warn: "warn", fail: "fail", info: "old" };

function pct(done = 0, total = 0) {
  return total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
}

function StatusTag({ v, sending }: { v: GraphVersion; sending?: UploadProgress | null }) {
  switch (v.status) {
    case "receiving":
      return sending ? (
        <span className="tag warn">Uploading {pct(sending.sent, sending.size)}%</span>
      ) : (
        <span className="tag old">Upload not finished</span>
      );
    case "checking": {
      const p = v.progress;
      const share = p.total ? ` ${pct(p.done, p.total)}%` : "";
      return (
        <span className="tag warn">
          {p.stage ?? "Checking"}
          {share}
        </span>
      );
    }
    case "checked":
      return <span className="tag old">Checked</span>;
    case "live":
      return <span className="tag ok">Live</span>;
    case "retired":
      return <span className="tag old">Earlier</span>;
    case "failed":
      return <span className="tag fail">Couldn't be read</span>;
    case "deleted":
      return <span className="tag old">Deleted</span>;
  }
}

function ResultTag({ v }: { v: GraphVersion }) {
  if (!v.result) return <span className="muted">–</span>;
  const n = (r: CheckResult) => v.checks.filter((c) => c.result === r).length;
  if (v.result === "fail") return <span className="tag fail">{n("fail")} failed</span>;
  if (v.result === "warn")
    return (
      <span className="tag warn">
        {n("warn")} {n("warn") === 1 ? "warning" : "warnings"}
      </span>
    );
  return <span className="tag ok">All pass</span>;
}

/** Top bar of the graph page, in LUMINA Admin's look. */
const ROLE_TEXT: Record<GraphAccess["role"], string> = {
  lumina_admin: "LUMINA Admin",
  graph_manager: "Graph Manager",
  project_admin: "Project Admin",
};

function Frame({
  projectKey,
  access,
  onSignOut,
  children,
}: {
  projectKey: string;
  access: GraphAccess | null;
  onSignOut?: () => void;
  children: ReactNode;
}) {
  return (
    <div className="adm">
      <header className="adm-top">
        <div className="adm-top-in">
          {/* The LUMINA Admin comes here from LUMINA Admin, so the logo leads back there. */}
          <Link
            to={access?.role === "lumina_admin" ? "/admin" : `/projects/${projectKey}`}
            className="adm-brand"
          >
            <Logo size={30} />
            LUMINA <span>Code graph</span>
          </Link>
          <div className="adm-top-r">
            {access && (
              <span>
                Signed in as <strong>{ROLE_TEXT[access.role]}</strong> ({access.actor})
              </span>
            )}
            {access?.by_password && access.role !== "lumina_admin" && onSignOut && (
              <button onClick={onSignOut}>Sign out</button>
            )}
            {access?.role === "project_admin" && (
              <Link to={`/manage/${projectKey}`}>Agent setup</Link>
            )}
            {access?.role === "lumina_admin" && <Link to="/admin">LUMINA Admin</Link>}
            <Link to={`/projects/${projectKey}`}>Back to the project</Link>
          </div>
        </div>
      </header>
      {children}
    </div>
  );
}

function SignIn({ page, onDone }: { page: Page; onDone: () => void }) {
  const name = useUserName();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await graphApi.signIn(page.project_key, password);
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="adm-login">
      <header>
        <Link to="/" className="adm-brand">
          <Logo size={30} />
          LUMINA
        </Link>
        <Link to={`/projects/${page.project_key}`}>Back to the project</Link>
      </header>
      <div className="wrap">
        <form onSubmit={submit}>
          <Logo size={72} />
          <div>
            <h1>Code graph of {page.project_name}</h1>
            <p>Upload this project's Graphify graph, check it and make it live.</p>
          </div>
          {page.password_set ? (
            <>
              <label className="field">
                Graph Manager password
                <input
                  type="password"
                  autoFocus
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                />
              </label>
              {error && <div className="error">{error}</div>}
              <button className="go" type="submit" disabled={!password || busy}>
                Open the code graph
              </button>
              <p className="note">
                You sign in as <strong>{name}</strong>; uploads and changes are recorded under that
                name. A Graph Manager uploads graphs, reads the checks and makes a version live.
                Deleting a version, or using one whose checks failed, is for the LUMINA Admin. The
                Project Admin signs in on the <Link to={`/manage/${page.project_key}`}>agent setup
                page</Link>; that sign-in opens this page too.
              </p>
            </>
          ) : (
            <p className="note">
              This project has no Graph Manager password yet. The LUMINA Admin sets one in LUMINA
              Admin, under Projects, then {page.project_name}.
            </p>
          )}
          <p className="note">
            LUMINA Admin? <Link to="/admin">Sign in to LUMINA Admin</Link>, then open this page
            again.
          </p>
        </form>
      </div>
    </div>
  );
}

interface Sending {
  id: string;
  progress: UploadProgress;
}

function UploadDialog({
  page,
  resume,
  chunk,
  onSending,
  onDone,
  onClose,
}: {
  page: Page;
  /** A version whose upload stopped part way: pick the same file to continue. */
  resume: GraphVersion | null;
  chunk: number;
  onSending: (s: Sending | null) => void;
  onDone: (v: GraphVersion) => void;
  onClose: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [codeDate, setCodeDate] = useState(resume?.code_date ?? "");
  const [software, setSoftware] = useState(resume?.software_version ?? "");
  const [notes, setNotes] = useState(resume?.notes ?? "");
  const [autoLive, setAutoLive] = useState(resume?.make_live_if_pass ?? false);
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [error, setError] = useState<string | null>(null);
  const cancelled = useRef(false);
  const sending = progress !== null;

  const mismatch =
    resume && file && (file.name !== resume.filename || file.size !== resume.upload_size)
      ? `Pick the same file: ${resume.filename}, ${fmtBytes(resume.upload_size)}.`
      : null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!file || mismatch) return;
    setError(null);
    cancelled.current = false;
    try {
      const version =
        resume ??
        (await graphApi.create(page.project_key, {
          filename: file.name,
          size: file.size,
          code_date: codeDate,
          software_version: software.trim(),
          notes,
          make_live_if_pass: autoLive,
        }));
      const done = await uploadGraph(
        page.project_key,
        version,
        file,
        chunk,
        (p) => {
          setProgress(p);
          onSending({ id: version.id, progress: p });
        },
        () => cancelled.current,
      );
      onSending(null);
      onDone(done);
    } catch (err) {
      onSending(null);
      setProgress(null);
      setError(
        cancelled.current
          ? "Stopped. The part already sent stays: pick the same file later to continue."
          : (err as Error).message,
      );
    }
  }

  const title = resume ? `Continue the upload of v${resume.number}` : "Upload a new graph";
  return (
    <Dialog title={title} onClose={sending ? () => undefined : onClose}>
      <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <label className="field">
          Graph file
          <input
            type="file"
            accept=".zip,.json"
            disabled={sending}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
          <span className="hint">
            {resume
              ? `${fmtBytes(resume.received)} of ${fmtBytes(resume.upload_size)} arrived before it stopped.`
              : "The Graphify zip (LUMINA takes only graph.json from it) or graph.json itself, up to 5 GB."}
          </span>
        </label>
        {mismatch && <div className="error">{mismatch}</div>}
        <div className="row">
          <label className="field">
            Code date
            <input
              type="date"
              required
              value={codeDate}
              disabled={sending || !!resume}
              onChange={(e) => setCodeDate(e.target.value)}
            />
            <span className="hint">The day of the code the graph was built from</span>
          </label>
          <label className="field">
            Software version
            <input
              required
              maxLength={80}
              value={software}
              disabled={sending || !!resume}
              onChange={(e) => setSoftware(e.target.value)}
              placeholder="e.g. 24.12.1"
            />
            <span className="hint">The release the logs will come from</span>
          </label>
        </div>
        <label className="field">
          Notes for the agent <span className="hint">optional, added to the end of graph.md</span>
          <textarea
            rows={3}
            value={notes}
            disabled={sending || !!resume}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="e.g. Our own logging macro TCU_LOG(level, fmt, ...) prints with tag TCU."
          />
        </label>
        <label className="toggle">
          <input
            type="checkbox"
            checked={autoLive}
            disabled={sending || !!resume}
            onChange={(e) => setAutoLive(e.target.checked)}
          />
          Make it live if every check passes (otherwise you make it live after reading the checks)
        </label>
        {progress && (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <div className="gm-bar" aria-hidden="true">
              <div style={{ width: `${pct(progress.sent, progress.size)}%` }} />
            </div>
            <span className="hint" role="status">
              Sent {fmtBytes(progress.sent)} of {fmtBytes(progress.size)}. Keep this tab open; if
              the connection drops it continues where it stopped.
            </span>
          </div>
        )}
        {error && <div className="error">{error}</div>}
        <div className="dlg-actions">
          {sending ? (
            <button type="button" className="btn" onClick={() => (cancelled.current = true)}>
              Stop
            </button>
          ) : (
            <button type="button" className="btn" onClick={onClose}>
              Cancel
            </button>
          )}
          <button
            type="submit"
            className="btn pri"
            disabled={sending || !file || !!mismatch || !codeDate || !software.trim()}
          >
            {resume ? "Continue and check" : "Upload and check"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function LiveDialog({
  page,
  version,
  live,
  onDone,
  onClose,
}: {
  page: Page;
  version: GraphVersion;
  live: GraphVersion | undefined;
  onDone: () => void;
  onClose: () => void;
}) {
  const [read, setRead] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const flagged = version.checks.filter((c) => c.result === (version.result === "fail" ? "fail" : "warn"));
  const back = !!live && live.number > version.number;
  const updates = page.updates;
  const ask = !!updates && (back || !!updates.hold_at);
  const [hold, setHold] = useState(back);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await graphApi.makeLive(page.project_key, version.id, read, reason.trim(), ask ? hold : undefined);
      onDone();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  const ok =
    version.result === "fail" ? !!reason.trim() : version.result === "warn" ? read : true;
  return (
    <Dialog title={back ? `Roll back to v${version.number}?` : `Make v${version.number} live?`} onClose={onClose}>
      <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <p style={{ margin: 0, fontSize: 14, lineHeight: 1.55 }}>
          New investigations of {page.project_name} use <strong>{versionText(version)}</strong> from now on
          {live ? <>, instead of v{live.number}</> : null}. Investigations that have started keep the
          graph they started with. You can make another version live at any time.
        </p>
        {flagged.length > 0 && (
          <div className="gm-flagged">
            {flagged.map((c, i) => (
              <div key={i}>
                <span className={`tag ${RESULT_TAG[c.result]}`}>{RESULT_TEXT[c.result]}</span>{" "}
                <b>{c.name}</b>
                <p>{c.detail}</p>
              </div>
            ))}
          </div>
        )}
        {ask && (
          <fieldset className="gu-ask">
            <legend>And the graphs that come in by themselves?</legend>
            <label className={`choice${hold ? " on" : ""}`}>
              <input type="radio" name="hold" checked={hold} onChange={() => setHold(true)} />
              <span>
                Stay on v{version.number} until I change it
                <small>New graphs are kept and checked, but none goes live by itself</small>
              </span>
            </label>
            <label className={`choice${hold ? "" : " on"}`}>
              <input type="radio" name="hold" checked={!hold} onChange={() => setHold(false)} />
              <span>
                Take the next new graph
                <small>It goes live when every check passes</small>
              </span>
            </label>
          </fieldset>
        )}
        {version.result === "warn" && (
          <label className="toggle">
            <input type="checkbox" checked={read} onChange={(e) => setRead(e.target.checked)} />I
            have read the warnings
          </label>
        )}
        {version.result === "fail" && (
          <label className="field">
            Why make it live anyway?{" "}
            <span className="hint">Required. It goes into the audit log.</span>
            <textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
        )}
        {error && <div className="error">{error}</div>}
        <div className="dlg-actions">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn pri" disabled={busy || !ok}>
            {back ? "Roll back" : "Make live"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function DeleteDialog({
  page,
  version,
  onDone,
  onClose,
}: {
  page: Page;
  version: GraphVersion;
  onDone: () => void;
  onClose: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await graphApi.remove(page.project_key, version.id);
      onDone();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <Dialog title={`Delete v${version.number}?`} onClose={onClose}>
      <p style={{ margin: 0, fontSize: 14, lineHeight: 1.55 }}>
        Its graph, index and graph.md are removed from the server. This can't be undone.
        {version.investigations > 0 && (
          <>
            {" "}
            {version.investigations} {version.investigations === 1 ? "investigation uses" : "investigations use"}{" "}
            it: their next turns use the live graph instead, and their reports keep the code they
            cited.
          </>
        )}
      </p>
      {error && <div className="error">{error}</div>}
      <div className="dlg-actions">
        <button type="button" className="btn" onClick={onClose}>
          Cancel
        </button>
        <button type="button" className="btn danger" disabled={busy} onClick={remove}>
          Delete v{version.number}
        </button>
      </div>
    </Dialog>
  );
}

function Checks({ v }: { v: GraphVersion }) {
  const areas = useMemo(() => {
    const out = new Map<string, typeof v.checks>();
    for (const c of v.checks) out.set(c.area, [...(out.get(c.area) ?? []), c]);
    return [...out.entries()];
  }, [v]);
  if (v.status === "checking" || v.status === "receiving")
    return <p className="muted">The checks run once the whole file has arrived.</p>;
  if (!areas.length)
    return <p className="error">{v.error || "No checks were recorded."}</p>;
  return (
    <>
      {v.error && <p className="error">{v.error}</p>}
      {areas.map(([area, items]) => (
        <section key={area} className="gm-area">
          <h3>{area}</h3>
          {items.map((c, i) => (
            <div key={i} className="gm-check">
              <span>
                <span className={`tag ${RESULT_TAG[c.result]}`}>{RESULT_TEXT[c.result]}</span>
              </span>
              <div>
                <b>{c.name}</b>
                <p>{c.detail}</p>
              </div>
            </div>
          ))}
        </section>
      ))}
    </>
  );
}

const DIFF_ROWS: [keyof NonNullable<GraphVersion["diff"]>, string][] = [
  ["nodes", "Code nodes"],
  ["edges", "Links"],
  ["log_statements", "Log statements"],
  ["files", "Files"],
];

function Changes({ v }: { v: GraphVersion }) {
  const d = v.diff;
  if (!d)
    return (
      <p className="muted">
        {v.result
          ? "Nothing to compare with: no graph was live when this one was checked."
          : "Shown once the checks have run."}
      </p>
    );
  return (
    <>
      <p className="muted" style={{ margin: 0, fontSize: 13 }}>
        Compared with the graph that was live when this one was checked.
      </p>
      <table className="t">
        <thead>
          <tr>
            <th />
            <th className="num">Live then</th>
            <th className="num">This version</th>
            <th className="num">Added</th>
            <th className="num">Removed</th>
            <th className="num">Changed</th>
          </tr>
        </thead>
        <tbody>
          {DIFF_ROWS.map(([k, label]) => {
            const c = d[k] as DiffCount;
            return (
              <tr key={k}>
                <th scope="row">{label}</th>
                <td className="num">{fmtCount(c.before)}</td>
                <td className="num">{fmtCount(c.after)}</td>
                <td className="num">{fmtCount(c.added)}</td>
                <td className="num">{fmtCount(c.removed)}</td>
                <td className="num">{c.changed == null ? "" : fmtCount(c.changed)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <h3 className="gm-h3">
        Files that changed <span className="muted">{d.changed_files.length >= 200 ? "first 200" : d.changed_files.length}</span>
      </h3>
      {d.changed_files.length ? (
        <ul className="gm-files">
          {d.changed_files.map((f) => (
            <li key={`${f.change}${f.path}`}>
              <span className={`tag ${f.change === "added" ? "ok" : f.change === "removed" ? "fail" : "old"}`}>
                {f.change}
              </span>
              <span className="mono">{f.path}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">No file changed.</p>
      )}
    </>
  );
}

function GraphMap({ page, v }: { page: Page; v: GraphVersion }) {
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const ready = ["checked", "live", "retired"].includes(v.status);
  useEffect(() => {
    setText(null);
    setError(null);
    if (!ready) return;
    graphApi.graphMd(page.project_key, v.id).then(setText, (e: Error) => setError(e.message));
  }, [page.project_key, v.id, v.notes, ready]);
  if (!ready) return <p className="muted">graph.md is written after the checks.</p>;
  if (error) return <p className="error">{error}</p>;
  if (text === null) return <p className="muted">Loading…</p>;
  return (
    <>
      <p className="muted" style={{ margin: 0, fontSize: 13 }}>
        The map the agent reads first in every investigation that uses this version.
      </p>
      <pre className="gm-pre">{text}</pre>
    </>
  );
}

function Notes({ page, v, onSaved }: { page: Page; v: GraphVersion; onSaved: () => void }) {
  const [notes, setNotes] = useState(v.notes);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setNotes(v.notes), [v.id, v.notes]);
  const editable = ["checked", "live", "retired", "failed"].includes(v.status);

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      await graphApi.setNotes(page.project_key, v.id, notes);
      setMsg({ ok: true, text: "Saved. graph.md now ends with these notes." });
      onSaved();
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="gm-notes" onSubmit={save}>
      <label className="field">
        Notes for the agent
        <span className="hint">
          What the agent should know about this code: custom logging macros, folders to ignore,
          names that mean something. Shown at the end of graph.md.
        </span>
        <textarea rows={10} value={notes} disabled={!editable} onChange={(e) => setNotes(e.target.value)} />
      </label>
      {msg && <div className={msg.ok ? "tag ok" : "error"} style={{ alignSelf: "flex-start" }}>{msg.text}</div>}
      <div className="dlg-actions">
        <button className="btn pri" type="submit" disabled={!editable || busy || notes === v.notes}>
          Save notes
        </button>
      </div>
    </form>
  );
}

type Tab = "checks" | "changes" | "map" | "notes";
const TABS: [Tab, string][] = [
  ["checks", "Checks"],
  ["changes", "Changes"],
  ["map", "graph.md"],
  ["notes", "Notes"],
];

/** A graph that came in by itself may not say which software it is from. */
function software(v: GraphVersion) {
  return v.software_version ? ` · software ${v.software_version}` : "";
}

const byItself = (v: GraphVersion) => v.uploaded_role === "system";

/** "v2 · code date 12 Dec 2026 · software 24.12.1 · commit 49e4eb8" */
function versionText(v: GraphVersion) {
  const commit = v.built_at_commit ? ` · commit ${v.built_at_commit.slice(0, 7)}` : "";
  return `v${v.number} · code date ${fmtDay(v.code_date)}${software(v)}${commit}`;
}

function langs(v: GraphVersion) {
  const l = v.stats.langs ?? {};
  return Object.entries(l)
    .sort((a, b) => b[1] - a[1])
    .map(([k]) => k)
    .join(", ");
}

function Detail({
  page,
  v,
  live,
  sending,
  onLive,
  onDelete,
  onResume,
  reload,
}: {
  page: Page;
  v: GraphVersion;
  live: GraphVersion | undefined;
  sending: UploadProgress | null;
  onLive: () => void;
  onDelete: () => void;
  onResume: () => void;
  reload: () => void;
}) {
  const [tab, setTab] = useState<Tab>("checks");
  const access = page.access!;
  const s = v.stats;
  const canLive = v.status === "checked" || v.status === "retired";
  const blocked = canLive && v.result === "fail" && !access.can_override;
  const canDelete =
    access.can_delete && !["live", "checking", "deleted"].includes(v.status);
  const back = !!live && live.number > v.number;
  const file =
    v.json_size == null
      ? `${v.filename}, ${fmtBytes(v.upload_size)}`
      : v.filename === "graph.json"
        ? `graph.json, ${fmtBytes(v.json_size)}`
        : `${v.filename} (graph.json ${fmtBytes(v.json_size)})`;

  return (
    <section className="card gm-detail" aria-labelledby="gm-dh">
      <div className="gm-dh">
        <div style={{ minWidth: 0 }}>
          <h2 id="gm-dh">
            v{v.number} · code date {fmtDay(v.code_date)}
            {software(v)}
          </h2>
          <p className="gm-sub">
            {file}
            {langs(v) && <> · {langs(v)}</>}
            {v.graphify_version && <> · Graphify {v.graphify_version}</>}
            {v.built_at_commit && (
              <>
                {" "}
                · commit <span className="mono">{v.built_at_commit.slice(0, 7)}</span>
              </>
            )}{" "}
            · {byItself(v) ? "came in by itself" : `uploaded by ${v.uploaded_by}`} {fmtWhen(v.created_at)}
          </p>
        </div>
        <StatusTag v={v} sending={sending} />
      </div>
      {v.result && (
        <div className="gm-tiles">
          <div>
            <span>Code nodes</span>
            <strong>{fmtCount(s.nodes)}</strong>
            <small>{fmtCount(s.files)} files</small>
          </div>
          <div>
            <span>Functions</span>
            <strong>{fmtCount(s.functions)}</strong>
            <small>{fmtCount(s.functions_logging)} print logs</small>
          </div>
          <div>
            <span>Links</span>
            <strong>{fmtCount(s.edges)}</strong>
            <small>calls, contains, imports…</small>
          </div>
          <div>
            <span>Log statements</span>
            <strong>{fmtCount(s.log_statements)}</strong>
            <small>{fmtCount(s.log_nodes)} log nodes</small>
          </div>
          <div>
            <span>Investigations</span>
            <strong>{fmtCount(v.investigations)}</strong>
            <small>run with this version</small>
          </div>
        </div>
      )}
      <div className="gm-tabs" role="tablist">
        {TABS.map(([k, label]) => (
          <button
            key={k}
            role="tab"
            aria-selected={tab === k}
            className={`gm-tab${tab === k ? " on" : ""}`}
            onClick={() => setTab(k)}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="gm-body" role="tabpanel">
        {tab === "checks" && <Checks v={v} />}
        {tab === "changes" && <Changes v={v} />}
        {tab === "map" && <GraphMap page={page} v={v} />}
        {tab === "notes" && <Notes page={page} v={v} onSaved={reload} />}
      </div>
      <div className="gm-actions">
        <span className="muted">
          {v.status === "live" &&
            (byItself(v) && v.live_by === v.uploaded_by
              ? `Live since ${fmtWhen(v.live_at)}. It went live by itself.`
              : `Live since ${fmtWhen(v.live_at)}, made live by ${v.live_by}.`) +
              (v.override_reason ? ` Checks failed; reason given: ${v.override_reason}` : "")}
          {v.status === "retired" && `Was live until ${fmtWhen(v.retired_at)}.`}
          {v.status === "deleted" &&
            `Deleted ${fmtDate(v.deleted_at)} by ${v.deleted_by}. Investigations that used it moved to the live graph.`}
          {v.status === "receiving" && !sending && !byItself(v) &&
            `${fmtBytes(v.received)} of ${fmtBytes(v.upload_size)} arrived.`}
          {v.status === "checking" && "Checking. This page updates by itself."}
          {blocked && "A check failed, so only the LUMINA Admin can make this version live."}
          {canLive && v.result === "warn" && !blocked && "Read the warnings before making it live."}
        </span>
        {canDelete && (
          <button className="btn" onClick={onDelete}>
            Delete…
          </button>
        )}
        {v.status === "receiving" && !sending && !byItself(v) && (
          <button className="btn pri" onClick={onResume}>
            Continue the upload…
          </button>
        )}
        {canLive && (
          <button className="btn pri" disabled={blocked} onClick={onLive}>
            {back ? "Roll back to this version…" : "Make live…"}
          </button>
        )}
      </div>
    </section>
  );
}

function Manager({ page, reload }: { page: Page; reload: () => void }) {
  const [chunk, setChunk] = useState(8 * 1024 * 1024);
  const [selected, setSelected] = useState<string | null>(null);
  const [dialog, setDialog] = useState<
    { kind: "upload"; resume: GraphVersion | null } | { kind: "live" | "delete"; v: GraphVersion } | null
  >(null);
  const [sending, setSending] = useState<Sending | null>(null);
  const [came, setCame] = useState(false); // the list shows what came in, not the versions
  const updates = page.updates;
  const versions = page.versions;
  const live = versions.find((v) => v.status === "live");
  const current = versions.find((v) => v.id === selected) ?? live ?? versions[0];

  useEffect(() => {
    api.limits().then((l) => setChunk(l.upload_chunk_bytes), () => undefined);
  }, []);

  // Keep the list fresh while a check runs (and while this tab sends a file).
  // When graphs come in by themselves, something can happen at any time.
  const busy = !!sending || !!updates?.coming || versions.some((v) => v.status === "checking");
  const every = busy ? 2000 : updates ? 30_000 : 0;
  useEffect(() => {
    if (!every) return;
    const timer = window.setInterval(reload, every);
    return () => window.clearInterval(timer);
  }, [every, reload]);

  const close = () => setDialog(null);
  const done = () => {
    setDialog(null);
    reload();
  };

  return (
    <main className="gm-main">
      <div className="adm-head">
        <div>
          <h1>
            {page.project_name} <span className="muted" style={{ fontWeight: 400 }}>· code graph</span>
          </h1>
          <p>
            {live ? (
              <>
                Live: <strong>{versionText(live)}</strong>. New investigations use it.
              </>
            ) : (
              "No graph is live yet: investigations run without code."
            )}
          </p>
        </div>
        <button className="btn pri" onClick={() => setDialog({ kind: "upload", resume: null })}>
          {updates ? "Upload by hand" : "Upload a new graph"}
        </button>
      </div>
      {updates && (
        <UpdatesCard
          page={page}
          u={updates}
          live={live}
          onShow={(v) => {
            setCame(false);
            setSelected(v.id);
          }}
          onLive={(v) => {
            setSelected(v.id);
            setDialog({ kind: "live", v });
          }}
          onChanged={reload}
        />
      )}
      <div className="gm-grid">
        <section className="card scroll gm-list" aria-label={came ? "What came in" : "Versions"}>
          {updates && (
            <div className="gm-tabs gu-tabs" role="tablist">
              {[false, true].map((k) => (
                <button
                  key={String(k)}
                  role="tab"
                  aria-selected={came === k}
                  className={`gm-tab${came === k ? " on" : ""}`}
                  onClick={() => setCame(k)}
                >
                  {k ? "What came in" : "Versions"}
                </button>
              ))}
            </div>
          )}
          {updates && came ? (
            <Arrivals u={updates} />
          ) : versions.length ? (
            <table className="t">
              <thead>
                <tr>
                  <th>Version</th>
                  <th>Code date</th>
                  <th>Software</th>
                  <th>Checks</th>
                  <th>{updates ? "Came" : "Uploaded"}</th>
                </tr>
              </thead>
              <tbody>
                {versions.map((v) => (
                  <tr
                    key={v.id}
                    className={v.id === current?.id ? "on" : undefined}
                    onClick={() => setSelected(v.id)}
                  >
                    <th scope="row">
                      <button className="gm-pick" onClick={() => setSelected(v.id)} aria-pressed={v.id === current?.id}>
                        v{v.number}
                      </button>{" "}
                      <StatusTag v={v} sending={sending?.id === v.id ? sending.progress : null} />
                    </th>
                    <td className="nowrap">{fmtDay(v.code_date)}</td>
                    <td className="mono">{v.software_version || <span className="muted">Not given</span>}</td>
                    <td>
                      <ResultTag v={v} />
                    </td>
                    <td>
                      {byItself(v) ? "By itself" : v.uploaded_by}
                      <br />
                      <span className="muted nowrap" style={{ fontSize: 12.5 }}>
                        {fmtWhen(v.created_at)}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <div className="gm-empty">
              <b>No graph yet</b>
              <p>
                {updates
                  ? "The first graph that comes in by itself shows here. You can also upload the Graphify zip by hand."
                  : `Upload the Graphify zip built from ${page.project_name}'s code (or its graph.json).`}{" "}
                LUMINA checks it, shows what changed and writes graph.md, the map the agent reads
                first.
              </p>
            </div>
          )}
        </section>
        {current ? (
          <Detail
            key={current.id}
            page={page}
            v={current}
            live={live}
            sending={sending?.id === current.id ? sending.progress : null}
            onLive={() => setDialog({ kind: "live", v: current })}
            onDelete={() => setDialog({ kind: "delete", v: current })}
            onResume={() => setDialog({ kind: "upload", resume: current })}
            reload={reload}
          />
        ) : (
          <section className="card gm-detail">
            <p className="muted">The checks of the version you pick show here.</p>
          </section>
        )}
      </div>
      {dialog?.kind === "upload" && (
        <UploadDialog
          page={page}
          resume={dialog.resume}
          chunk={chunk}
          onSending={(s) => {
            setSending(s);
            if (s && s.progress.sent === 0) {
              setSelected(s.id);
              reload();
            }
          }}
          onDone={(v) => {
            setSelected(v.id);
            done();
          }}
          onClose={close}
        />
      )}
      {dialog?.kind === "live" && (
        <LiveDialog page={page} version={dialog.v} live={live} onDone={done} onClose={close} />
      )}
      {dialog?.kind === "delete" && (
        <DeleteDialog page={page} version={dialog.v} onDone={done} onClose={close} />
      )}
    </main>
  );
}

/** /graphs/:key */
export function GraphPage() {
  const { key = "" } = useParams();
  const adminToken = useAdminToken();
  const company = useCompany();
  const graphToken = useGraphToken(key);
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    graphApi.page(key).then(
      (p) => {
        // A sign-in the server no longer knows (expired, or the password changed): forget it.
        const who = graphSignIn(key);
        if (!p.access && who.token) who.forget();
        setPage(p);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, [key]);

  useEffect(() => {
    load();
  }, [load, adminToken, graphToken]);

  async function signOut() {
    await graphApi.signOut(key);
    load();
  }

  if (!page)
    return (
      <Frame projectKey={key} access={null}>
        <main className="gm-main">{error ? <p className="error">{error}</p> : <p className="muted">Loading…</p>}</main>
      </Frame>
    );
  if (!page.access && company?.name) {
    return (
      <NoRole
        projectKey={key}
        title={`Code graph of ${page.project_name}`}
        about="Upload this project's Graphify graph, check it and make it live."
        roles="the project's Graph Manager or Project Admin"
      />
    );
  }
  if (!page.access) return <SignIn page={page} onDone={load} />;
  return (
    <Frame projectKey={key} access={page.access} onSignOut={signOut}>
      <Manager page={page} reload={load} />
    </Frame>
  );
}
