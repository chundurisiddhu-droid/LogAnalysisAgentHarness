// The agent setup editor (phase 6): one bundle (global, or a project's) with its draft,
// what the agent gets from it, its versions and its test runs. Used by LUMINA Admin's
// Agent setup page and by the Project Admin's page.

import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  setupApi,
  type ApprovalStatus,
  type InvestigationBrief,
  type SetupDiff,
  type SetupPage,
  type SetupScope,
} from "../api";
import { fmtBytes, fmtWhen } from "../format";
import { useAsync } from "../useAsync";
import { Dialog } from "./Dialog";
import { LabelChip } from "./LabelChip";

type Tab = "files" | "agent" | "versions" | "tests";

const APPROVAL: Record<ApprovalStatus, { cls: string; text: string }> = {
  approved: { cls: "ok", text: "Approved" },
  pending: { cls: "warn", text: "Waits for approval" },
  rejected: { cls: "fail", text: "Rejected" },
};

/** Starting points for a new file. */
const KINDS = {
  agents: {
    label: "AGENTS.md",
    hint: "Always in the agent's prompt",
    path: () => "AGENTS.md",
    text: () =>
      "# Instructions for every investigation\n\n- Times in the logs are UTC unless a file says otherwise.\n",
  },
  skill: {
    label: "Skill",
    hint: "Know-how the agent opens when it fits",
    path: (n: string) => `skills/${n}/SKILL.md`,
    text: (n: string) =>
      `---\nname: ${n}\ndescription: Use when ... (the agent reads this line to decide)\n---\n# ${n}\n\nSteps, known error signatures, example log lines.\n`,
  },
  subagent: {
    label: "Sub-agent",
    hint: "A helper with its own context and tools",
    path: (n: string) => `subagents/${n}.md`,
    text: (n: string) =>
      `---\nname: ${n}\ndescription: Use for ... (the main agent reads this to decide)\ntools: [log_search, log_lines]\n---\nYou ...\n`,
  },
  script: {
    label: "Script",
    hint: "A Python tool; the LUMINA Admin approves it",
    path: (n: string) => `scripts/${n}/manifest.yaml`,
    text: (n: string) =>
      `name: ${n}\ndescription: What the tool does, for the agent.\nscript: ${n}.py\nargs:\n  - {name: file, type: path, required: true, description: The input file}\n`,
  },
  doc: {
    label: "Reference doc",
    hint: "A spec or note the agent reads when needed",
    path: (n: string) => `docs/${n.endsWith(".md") || n.includes(".") ? n : `${n}.md`}`,
    text: () => "# \n",
  },
} as const;
type Kind = keyof typeof KINDS;

export function nameFor(kind: Kind, raw: string): string {
  const v = raw.trim();
  if (kind === "script") return v.toLowerCase().replace(/[^a-z0-9_]+/g, "_");
  if (kind === "doc") return v.replace(/[^A-Za-z0-9 ._/-]+/g, "-");
  return v.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}

function Problems({ page, path }: { page: SetupPage; path?: string }) {
  const list = (page.contents?.problems ?? []).filter(
    (p) => path === undefined || p.path === path || (p.path.endsWith("/") && path.startsWith(p.path)),
  );
  if (!list.length) return null;
  return (
    <ul className="as-problems">
      {list.map((p, i) => (
        <li key={i} className={p.level}>
          <span className={`tag ${p.level === "error" ? "fail" : "warn"}`}>
            {p.level === "error" ? "Fix" : "Note"}
          </span>
          {path === undefined && <span className="mono">{p.path}</span>} {p.message}
        </li>
      ))}
    </ul>
  );
}

function NewFile({
  page,
  onCreate,
  onClose,
}: {
  page: SetupPage;
  onCreate: (path: string, text: string) => void;
  onClose: () => void;
}) {
  const [kind, setKind] = useState<Kind>(page.contents?.agents_md ? "skill" : "agents");
  const [name, setName] = useState("");
  const k = KINDS[kind];
  const clean = nameFor(kind, name);
  const path = kind === "agents" ? k.path("") : clean ? k.path(clean) : "";
  const exists = page.contents?.files.some((f) => f.path === path);
  return (
    <Dialog title="New file" onClose={onClose}>
      <div className="as-kinds" role="radiogroup" aria-label="Kind of file">
        {(Object.keys(KINDS) as Kind[]).map((key) => (
          <label key={key} className={`choice${kind === key ? " on" : ""}`}>
            <input
              type="radio"
              name="kind"
              checked={kind === key}
              onChange={() => setKind(key)}
            />
            <span>
              <b>{KINDS[key].label}</b>
              <small>{KINDS[key].hint}</small>
            </span>
          </label>
        ))}
      </div>
      {kind !== "agents" && (
        <label className="field">
          Name
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={kind === "doc" ? "uplink-spec.md" : kind === "script" ? "decode_dlt" : "uplink-sessions"}
          />
        </label>
      )}
      <p className="muted mono" style={{ margin: 0, fontSize: 13 }}>
        {path || "…"}
        {exists && " (exists: it opens instead)"}
      </p>
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
        <button
          className="btn pri"
          disabled={!path}
          onClick={() => onCreate(path, exists ? "" : k.text(clean))}
        >
          {exists ? "Open" : "Create"}
        </button>
      </div>
    </Dialog>
  );
}

function Upload({
  scope,
  onDone,
  onClose,
}: {
  scope: SetupScope;
  onDone: (page: SetupPage) => void;
  onClose: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [target, setTarget] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const isZip = !!file && /\.zip$/i.test(file.name);

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const page = await setupApi.upload(
        scope,
        file,
        isZip ? { prefix: target.trim() } : { path: target.trim() || `docs/${file.name}` },
      );
      onDone(page);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog title="Upload into the draft" onClose={onClose}>
      <form onSubmit={send} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <label className="field">
          A zip of the bundle (or of one folder), or one text file
          <input
            type="file"
            onChange={(e) => {
              const f = e.target.files?.[0] ?? null;
              setFile(f);
              setTarget(f && !/\.zip$/i.test(f.name) ? `docs/${f.name}` : "");
            }}
          />
        </label>
        {file && (
          <label className="field">
            {isZip ? "Into the folder (empty: the zip has AGENTS.md, skills/... at its top)" : "Save as"}
            <input
              className="mono"
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              placeholder={isZip ? "skills/uplink-sessions" : "docs/notes.md"}
            />
          </label>
        )}
        <p className="muted" style={{ margin: 0, fontSize: 13 }}>
          Text files only, up to 1 MB each and 20 MB in all. Files with the same path are replaced.
          Python files wait for the LUMINA Admin's approval before they can run.
        </p>
        {error && <div className="error">{error}</div>}
        <div className="dlg-actions">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn pri" disabled={!file || busy}>
            Upload
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function DiffView({ diff }: { diff: SetupDiff }) {
  if (!diff.files.length) return <p className="muted">No differences.</p>;
  return (
    <div className="as-diff">
      {diff.files.map((f) => (
        <section key={f.path}>
          <h3>
            <span className={`tag ${f.status === "added" ? "ok" : f.status === "removed" ? "fail" : "warn"}`}>
              {f.status}
            </span>{" "}
            <span className="mono">{f.path}</span>
          </h3>
          <pre>
            {f.diff
              .replace(/\n$/, "")
              .split("\n")
              .filter((l) => !l.startsWith("---") && !l.startsWith("+++"))
              .map((l, i) => (
                <span key={i} className={l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : l.startsWith("@@") ? "hunk" : ""}>
                  {l}
                </span>
              ))}
            {f.cut && <span className="hunk">… (the rest is cut)</span>}
          </pre>
        </section>
      ))}
    </div>
  );
}

function DiffDialog({
  scope,
  old,
  next,
  title,
  onClose,
}: {
  scope: SetupScope;
  old: string;
  next: string;
  title: string;
  onClose: () => void;
}) {
  const diff = useAsync(() => setupApi.diff(scope, old, next), [scope, old, next]);
  return (
    <Dialog title={title} onClose={onClose} wide>
      {diff.error && <div className="error">{diff.error}</div>}
      {diff.data ? <DiffView diff={diff.data} /> : <p className="muted">Loading…</p>}
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
    </Dialog>
  );
}

function PublishDialog({
  scope,
  page,
  onDone,
  onClose,
}: {
  scope: SetupScope;
  page: SetupPage;
  onDone: (page: SetupPage) => void;
  onClose: () => void;
}) {
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const diff = useAsync(() => setupApi.diff(scope, "live", "draft"), [scope]);
  const errors = (page.contents?.problems ?? []).filter((p) => p.level === "error");
  const next = Math.max(0, ...page.versions.map((v) => v.number)) + 1;
  const waiting = (page.contents?.files ?? []).filter((f) => f.approval && f.approval !== "approved");

  async function go() {
    setBusy(true);
    setError(null);
    try {
      onDone(await setupApi.publish(scope, note));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog title={`Publish the draft as v${next}`} onClose={onClose}>
      <p className="muted" style={{ margin: 0, fontSize: 13.5 }}>
        v{next} goes live at once: every turn that starts from now on uses it (running turns finish
        with the version they started with). You can make an older version live again at any time.
      </p>
      {diff.data && (
        <ul className="as-changes">
          {diff.data.files.map((f) => (
            <li key={f.path}>
              <span className={`tag ${f.status === "added" ? "ok" : f.status === "removed" ? "fail" : "warn"}`}>
                {f.status}
              </span>
              <span className="mono">{f.path}</span>
            </li>
          ))}
        </ul>
      )}
      {errors.length > 0 && (
        <>
          <div className="error">Fix these first:</div>
          <Problems page={{ ...page, contents: { ...page.contents!, problems: errors } }} />
        </>
      )}
      {waiting.length > 0 && (
        <p className="as-note">
          {waiting.length} Python {waiting.length === 1 ? "file waits" : "files wait"} for the LUMINA
          Admin's approval. You can publish now; a script runs only once it is approved.
        </p>
      )}
      <label className="field">
        What changed, for the version list (optional)
        <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      {error && <div className="error">{error}</div>}
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
        <button className="btn pri" disabled={busy || errors.length > 0} onClick={go}>
          Publish v{next}
        </button>
      </div>
    </Dialog>
  );
}

// -- the Files tab -----------------------------------------------------------------------
function Files({
  scope,
  page,
  setPage,
}: {
  scope: SetupScope;
  page: SetupPage;
  setPage: (p: SetupPage) => void;
}) {
  const files = page.contents?.files ?? [];
  const [path, setPath] = useState<string | null>(files[0]?.path ?? null);
  const [text, setText] = useState("");
  const [saved, setSaved] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<"new" | "upload" | null>(null);
  const fresh = useRef<{ path: string; text: string } | null>(null);
  const known = files.some((f) => f.path === path);
  const dirty = saved !== null && text !== saved;

  useEffect(() => {
    setError(null);
    setMsg(null);
    if (!path) {
      setText("");
      setSaved(null);
      return;
    }
    if (fresh.current?.path === path) {
      setText(fresh.current.text);
      setSaved("");
      fresh.current = null;
      return;
    }
    let live = true;
    setupApi.file(scope, path, "draft").then(
      (f) => {
        if (!live) return;
        setText(f.content);
        setSaved(f.content);
      },
      (err: Error) => live && setError(err.message),
    );
    return () => {
      live = false;
    };
  }, [scope, path]);

  function pick(p: string) {
    if (dirty && !window.confirm("Leave this file without saving?")) return;
    setPath(p);
  }

  async function save() {
    if (!path) return;
    setBusy(true);
    setError(null);
    try {
      const next = await setupApi.saveFile(scope, path, text);
      setSaved(text);
      setPage(next);
      setMsg("Saved in the draft.");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(target: string) {
    if (!window.confirm(`Delete ${target} from the draft?`)) return;
    setBusy(true);
    setError(null);
    try {
      const next = await setupApi.remove(scope, target);
      setPage(next);
      setPath(next.contents?.files[0]?.path ?? null);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const groups = useMemo(() => {
    const out: { folder: string; items: typeof files }[] = [];
    for (const f of files) {
      const parts = f.path.split("/");
      const folder = parts.length === 1 ? "" : parts.length > 2 && parts[0] !== "docs" ? parts.slice(0, 2).join("/") : parts[0];
      const g = out.find((x) => x.folder === folder);
      if (g) g.items.push(f);
      else out.push({ folder, items: [f] });
    }
    return out;
  }, [files]);
  const current = files.find((f) => f.path === path);

  return (
    <div className="as-files">
      <div className="card as-tree">
        <div className="as-tree-h">
          <button className="btn pri" onClick={() => setDialog("new")}>
            New file
          </button>
          <button className="btn" onClick={() => setDialog("upload")}>
            Upload
          </button>
        </div>
        {files.length === 0 && (
          <p className="muted as-empty">
            Empty. Start with an AGENTS.md: the instructions every investigation gets.
          </p>
        )}
        <ul aria-label="Files">
          {path && !known && (
            <li>
              <button className="as-file on">
                <span className="mono">{path}</span>
                <span className="tag warn">new</span>
              </button>
            </li>
          )}
          {groups.map((g) => (
            <li key={g.folder || "top"}>
              {g.folder && <div className="as-folder mono">{g.folder}/</div>}
              <ul>
                {g.items.map((f) => (
                  <li key={f.path}>
                    <button
                      className={`as-file${f.path === path ? " on" : ""}`}
                      onClick={() => pick(f.path)}
                      title={f.path}
                    >
                      <span className="mono">{g.folder ? f.path.slice(g.folder.length + 1) : f.path}</span>
                      {f.change !== "same" && <span className="dot" title={f.change === "added" ? "New in the draft" : "Changed in the draft"} />}
                      {f.approval && f.approval !== "approved" && (
                        <span className={`tag ${APPROVAL[f.approval].cls}`}>{f.approval}</span>
                      )}
                    </button>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
        <p className="muted as-size">
          {files.length} files · {fmtBytes(page.contents?.bytes ?? 0)} of {fmtBytes(page.max_bundle_bytes)}
        </p>
      </div>
      <div className="card as-editor">
        {path ? (
          <>
            <div className="as-ed-h">
              <span className="mono">{path}</span>
              {current && current.change !== "same" && (
                <span className="tag warn">{current.change === "added" ? "new in the draft" : "changed in the draft"}</span>
              )}
              {current?.approval && (
                <span className={`tag ${APPROVAL[current.approval].cls}`}>
                  {APPROVAL[current.approval].text}
                </span>
              )}
              <span className="as-ed-r">
                {known && (
                  <button className="lk red" disabled={busy} onClick={() => remove(path)}>
                    Delete
                  </button>
                )}
                <button className="btn pri" disabled={busy || !dirty} onClick={save}>
                  Save
                </button>
              </span>
            </div>
            <textarea
              className="mono as-text"
              aria-label={`Contents of ${path}`}
              spellCheck={false}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "s" && (e.ctrlKey || e.metaKey)) {
                  e.preventDefault();
                  if (dirty) save();
                }
              }}
            />
            <Problems page={page} path={path} />
            {error && <div className="error">{error}</div>}
            {msg && !dirty && <div className="ok-line">{msg} Publish the draft to make it live.</div>}
          </>
        ) : (
          <p className="muted as-empty">Pick a file, or make a new one.</p>
        )}
      </div>
      {dialog === "new" && (
        <NewFile
          page={page}
          onClose={() => setDialog(null)}
          onCreate={(p, t) => {
            setDialog(null);
            if (t) fresh.current = { path: p, text: t };
            setPath(p);
          }}
        />
      )}
      {dialog === "upload" && (
        <Upload
          scope={scope}
          onClose={() => setDialog(null)}
          onDone={(next) => {
            setDialog(null);
            setPage(next);
            if (!path) setPath(next.contents?.files[0]?.path ?? null);
          }}
        />
      )}
    </div>
  );
}

// -- What the agent gets ---------------------------------------------------------------
function AgentView({ page }: { page: SetupPage }) {
  const c = page.contents;
  if (!c) return null;
  return (
    <div className="card as-agent">
      <div className="as-agent-tiles">
        <div>
          <span>AGENTS.md</span>
          <strong>{c.agents_md ? "Yes" : "None"}</strong>
        </div>
        <div>
          <span>Skills</span>
          <strong>{c.skills.length}</strong>
        </div>
        <div>
          <span>Sub-agents</span>
          <strong>{c.subagents.length}</strong>
        </div>
        <div>
          <span>Scripts</span>
          <strong>{c.scripts.length}</strong>
          <small>{page.sandbox_on ? "Python is on" : "Python is off on this server"}</small>
        </div>
        <div>
          <span>Reference docs</span>
          <strong>{c.docs}</strong>
        </div>
      </div>
      <p className="muted" style={{ margin: 0, fontSize: 13.5 }}>
        {page.has_draft ? "The draft" : "The live version"} gives every investigation
        {page.scope === "project" ? ` of ${page.project_name}` : ""}: both AGENTS.md files (global,
        then the project's) in its prompt, the list of skills (it opens one when its description
        fits; pinned skills are always in full), the docs under /docs/, the sub-agents through its
        task tool, and the approved scripts as tools.
      </p>
      <Problems page={page} />
      <div className="as-agent-cols">
        <section>
          <h3 className="gm-h3">Skills</h3>
          {c.skills.length === 0 && <p className="muted">None.</p>}
          {c.skills.map((s) => (
            <div key={s.name} className="as-item">
              <b className="mono">{s.name}</b>
              {s.pinned && <span className="tag ok">always loaded</span>}
              {s.overrides_global && <span className="tag old">replaces the global one</span>}
              <p>{s.description}</p>
            </div>
          ))}
          {page.scope === "project" && page.global_skills.length > 0 && (
            <p className="muted" style={{ fontSize: 12.5 }}>
              Also from the global setup: {page.global_skills.join(", ")}
            </p>
          )}
        </section>
        <section>
          <h3 className="gm-h3">Sub-agents</h3>
          {c.subagents.length === 0 && <p className="muted">None.</p>}
          {c.subagents.map((s) => (
            <div key={s.name} className="as-item">
              <b className="mono">{s.name}</b>
              {s.model && <span className="tag old">{s.model}</span>}
              <p>{s.description}</p>
              <p className="muted mono">
                tools: {s.tools ? s.tools.join(", ") || "file tools only" : "all it may have"}
                {s.skills.length > 0 && ` · skills: ${s.skills.join(", ")}`}
              </p>
            </div>
          ))}
        </section>
        <section>
          <h3 className="gm-h3">Scripts</h3>
          {c.scripts.length === 0 && <p className="muted">None.</p>}
          {c.scripts.map((s) => (
            <div key={s.name} className="as-item">
              <b className="mono">{s.name}</b>
              <span className={`tag ${APPROVAL[s.approval].cls}`}>{APPROVAL[s.approval].text}</span>
              <p>{s.description}</p>
              <p className="muted mono">
                ({s.args.map((a) => `${a.name}${a.required ? "" : "?"}: ${a.type}`).join(", ")})
              </p>
            </div>
          ))}
        </section>
      </div>
    </div>
  );
}

// -- Versions ----------------------------------------------------------------------------
function Versions({
  scope,
  page,
  setPage,
}: {
  scope: SetupScope;
  page: SetupPage;
  setPage: (p: SetupPage) => void;
}) {
  const [diff, setDiff] = useState<{ old: string; next: string; title: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function act(run: () => Promise<SetupPage>) {
    setBusy(true);
    setError(null);
    try {
      setPage(await run());
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (!page.versions.length) {
    return (
      <div className="card">
        <p className="muted" style={{ margin: 0 }}>
          Nothing published yet. Edit the files, then publish the draft: it becomes v1.
        </p>
      </div>
    );
  }
  return (
    <div className="card scroll as-versions">
      {error && <div className="error" style={{ padding: "10px 14px" }}>{error}</div>}
      <table className="t">
        <thead>
          <tr>
            <th>Version</th>
            <th>What changed</th>
            <th>By</th>
            <th>Published</th>
            <th className="num">Files</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {page.versions.map((v) => (
            <tr key={v.number}>
              <th>
                <b>v{v.number}</b> {v.live && <span className="tag ok">live</span>}
              </th>
              <td>
                {v.note || <span className="muted">(no note)</span>}
                <div className="muted mono" style={{ fontSize: 12 }}>
                  {[
                    v.added.length && `+${v.added.length} new`,
                    v.changed.length && `~${v.changed.length} changed`,
                    v.removed.length && `−${v.removed.length} removed`,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </div>
              </td>
              <td>{v.created_by}</td>
              <td className="nowrap">{fmtWhen(v.created_at)}</td>
              <td className="num">{v.files}</td>
              <td className="as-vact">
                {!v.live && (
                  <button
                    className="lk"
                    disabled={busy}
                    onClick={() => act(() => setupApi.makeLive(scope, v.number))}
                  >
                    Make live
                  </button>
                )}
                <button
                  className="lk"
                  onClick={() =>
                    setDiff({
                      old: v.live ? String(v.number - 1 || v.number) : "live",
                      next: String(v.number),
                      title: v.live ? `What v${v.number} changed` : `v${v.number} against the live version`,
                    })
                  }
                >
                  Changes
                </button>
                <button
                  className="lk"
                  disabled={busy}
                  onClick={() => {
                    if (page.has_draft && !window.confirm("Replace the current draft with this version?")) return;
                    act(() => setupApi.draftFrom(scope, v.number));
                  }}
                >
                  Edit from here
                </button>
                <button className="lk" onClick={() => setupApi.download(scope, String(v.number))}>
                  Download
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {diff && <DiffDialog scope={scope} {...diff} onClose={() => setDiff(null)} />}
    </div>
  );
}

// -- Test runs ---------------------------------------------------------------------------
function TestRuns({
  scope,
  page,
  reload,
}: {
  scope: SetupScope;
  page: SetupPage;
  reload: () => void;
}) {
  const [q, setQ] = useState("");
  const cands = useAsync(() => setupApi.candidates(scope, q), [scope, q]);
  const [pick, setPick] = useState<InvestigationBrief | null>(null);
  const [source, setSource] = useState(page.has_draft ? "draft" : "live");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const running = page.test_runs.some((t) => ["queued", "running", "preparing"].includes(t.status));
  useEffect(() => {
    if (!running) return;
    const t = setInterval(reload, 4000);
    return () => clearInterval(t);
  }, [running, reload]);

  async function start() {
    if (!pick) return;
    setBusy(true);
    setError(null);
    try {
      await setupApi.startTestRun(scope, pick.id, source);
      reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="as-tests">
      <div className="card as-test-new">
        <h3 className="gm-h3">Try a version on a past investigation</h3>
        <p className="muted" style={{ margin: 0, fontSize: 13 }}>
          LUMINA copies the investigation's files and runs the agent with the version you pick. The
          copy is a test run: it isn't in the lists, the dashboard or the stats. Compare its root
          cause with the original's below.
        </p>
        <div className="as-test-form">
          <label className="field">
            Find an investigation
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ticket, title, root cause…" />
          </label>
          <label className="field">
            Run with
            <select value={source} onChange={(e) => setSource(e.target.value)}>
              {page.has_draft && <option value="draft">The draft</option>}
              {page.live_number !== null && <option value="live">The live version (v{page.live_number})</option>}
              {page.versions
                .filter((v) => !v.live)
                .map((v) => (
                  <option key={v.number} value={String(v.number)}>
                    v{v.number}
                  </option>
                ))}
            </select>
          </label>
          <button className="btn pri" disabled={!pick || busy} onClick={start}>
            Start the test run
          </button>
        </div>
        <ul className="as-cands" aria-label="Investigations">
          {(cands.data ?? []).map((c) => (
            <li key={c.id}>
              <label className={`as-cand${pick?.id === c.id ? " on" : ""}`}>
                <input type="radio" name="cand" checked={pick?.id === c.id} onChange={() => setPick(c)} />
                <span className="mono">{c.ticket_key ?? "local"}</span>
                <span className="as-cand-t" title={c.title}>
                  {c.title}
                </span>
                {c.root_cause_label && <LabelChip label={c.root_cause_label} />}
                {scope === "global" && <span className="muted">{c.project_key}</span>}
              </label>
            </li>
          ))}
          {cands.data && cands.data.length === 0 && <li className="muted">No investigations found.</li>}
        </ul>
        {error && <div className="error">{error}</div>}
      </div>
      <div className="card scroll">
        {page.test_runs.length === 0 ? (
          <p className="muted" style={{ padding: "14px 18px", margin: 0 }}>
            No test runs yet.
          </p>
        ) : (
          <table className="t">
            <thead>
              <tr>
                <th>Started</th>
                <th>Version</th>
                <th>Original</th>
                <th>Test run</th>
              </tr>
            </thead>
            <tbody>
              {page.test_runs.map((t) => (
                <tr key={t.id}>
                  <td className="nowrap">
                    {fmtWhen(t.created_at)}
                    <div className="muted" style={{ fontSize: 12 }}>{t.started_by}</div>
                  </td>
                  <td className="mono">{t.source}</td>
                  <td className="as-rc">
                    {t.of_id ? <Link to={`/investigations/${t.of_id}`}>{t.of_ticket_key ?? t.of_title}</Link> : "—"}
                    <div>
                      {t.of_root_cause_label && <LabelChip label={t.of_root_cause_label} />} {t.of_root_cause ?? ""}
                    </div>
                  </td>
                  <td className="as-rc">
                    <Link to={`/investigations/${t.id}`}>{t.status === "completed" ? "Open" : t.status}</Link>
                    <div>
                      {t.root_cause_label && <LabelChip label={t.root_cause_label} />} {t.root_cause ?? ""}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

// -- the editor --------------------------------------------------------------------------
export function AgentSetup({
  scope,
  page,
  setPage,
  reload,
}: {
  scope: SetupScope;
  page: SetupPage;
  setPage: (p: SetupPage) => void;
  reload: () => void;
}) {
  const [tab, setTab] = useState<Tab>("files");
  const [dialog, setDialog] = useState<"publish" | "diff" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const errors = (page.contents?.problems ?? []).filter((p) => p.level === "error").length;
  const changes = (page.contents?.files ?? []).filter((f) => f.change !== "same").length;
  const live = page.versions.find((v) => v.live);

  async function discard() {
    if (!window.confirm("Throw the draft away? The live version stays as it is.")) return;
    setError(null);
    try {
      setPage(await setupApi.discard(scope));
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <div className="as">
      <div className={`as-bar${page.has_draft && page.draft_changed ? " draft" : ""}`}>
        <div className="as-bar-t">
          {page.has_draft && page.draft_changed ? (
            <>
              <b>Draft</b> ·{" "}
              {page.live_number
                ? `${changes} ${changes === 1 ? "file differs" : "files differ"} from the live v${page.live_number}`
                : `${changes} ${changes === 1 ? "file" : "files"}, nothing published yet`}{" "}
              · last change by {page.draft_by} {fmtWhen(page.draft_at)}
              {errors > 0 && <span className="tag fail">{errors} to fix</span>}
            </>
          ) : live ? (
            <>
              <b>Live: v{live.number}</b> · published by {live.created_by} {fmtWhen(live.created_at)}.
              Edits go into a draft until you publish it.
            </>
          ) : (
            <>Nothing published yet. Edits go into a draft until you publish it.</>
          )}
        </div>
        {error && <span className="error">{error}</span>}
        {page.has_draft && (
          <>
            <button className="btn" onClick={() => setDialog("diff")}>
              Changes
            </button>
            <button className="btn" onClick={discard}>
              Discard the draft
            </button>
            <button
              className="btn pri"
              disabled={!page.draft_changed}
              onClick={() => setDialog("publish")}
            >
              Publish…
            </button>
          </>
        )}
      </div>
      <div className="gm-tabs" role="tablist">
        {(
          [
            ["files", "Files"],
            ["agent", "What the agent gets"],
            ["versions", `Versions (${page.versions.length})`],
            ["tests", `Test runs (${page.test_runs.length})`],
          ] as [Tab, string][]
        ).map(([t, label]) => (
          <button
            key={t}
            role="tab"
            aria-selected={tab === t}
            className={`gm-tab${tab === t ? " on" : ""}`}
            onClick={() => setTab(t)}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="as-body">
        {tab === "files" && <Files scope={scope} page={page} setPage={setPage} />}
        {tab === "agent" && <AgentView page={page} />}
        {tab === "versions" && <Versions scope={scope} page={page} setPage={setPage} />}
        {tab === "tests" && <TestRuns scope={scope} page={page} reload={reload} />}
      </div>
      {dialog === "publish" && (
        <PublishDialog
          scope={scope}
          page={page}
          onClose={() => setDialog(null)}
          onDone={(p) => {
            setDialog(null);
            setPage(p);
          }}
        />
      )}
      {dialog === "diff" && (
        <DiffDialog
          scope={scope}
          old="live"
          next="draft"
          title="The draft against the live version"
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  );
}
