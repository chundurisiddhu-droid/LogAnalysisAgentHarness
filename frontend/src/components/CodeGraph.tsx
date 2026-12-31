// A project's code graph page (phase 5): its Graph Manager or a LUMINA Admin uploads a
// Graphify graph, reads the checks and the changes against the live version, edits the notes
// for the agent, makes a version live or rolls back. Only the LUMINA Admin deletes a version
// or makes one live after a failed check. When LUMINA Admin has switched it on, graphs also come in
// by themselves: components/GraphUpdates.tsx.

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  api,
  graphApi,
  type CheckResult,
  type DiffCount,
  type GraphPage as Page,
  type GraphVersion,
} from "../api";
import { Dialog } from "./Dialog";
import { Arrivals, UpdatesCard } from "./GraphUpdates";
import { fmtBytes, fmtCount, fmtDate, fmtDay, fmtWhen } from "../format";
import { list } from "../runs";
import { setLogin, useLogin } from "../identity";
import { isLive, liveFor, softwareOf, spoken, wasLive } from "../software";
import { Icon } from "./Icon";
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

/** The state of a version when several can be live (F-57): people can choose it, it is the default, or
 * why it isn't in their list. */
function StateTags({ page, v, sending }: { page: Page; v: GraphVersion; sending?: UploadProgress | null }) {
  if (!page.several || !["live", "retired"].includes(v.status)) return <StatusTag v={v} sending={sending} />;
  if (!isLive(v)) return <span className="tag old">{liveFor(v, page.versions) ? "Replaced" : "Not in the list"}</span>;
  return (
    <span className="vv-s">
      <span className="tag ok">Live</span>
      {v.status === "live" && page.versions.some((x) => x.offered) && <span className="tag def">Default</span>}
    </span>
  );
}

/** What people see when they start an investigation. */
function Offered({ versions }: { versions: GraphVersion[] }) {
  const all = versions.filter(isLive).sort((a, b) => b.code_date.localeCompare(a.code_date) || b.number - a.number);
  return (
    <div className="vv-see">
      <h3>People choose between {all.length} versions</h3>
      <ol>
        {all.map((v) => (
          <li key={v.id} className={v.status === "live" ? "d" : undefined}>
            {softwareOf(v)}
            {v.status === "live" && <small>chosen at first</small>}
          </li>
        ))}
      </ol>
    </div>
  );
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

/** Does the agent get the source code with this version (docs/21)? */
function SourceTag({ v }: { v: GraphVersion }) {
  const [tag, text] = {
    yes: ["ok", "Yes"],
    other: ["warn", "Doesn't fit"],
    waits: ["warn", "Doesn't fit"],
    checking: ["warn", "Comparing"],
    "": ["old", "No"],
  }[v.source_state ?? ""];
  return <span className={`tag ${tag}`}>{text}</span>;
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
              maxLength={80}
              value={software}
              disabled={sending || !!resume}
              onChange={(e) => setSoftware(e.target.value)}
              placeholder="e.g. 24.12.1"
            />
            <span className="hint">
              {page.several
                ? "People choose by it. Only one graph without a version can be in the list"
                : "Optional. The release the logs will come from"}
            </span>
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
            disabled={sending || !file || !!mismatch || !codeDate}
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
  // Several can be live: this one takes the place of the graph of the same software, or joins the others.
  const several = !!page.several;
  const old = several ? liveFor(version, page.versions) : undefined;
  const joins = several && !!live && !old;
  const known = wasLive(version, page.versions);
  const [first, setFirst] = useState(!known);
  const back = !several && !!live && live.number > version.number;
  const updates = several ? null : page.updates;
  const ask = !!updates && (back || !!updates.hold_at);
  const [hold, setHold] = useState(back);
  // The source code in the folder doesn't fit: the agent gets none, or a LUMINA Admin says otherwise.
  const askSource = version.source_state === "waits";
  const admin = page.access?.role === "lumina_admin";
  const [source, setSource] = useState<"with" | "without">("without");
  // Then the choice below is the answer to the only warning.
  const onlySource = askSource && flagged.every((c) => c.area === "Source code");

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await graphApi.makeLive(
        page.project_key,
        version.id,
        read || onlySource,
        reason.trim(),
        ask ? hold : undefined,
        askSource ? source : undefined,
        ...(joins ? [first] : []),
      );
      onDone();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  const ok =
    version.result === "fail" ? !!reason.trim() : version.result === "warn" ? read || onlySource : true;
  const others = page.versions.filter((v) => isLive(v) && v.id !== version.id);
  const title = back
    ? `Roll back to v${version.number}?`
    : several
      ? `Make ${spoken(version)}${old ? ` with graph v${version.number}` : ""} live?`
      : `Make v${version.number} live?`;
  return (
    <Dialog title={title} onClose={onClose}>
      <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        {old && !version.software_version ? (
          <p style={{ margin: 0, fontSize: 14, lineHeight: 1.55 }}>
            Graph v{old.number} in the list doesn't say its software version either, so graph v{version.number} takes its
            place{old.status === "live" && others.length > 1 && " and is the default"}. To have both in the list, upload
            this graph again with its software version. Investigations that have started with graph v{old.number} keep it.
          </p>
        ) : old ? (
          <p style={{ margin: 0, fontSize: 14, lineHeight: 1.55 }}>
            The list already has {spoken(version)}, with graph v{old.number}. Graph v{version.number} takes its place, so
            people still see it once{old.status === "live" && others.length > 1 && ", and it stays the default"}.
            Investigations that have started with graph v{old.number} keep it.
          </p>
        ) : joins ? (
          <p style={{ margin: 0, fontSize: 14, lineHeight: 1.55 }}>
            People can then choose <strong>{spoken(version)}</strong> when they start an investigation of{" "}
            {page.project_name}. {list(others.map(spoken))} {others.length > 1 ? "stay" : "stays"} in the list.
          </p>
        ) : (
          <p style={{ margin: 0, fontSize: 14, lineHeight: 1.55 }}>
            New investigations of {page.project_name} use <strong>{versionText(version)}</strong> from now on
            {live ? <>, instead of v{live.number}</> : null}. Investigations that have started keep the
            graph they started with. You can make another version live at any time.
          </p>
        )}
        {joins && live && (
          <fieldset className="gu-ask">
            <legend>Which version is chosen at first?</legend>
            <label className={`choice${first ? " on" : ""}`}>
              <input type="radio" name="first" checked={first} onChange={() => setFirst(true)} />
              <span>
                {spoken(version)}
                {!known && ", the new one"}
                <small>People who don't choose get this version</small>
              </span>
            </label>
            <label className={`choice${first ? "" : " on"}`}>
              <input type="radio" name="first" checked={!first} onChange={() => setFirst(false)} />
              <span>
                Still {spoken(live)}
                <small>For example, while few tickets come from the other version</small>
              </span>
            </label>
          </fieldset>
        )}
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
        {askSource && (
          <fieldset className="gu-ask">
            <legend>The source code doesn't fit v{version.number}. What should the agent get?</legend>
            <label className={`choice${source === "without" ? " on" : ""}`}>
              <input
                type="radio"
                name="source"
                checked={source === "without"}
                onChange={() => setSource("without")}
              />
              <span>
                Only the code graph of v{version.number}
                <small>You can take the source code again later, when the folder has the right code.</small>
              </span>
            </label>
            <label className={`choice${source === "with" ? " on" : ""}${admin ? "" : " off"}`}>
              <input
                type="radio"
                name="source"
                checked={source === "with"}
                disabled={!admin}
                onChange={() => setSource("with")}
              />
              <span>
                The source code too, although it doesn't fit
                <small>
                  {admin
                    ? "The agent is told that the lines may differ, and it can't rule anything out with this code."
                    : "Only a LUMINA Admin can choose this."}
                </small>
              </span>
            </label>
          </fieldset>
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
        {version.result === "warn" && !onlySource && (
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

function TakeOutDialog({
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

  async function out() {
    setBusy(true);
    setError(null);
    try {
      await graphApi.takeOut(page.project_key, version.id);
      onDone();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <Dialog title={`Take ${spoken(version)} out of the list?`} onClose={onClose}>
      <p style={{ margin: 0, fontSize: 14, lineHeight: 1.55 }}>
        People can't choose {spoken(version)} for new investigations any more. The graph is kept, so you can put it back
        at any time. Investigations that use it go on with it, and their reports stay as they are.
      </p>
      {error && <div className="error">{error}</div>}
      <div className="dlg-actions">
        <button type="button" className="btn" onClick={onClose}>
          Cancel
        </button>
        <button type="button" className="btn pri" disabled={busy} onClick={out}>
          Take out
        </button>
      </div>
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
            it: their next turns use {page.several ? "the live graph of the same software, or the default," : "the live graph"}{" "}
            instead, and their reports keep the code they cited.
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

function Changes({ v, several }: { v: GraphVersion; several: boolean }) {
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
        Compared with {d.compared_to && several ? `graph v${d.compared_to}, which` : "the graph that"} was live when this
        one was checked.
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

/** The software version is optional, so a graph may not say which software it is from. */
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
  onTakeOut,
  onDelete,
  onResume,
  reload,
}: {
  page: Page;
  v: GraphVersion;
  live: GraphVersion | undefined;
  sending: UploadProgress | null;
  onLive: () => void;
  onTakeOut: () => void;
  onDelete: () => void;
  onResume: () => void;
  reload: () => void;
}) {
  const [tab, setTab] = useState<Tab>("checks");
  const access = page.access!;
  const s = v.stats;
  const several = !!page.several;
  const offered = several && !!v.offered; // people can choose it, and it isn't the default
  const canLive = !offered && (v.status === "checked" || v.status === "retired");
  const old = several ? liveFor(v, page.versions) : undefined;
  const blocked = canLive && v.result === "fail" && !access.can_override;
  const canDelete =
    access.can_delete && !offered && !["live", "checking", "deleted"].includes(v.status);
  const back = !several && !!live && live.number > v.number;
  // The source code (docs/21): it doesn't fit, or there is none for this version yet.
  const again = page.source_on && (canLive || offered || v.status === "live") && v.source_state !== "yes";
  const flagged = v.checks.filter((c) => c.result === "warn");
  const onlySource = flagged.length > 0 && flagged.every((c) => c.area === "Source code");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function act(what: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await what();
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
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
            {several && v.software_version ? (
              `${v.software_version} · graph v${v.number} · code date ${fmtDay(v.code_date)}`
            ) : (
              <>
                v{v.number} · code date {fmtDay(v.code_date)}
                {software(v)}
              </>
            )}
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
        <StateTags page={page} v={v} sending={sending} />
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
        {tab === "changes" && <Changes v={v} several={!!page.several} />}
        {tab === "map" && <GraphMap page={page} v={v} />}
        {tab === "notes" && <Notes page={page} v={v} onSaved={reload} />}
      </div>
      <div className={`gm-actions${again && canLive ? " many" : ""}`}>
        <span className="muted">
          {offered && "People can choose it. "}
          {several && v.status === "live" && page.versions.some((x) => x.offered) &&
            "Chosen at first. To take it out, make another version the default. "}
          {(v.status === "live" || offered) &&
            (byItself(v) && v.live_by === v.uploaded_by
              ? `Live since ${fmtWhen(v.live_at)}. It went live by itself.`
              : `Live since ${fmtWhen(v.live_at)}, made live by ${v.live_by}.`) +
              (v.override_reason ? ` Checks failed; reason given: ${v.override_reason}` : "")}
          {several && v.status === "retired" && !offered &&
            (old ? `Graph v${old.number} is live for ${spoken(v)}. ` : "People can't choose it. ")}
          {v.status === "retired" && !offered && `Was live until ${fmtWhen(v.retired_at)}.`}
          {v.status === "deleted" &&
            `Deleted ${fmtDate(v.deleted_at)} by ${v.deleted_by}. Investigations that used it moved to the live graph.`}
          {v.status === "receiving" && !sending && !byItself(v) &&
            `${fmtBytes(v.received)} of ${fmtBytes(v.upload_size)} arrived.`}
          {v.status === "checking" && "Checking. This page updates by itself."}
          {blocked && "A check failed, so only the LUMINA Admin can make this version live."}
          {canLive &&
            v.result === "warn" &&
            !blocked &&
            (onlySource
              ? "Bring the folder to the code of this version, then take the source code again."
              : "Read the warnings before making it live.")}
        </span>
        {error && <span className="error">{error}</span>}
        {again && (
          <button className="btn" disabled={busy || v.source_state === "checking"} onClick={() => act(() => graphApi.takeSource(page.project_key, v.id))}>
            {v.source_state === "checking" ? "Comparing…" : "Take the source code again"}
          </button>
        )}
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
        {offered && (
          <>
            <button className="btn" onClick={onTakeOut}>
              Take out of the list…
            </button>
            <button
              className="btn pri"
              disabled={busy}
              onClick={() => act(() => graphApi.makeLive(page.project_key, v.id, false, "", undefined, undefined, true))}
            >
              Make it the default
            </button>
          </>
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

/** The versions of a project's code graph. ``upload`` opens the dialog for a new one right away. */
export function CodeGraph({ page, reload, upload = false }: { page: Page; reload: () => void; upload?: boolean }) {
  const [chunk, setChunk] = useState(8 * 1024 * 1024);
  const [selected, setSelected] = useState<string | null>(null);
  const [dialog, setDialog] = useState<
    { kind: "upload"; resume: GraphVersion | null } | { kind: "live" | "out" | "delete"; v: GraphVersion } | null
  >(upload ? { kind: "upload", resume: null } : null);
  const [sending, setSending] = useState<Sending | null>(null);
  const [came, setCame] = useState(false); // the list shows what came in, not the versions
  const updates = page.updates;
  const versions = page.versions;
  const live = versions.find((v) => v.status === "live");
  const several = !!page.several;
  const current = versions.find((v) => v.id === selected) ?? live ?? versions[0];

  useEffect(() => {
    api.limits().then((l) => setChunk(l.upload_chunk_bytes), () => undefined);
  }, []);

  // Keep the list fresh while a check runs (and while this tab sends a file).
  // When graphs come in by themselves, something can happen at any time.
  const busy = !!sending || !!updates?.coming || versions.some((v) => v.status === "checking" || v.source_state === "checking");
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
    <div className="gm">
      <div className="gm-line">
        {several && versions.some((v) => v.offered) ? (
          <Offered versions={versions} />
        ) : (
          <p>
            {live ? (
              <>
                Agents use <strong>{versionText(live)}</strong>. Investigations that run keep the graph they started
                with.
              </>
            ) : (
              "No graph is live yet, so investigations here see only the logs, not the code."
            )}
            {several && live && " Make a graph of another software version live, and people can choose between them."}
          </p>
        )}
        <button className="btn pri" onClick={() => setDialog({ kind: "upload", resume: null })}>
          <Icon name="up" size={16} />
          {updates ? "Upload by hand" : "Upload new graph"}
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
                {several ? (
                  <tr>
                    <th scope="col">Software</th>
                    <th scope="col">Graph</th>
                    <th scope="col">Checks</th>
                    {page.source_on && <th scope="col">Source code</th>}
                    <th scope="col">State</th>
                  </tr>
                ) : (
                  <tr>
                    <th>Version</th>
                    <th>Code date</th>
                    {!page.source_on && <th>Software</th>}
                    <th>Checks</th>
                    {page.source_on && <th>Source code</th>}
                    {!page.source_on && <th>{updates ? "Came" : "Uploaded"}</th>}
                  </tr>
                )}
              </thead>
              <tbody>
                {several && versions.map((v) => (
                  <tr
                    key={v.id}
                    className={`${v.id === current?.id ? "on" : ""}${v.status === "retired" && !isLive(v) ? " vv-old" : ""}`.trim() || undefined}
                    onClick={() => setSelected(v.id)}
                  >
                    <th scope="row" className="long wide vv-n">
                      <button className="gm-pick" onClick={() => setSelected(v.id)} aria-pressed={v.id === current?.id}>
                        {v.software_version || <span className="muted">Not given</span>}
                      </button>
                      <div className="muted gu-sub nowrap">code of {fmtDay(v.code_date)}</div>
                    </th>
                    <td>v{v.number}</td>
                    <td>
                      <ResultTag v={v} />
                    </td>
                    {page.source_on && (
                      <td>
                        <SourceTag v={v} />
                      </td>
                    )}
                    <td>
                      <StateTags page={page} v={v} sending={sending?.id === v.id ? sending.progress : null} />
                    </td>
                  </tr>
                ))}
                {!several && versions.map((v) => (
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
                    <td className="nowrap">
                      {fmtDay(v.code_date)}
                      {/* The source code's column takes the room of two: the software, and who brought it
                          and when, which the right part says too. */}
                      {page.source_on && v.software_version && (
                        <>
                          <br />
                          <span className="mono muted" style={{ fontSize: 12.5 }}>
                            {v.software_version}
                          </span>
                        </>
                      )}
                    </td>
                    {!page.source_on && (
                      <td className="mono">{v.software_version || <span className="muted">Not given</span>}</td>
                    )}
                    <td>
                      <ResultTag v={v} />
                    </td>
                    {page.source_on && (
                      <td>
                        <SourceTag v={v} />
                      </td>
                    )}
                    {!page.source_on && (
                      <td>
                        {byItself(v) ? "By itself" : v.uploaded_by}
                        <br />
                        <span className="muted nowrap" style={{ fontSize: 12.5 }}>
                          {fmtWhen(v.created_at)}
                        </span>
                      </td>
                    )}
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
            onTakeOut={() => setDialog({ kind: "out", v: current })}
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
      {dialog?.kind === "out" && <TakeOutDialog page={page} version={dialog.v} onDone={done} onClose={close} />}
      {dialog?.kind === "delete" && (
        <DeleteDialog page={page} version={dialog.v} onDone={done} onClose={close} />
      )}
    </div>
  );
}

/** A project's code graph, and whether whoever asks may see it. */
export function useGraphPage(key: string) {
  const login = useLogin();
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    graphApi.page(key).then(
      (p) => {
        // A sign-in the server no longer knows (it ended, or the password changed): forget it.
        if (!p.access && !p.signed_in_as) setLogin(null);
        setPage(p);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, [key]);
  useEffect(() => {
    load();
  }, [load, login]);
  return { page, error, load };
}
