import { useEffect, useMemo, useRef, useState, type DragEvent, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  AGENT_LABELS,
  TRACKER_LABELS,
  api,
  type AgentType,
  type FileTree,
  type Limits,
  type Ticket,
  type TreeNode,
  type Upload,
} from "../api";
import { useShell } from "../components/AppShell";
import { FileTreeView, KindIcon, defaultTicks, leaves, parsePickKey, pickKey } from "../components/FileTree";
import { graphText } from "../components/GraphLine";
import { InvestigatedBefore, TicketDialog, type TicketSelection } from "../components/TicketDialog";
import { fmtBytes } from "../format";
import { useUserName } from "../identity";
import { startedHere } from "../starting/watch";
import { uploadFile } from "../uploader";
import { useAsync } from "../useAsync";

const AGENTS: { key: AgentType; desc: string }[] = [
  { key: "rca", desc: "Root cause analysis. Finds the cause in the logs and the code." },
  {
    key: "rca_fta",
    desc: "Root cause plus a fault tree: every possible cause marked Confirmed, Hypothesis or Ruled out.",
  },
  {
    key: "fta",
    desc: "Fault tree only: what in the software could cause it, from the ticket and the code. Works without logs.",
  },
];

interface LocalUpload {
  localId: string;
  name: string;
  size: number;
  sent: number;
  state: "uploading" | "processing" | "ready" | "failed";
  error: string;
  upload?: Upload;
  tree?: FileTree;
}

interface Row {
  key: string;
  name: string;
  from: string;
  size: number;
  remove: () => void;
  status?: string;
  type?: TreeNode["type"];
}

function pathTo(node: TreeNode, id: string, trail: string[] = []): string[] | null {
  if (node.id === id) return trail;
  for (const child of node.children) {
    const found = pathTo(child, id, node.type === "file" ? trail : [...trail, node.name.replace(/\/$/, "")]);
    if (found) return found;
  }
  return null;
}

let nextLocal = 1;

export function NewInvestigation() {
  const { projects, reloadInvestigations } = useShell();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const user = useUserName();
  const models = useAsync(api.models);
  const limits = useAsync(api.limits);
  const list = projects.data ?? [];

  const [projectKey, setProjectKey] = useState(params.get("project") ?? "");
  const project = list.find((p) => p.key === projectKey);
  useEffect(() => {
    if (!projectKey && list.length) {
      setProjectKey((list.find((p) => p.status === "active") ?? list[0]).key);
    }
  }, [list, projectKey]);

  const [bugRef, setBugRef] = useState("");
  const [fetching, setFetching] = useState(false);
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [selection, setSelection] = useState<TicketSelection | null>(null);
  const [dialog, setDialog] = useState<null | { step: 1 | 2 }>(null);
  const [uploads, setUploads] = useState<LocalUpload[]>([]);
  const [uploadTicks, setUploadTicks] = useState<Set<string>>(new Set());
  const [chooseUpload, setChooseUpload] = useState<string | null>(null);
  const [description, setDescription] = useState("");
  const [request, setRequest] = useState("");
  const [agent, setAgent] = useState<AgentType>("rca");
  const [modelId, setModelId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  // A new project starts a new form: its own ticket, files, agent and model.
  useEffect(() => {
    setTicket(null);
    setSelection(null);
    setUploads([]);
    setUploadTicks(new Set());
    setFetchError(null);
    setError(null);
    if (project) setAgent(project.default_agent);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectKey]);
  useEffect(() => {
    if (!modelId && project?.default_model) setModelId(project.default_model.id);
    else if (!modelId && models.data?.length) setModelId(models.data[0].id);
  }, [project, models.data, modelId]);

  // Follow uploads until LUMINA has looked inside them.
  const waiting = uploads.filter((u) => u.state === "processing").map((u) => u.upload?.id).join(",");
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(async () => {
      for (const item of uploads.filter((u) => u.state === "processing" && u.upload)) {
        const up = await api.upload(item.upload!.id).catch(() => null);
        if (!up) continue;
        const done = up.status === "failed" || up.inventory_status === "ready" || up.inventory_status === "failed";
        if (!done) continue;
        const tree = up.status === "ready" ? await api.uploadTree(up.id).catch(() => undefined) : undefined;
        setUploads((all) =>
          all.map((u) =>
            u.localId === item.localId
              ? {
                  ...u,
                  upload: up,
                  tree,
                  state: tree?.state === "ready" ? "ready" : "failed",
                  error: tree?.error || up.inventory_error || (up.status === "failed" ? "Upload failed" : ""),
                }
              : u,
          ),
        );
        if (tree?.tree) {
          // Your own plain files always go in (unless they can't be used yet); archives get
          // LUMINA's usual ticks.
          const keys =
            tree.tree.type === "file"
              ? tree.tree.locked
                ? []
                : [pickKey("upload", tree.id, "")]
              : defaultTicks(tree);
          setUploadTicks((prev) => new Set([...prev, ...keys]));
        }
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [waiting, uploads]);

  async function fetchTicket(e?: FormEvent) {
    e?.preventDefault();
    if (!project || !bugRef.trim()) return;
    setFetching(true);
    setFetchError(null);
    try {
      const t = await api.fetchTicket(project.key, bugRef.trim());
      const same = ticket?.id === t.id;
      setTicket(t);
      if (!same) setSelection(null);
      setBugRef(t.key);
      if (!description.trim() || description === ticket?.description) setDescription(t.description);
      setDialog({ step: same && selection ? 2 : 1 });
    } catch (err) {
      setFetchError((err as Error).message);
    } finally {
      setFetching(false);
    }
  }

  function addFiles(files: FileList | File[]) {
    if (!project) return;
    for (const file of Array.from(files)) {
      const localId = `l${nextLocal++}`;
      setUploads((all) => [
        ...all,
        { localId, name: file.name, size: file.size, sent: 0, state: "uploading", error: "" },
      ]);
      const update = (patch: Partial<LocalUpload>) =>
        setUploads((all) => all.map((u) => (u.localId === localId ? { ...u, ...patch } : u)));
      uploadFile(project.key, file, (p) => update({ sent: p.sent })).then(
        (up) => update({ upload: up, state: "processing" }),
        (err: Error) => update({ state: "failed", error: err.message }),
      );
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
  }

  function removeUpload(item: LocalUpload) {
    setUploads((all) => all.filter((u) => u.localId !== item.localId));
    if (item.upload) {
      const id = item.upload.id;
      setUploadTicks((prev) => new Set([...prev].filter((k) => parsePickKey(k).id !== id)));
      api.removeUpload(id).catch(() => undefined);
    }
  }

  // Every ticked file, from the ticket and from your own uploads.
  const rows: Row[] = useMemo(() => {
    const out: Row[] = [];
    const sizeOf = (tree: FileTree, member: string) =>
      tree.tree ? (leaves(tree.tree).find((l) => l.id === member)?.size ?? 0) : 0;
    for (const u of uploads) {
      if (u.state !== "ready" || !u.tree?.tree) {
        out.push({
          key: u.localId,
          name: u.name,
          from: "Your file",
          size: u.size,
          status:
            u.state === "uploading"
              ? `Uploading ${Math.round((u.sent / Math.max(1, u.size)) * 100)}%`
              : u.state === "processing"
                ? "Looking inside…"
                : `Failed: ${u.error}`,
          remove: () => removeUpload(u),
        });
        continue;
      }
      const tree = u.tree;
      const root = tree.tree!;
      if (root.type === "file") {
        out.push({
          key: pickKey("upload", tree.id, ""),
          name: u.name,
          from: "Your file",
          size: root.size,
          status: root.locked ? root.why_text : undefined,
          remove: () => removeUpload(u),
        });
        continue;
      }
      const ticked = leaves(root).filter((l) => uploadTicks.has(pickKey("upload", tree.id, l.id)));
      out.push({
        key: `arc-${tree.id}`,
        name: u.name,
        from: `Your archive · ${ticked.length} of ${root.files} files ticked`,
        size: ticked.reduce((s, l) => s + l.size, 0),
        type: "archive",
        remove: () => removeUpload(u),
      });
      for (const leaf of ticked) {
        const key = pickKey("upload", tree.id, leaf.id);
        out.push({
          key,
          name: leaf.name,
          from: ["Your file", ...(pathTo(root, leaf.id) ?? [u.name])].join(" › "),
          size: sizeOf(tree, leaf.id),
          remove: () =>
            setUploadTicks((prev) => new Set([...prev].filter((k) => k !== key))),
        });
      }
    }
    if (ticket && selection) {
      for (const key of selection.ticks) {
        const { id, member } = parsePickKey(key);
        const tree = selection.trees[id];
        if (!tree?.tree) continue;
        const leaf = member === "" ? tree.tree : leaves(tree.tree).find((l) => l.id === member);
        if (!leaf) continue;
        const trail = member === "" ? [] : (pathTo(tree.tree, member) ?? [tree.name]);
        out.push({
          key,
          name: leaf.name,
          from: [`From ${ticket.key}`, ...trail].join(" › "),
          size: leaf.size,
          remove: () =>
            setSelection((s) => (s ? { ...s, ticks: s.ticks.filter((k) => k !== key) } : s)),
        });
      }
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uploads, uploadTicks, ticket, selection]);

  const files = rows.filter((r) => !r.status && r.type !== "archive");
  const totalBytes = files.reduce((s, r) => s + r.size, 0);
  const ownBytes = files.filter((r) => r.key.startsWith("upload|")).reduce((s, r) => s + r.size, 0);
  const busyUploads = uploads.some((u) => u.state === "uploading" || u.state === "processing");
  const lim: Limits | undefined = limits.data;
  const locked = project?.status === "locked";
  const logsOptional = agent === "fta";
  const chosen = uploads.find((u) => u.upload?.id === chooseUpload);

  async function start() {
    if (!project) return;
    setStarting(true);
    setError(null);
    try {
      const inv = await api.startInvestigation({
        project_key: project.key,
        ticket_id: ticket?.id ?? null,
        description,
        additional_request: request,
        agent,
        model_id: modelId || null,
        comment_ids: selection?.commentIds ?? [],
        files: files.map((r) => parsePickKey(r.key)),
      });
      startedHere(inv.id);
      reloadInvestigations();
      navigate(`/investigations/${inv.id}`);
    } catch (err) {
      setError((err as Error).message);
      setStarting(false);
    }
  }

  return (
    <main className="page narrow">
      <div className="page-head" style={{ alignItems: "baseline" }}>
        <h1>New investigation</h1>
        <span className="muted" style={{ fontSize: 14 }}>
          Add a {project ? TRACKER_LABELS[project.tracker_type] : "Jira or RTC"} ticket, your own
          log files, or both.{logsOptional && " An FTA can also start without logs."}
        </span>
      </div>

      <form className="ecard nform" aria-label="New investigation" onSubmit={(e) => e.preventDefault()}>
        <div className="ngrid">
          <div className="ncol">
            <label className="lbl" htmlFor="pj">
              Project <i aria-hidden="true">*</i>
            </label>
            <select id="pj" className="fld" value={projectKey} onChange={(e) => setProjectKey(e.target.value)}>
              {list.map((p) => (
                <option key={p.id} value={p.key}>
                  {p.name}
                  {p.status === "locked" ? " (locked)" : ""}
                </option>
              ))}
            </select>
            <span className="hint" title={project?.graph?.label}>
              {graphText(
                project?.graph,
                logsOptional
                  ? "No code graph yet: the agent works from the ticket, and from logs if you add them"
                  : "No code graph yet: the agent works from the logs only",
              )}
            </span>
          </div>
          <div className="ncol">
            <label className="lbl" htmlFor="bug">
              Bug ID <small>{project ? TRACKER_LABELS[project.tracker_type] : ""} ticket, optional</small>
            </label>
            <div style={{ display: "flex", gap: 8 }}>
              <input
                id="bug"
                className="fld mono"
                value={bugRef}
                placeholder={project?.tracker_type === "rtc" ? "48211 or a link" : `${project?.key ?? "ABC"}-123 or a link`}
                onChange={(e) => setBugRef(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && fetchTicket()}
                style={{ flex: "1 1 auto" }}
                disabled={locked}
              />
              <button
                type="button"
                className="ebtn dark"
                onClick={() => fetchTicket()}
                disabled={!bugRef.trim() || fetching || locked}
              >
                {fetching ? "Fetching…" : "Fetch details"}
              </button>
            </div>
            {fetchError ? (
              <span className="error">{fetchError}</span>
            ) : (
              <label className="hint nrun">
                <span>Run with</span>
                <select
                  className="mono msel"
                  aria-label="Model"
                  value={modelId}
                  onChange={(e) => setModelId(e.target.value)}
                >
                  {(models.data ?? []).map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </select>
                {project?.default_model?.id === modelId && <span>project default</span>}
                {!models.data?.length && <span className="error">No models yet: ask the LUMINA Admin.</span>}
              </label>
            )}
          </div>
        </div>

        {locked && (
          <div className="notice">
            <strong>{project?.name} is locked.</strong> New investigations can't start.
            {project?.locked_reason && <> Reason: {project.locked_reason}</>}
          </div>
        )}

        {ticket && (
          <div className="tstrip">
            <span className="mono" style={{ fontWeight: 600, fontSize: 13 }}>
              {ticket.key}
            </span>
            <strong style={{ fontWeight: 600 }}>{ticket.summary}</strong>
            <span className="muted">
              {selection ? selection.ticks.length : 0} files · {selection?.commentIds.length ?? 0} of{" "}
              {ticket.comments.length} comments
            </span>
            <button type="button" className="elk" onClick={() => setDialog({ step: selection ? 2 : 1 })}>
              {selection ? "Change selection" : "Pick files"}
            </button>
            <div className="tstrip-b">
              <InvestigatedBefore items={ticket.investigations} compact />
            </div>
          </div>
        )}

        <div className="ncol">
          <span className="lbl" id="aglbl">
            Agent <i aria-hidden="true">*</i> <small>decides what the report contains, and if logs are needed</small>
          </span>
          <div role="radiogroup" aria-labelledby="aglbl" className="agrid">
            {AGENTS.map((a) => (
              <button
                key={a.key}
                type="button"
                role="radio"
                aria-checked={agent === a.key}
                className={`agc${agent === a.key ? " on" : ""}`}
                onClick={() => setAgent(a.key)}
              >
                <span className="agr" aria-hidden="true" />
                <span style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
                  <b>
                    {AGENT_LABELS[a.key]}
                    {project?.default_agent === a.key && <small>project default</small>}
                  </b>
                  <small>{a.desc}</small>
                </span>
              </button>
            ))}
          </div>
        </div>

        <div className="ngrid2">
          <div className="ncol" style={{ minWidth: 0 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
              <span className="lbl" id="loglbl">
                Log {!logsOptional && <i aria-hidden="true">*</i>}{" "}
                <small>
                  {logsOptional && "optional for FTA · "}
                  {files.length} {files.length === 1 ? "input" : "inputs"} selected · {fmtBytes(totalBytes)}
                </small>
              </span>
              <button
                type="button"
                className="mini"
                onClick={() => fileInput.current?.click()}
                disabled={!project || locked}
              >
                <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M12 5v14M5 12h14" stroke="currentColor" strokeWidth="2" />
                </svg>
                Add files
              </button>
              <input
                ref={fileInput}
                type="file"
                multiple
                hidden
                onChange={(e) => {
                  if (e.target.files) addFiles(e.target.files);
                  e.target.value = "";
                }}
              />
            </div>
            <div role="list" aria-labelledby="loglbl" className="flist">
              {rows.map((r) => (
                <div role="listitem" className={`fr${r.type === "archive" ? " head" : ""}`} key={r.key}>
                  <KindIcon type={r.type ?? "file"} />
                  <span style={{ flex: "1 1 auto", minWidth: 0 }}>
                    <b title={r.name}>{r.name}</b>
                    <small title={r.from}>
                      <span>{r.from}</span>
                      <span>{` · ${fmtBytes(r.size)} · `}</span>
                      {r.status ? (
                        <span className={r.status.startsWith("Failed") ? "error" : "muted"} title={r.status}>
                          {r.status}
                        </span>
                      ) : r.type === "archive" ? (
                        <button
                          type="button"
                          className="elk"
                          onClick={() => setChooseUpload(r.key.slice(4))}
                        >
                          Choose files
                        </button>
                      ) : (
                        <span className="ok">Ready</span>
                      )}
                    </small>
                  </span>
                  <button type="button" className="rm" aria-label={`Remove ${r.name}`} title="Remove" onClick={r.remove}>
                    <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
                      <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="2" />
                    </svg>
                  </button>
                </div>
              ))}
              {!rows.length && (
                <div className="muted pad">
                  {logsOptional
                    ? "No files, and an FTA doesn't need any. If you have logs, add them: the agent checks the fault tree against them."
                    : "No files yet. Fetch a ticket or add your own files. Without logs, pick the FTA agent."}
                </div>
              )}
            </div>
            <div
              className={`drop${dragging ? " on" : ""}`}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              Drop log files or archives here, or use <strong>Add files</strong>
            </div>
            {lim && (
              <span className="hint">
                Up to {fmtBytes(lim.max_file_bytes)} per file and {fmtBytes(lim.max_investigation_bytes)} per
                investigation after unpacking. Archives are unpacked up to {lim.archive_max_depth} levels deep.
              </span>
            )}
          </div>

          <div className="ncol" style={{ minWidth: 0 }}>
            <label className="lbl" htmlFor="desc">
              Bug description <i aria-hidden="true">*</i>{" "}
              <small>{ticket ? "from the ticket, edit if needed" : "what goes wrong"}</small>
            </label>
            <textarea
              id="desc"
              className="fld"
              style={{ height: 130 }}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
            <label className="lbl" htmlFor="req" style={{ marginTop: 6 }}>
              Additional request <small>optional</small>
            </label>
            <textarea
              id="req"
              className="fld"
              placeholder="What should have happened, or where to look first"
              style={{ minHeight: 64, flex: "1 1 auto" }}
              value={request}
              onChange={(e) => setRequest(e.target.value)}
            />
            {error && <div className="error">{error}</div>}
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, marginTop: 6 }}>
              <span className="hint">
                Started by <strong style={{ color: "#1a1a1a" }}>{user}</strong>
                {busyUploads && " · waiting for your uploads"}
              </span>
              <button
                type="button"
                className="ebtn red go"
                disabled={
                  !project ||
                  locked ||
                  starting ||
                  busyUploads ||
                  (!files.length && !logsOptional) ||
                  !description.trim()
                }
                onClick={start}
              >
                {starting ? "Starting…" : "Start investigation"}
              </button>
            </div>
          </div>
        </div>
      </form>

      {dialog && ticket && project && lim && (
        <TicketDialog
          ticket={ticket}
          projectName={project.name}
          trackerLabel={TRACKER_LABELS[project.tracker_type]}
          ownBytes={ownBytes}
          limits={lim}
          initial={selection}
          startStep={dialog.step}
          onClose={() => setDialog(null)}
          onComplete={(sel, t) => {
            setSelection(sel);
            setTicket(t);
            setDialog(null);
          }}
        />
      )}
      {chosen?.tree && (
        <div className="tdlg-back" onMouseDown={(e) => e.target === e.currentTarget && setChooseUpload(null)}>
          <div role="dialog" aria-modal="true" aria-label={`Files in ${chosen.name}`} className="tdlg" style={{ maxWidth: 960 }}>
            <div className="tdlg-head">
              <h2 style={{ margin: 0, fontSize: 20 }}>Files in {chosen.name}</h2>
              <span className="muted" style={{ fontSize: 13.5 }}>
                Files that match {project?.name}'s rules, or look like logs, are ticked for you.
                Only ticked files go to the agent.
              </span>
            </div>
            <div className="tdlg-body">
              <FileTreeView
                trees={[chosen.tree]}
                ticked={uploadTicks}
                onChange={setUploadTicks}
                label={`Files in ${chosen.name}`}
              />
            </div>
            <div className="tdlg-foot">
              <span />
              <button type="button" className="ebtn red" onClick={() => setChooseUpload(null)}>
                Done
              </button>
            </div>
          </div>
        </div>
      )}
    </main>
  );
}
