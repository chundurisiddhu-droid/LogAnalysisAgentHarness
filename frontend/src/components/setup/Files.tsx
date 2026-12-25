// The files behind the skills, documents and so on, for those who prefer files. Everything here
// can also be done on the lists (SetupView), except what only the files have: a script's
// manifest.yaml and more files of a skill.

import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { setupApi, type SetupPage, type SetupScope } from "../../api";
import { fmtBytes } from "../../format";
import { Dialog } from "../Dialog";
import { Problems } from "./Problems";
import { APPROVAL } from "./words";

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
    hint: "A Python tool; a LUMINA Admin approves it",
    path: (n: string) => `scripts/${n}/manifest.yaml`,
    text: (n: string) =>
      `name: ${n}\ndescription: What the tool does, for the agent.\nscript: ${n}.py\nargs:\n  - {name: file, type: path, required: true, description: The input file}\n`,
  },
  doc: {
    label: "Document",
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
    <Dialog title="Upload files" onClose={onClose}>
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
          Python files wait for a LUMINA Admin's approval before they can run. They are not live
          until you make them live.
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

export function Files({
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
      setMsg("Saved, and not live yet.");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(target: string) {
    if (!window.confirm(`Delete ${target}? Agents use it until you make that live.`)) return;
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
          <button className="btn" disabled={files.length === 0} onClick={() => void setupApi.download(scope, page.has_draft ? "draft" : "live")}>
            Download
          </button>
        </div>
        {files.length === 0 && (
          <p className="muted as-empty">
            Nothing here yet.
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
                      {f.change !== "same" && <span className="dot" title={f.change === "added" ? "New, not live yet" : "Changed, not live yet"} />}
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
                <span className="tag warn">{current.change === "added" ? "new, not live yet" : "changed, not live yet"}</span>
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
            {msg && !dirty && <div className="ok-line">{msg}</div>}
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
