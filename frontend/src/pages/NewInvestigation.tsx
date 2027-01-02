import { useEffect, useMemo, useRef, useState, type DragEvent, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  AGENT_LABELS,
  TRACKER_LABELS,
  api,
  type AgentType,
  type FileTree,
  type Limits,
  type OlderAgent,
  type Ticket,
  type TreeNode,
} from "../api";
import { useShell } from "../components/AppShell";
import { ChooseFiles } from "../components/ChooseFiles";
import { AskFeedback } from "../components/Feedback";
import { KindIcon, leaves, parsePickKey, pickKey } from "../components/FileTree";
import { GoodRunMark } from "../components/GoodRun";
import { graphText } from "../components/GraphLine";
import { SoftwarePicker, chosenSoftware } from "../components/SoftwarePicker";
import { InvestigatedBefore, TicketDialog, type TicketSelection } from "../components/TicketDialog";
import { count, fmtBytes } from "../format";
import { useUserName } from "../identity";
import { startedHere } from "../starting/watch";
import { useAsync } from "../useAsync";
import { uploadStatus, useUploads } from "../useUploads";

/** The agents of earlier releases, for projects whose admin lets people compare them with the one flow. */
const OLDER: { key: OlderAgent; desc: string }[] = [
  { key: "rca", desc: "Finds the cause in the logs and the code. No fault tree. Needs logs." },
  { key: "rca_fta", desc: "Finds the cause, and builds a fault tree of every possible one. Needs logs." },
  { key: "fta", desc: "Builds the fault tree only, from the ticket and the code. Works without logs." },
];

interface Row {
  key: string;
  name: string;
  from: string;
  size: number;
  remove: () => void;
  status?: string;
  type?: TreeNode["type"];
  /** It came with "Add good run". */
  good?: boolean;
}

function pathTo(node: TreeNode, id: string, trail: string[] = []): string[] | null {
  if (node.id === id) return trail;
  for (const child of node.children) {
    const found = pathTo(child, id, node.type === "file" ? trail : [...trail, node.name.replace(/\/$/, "")]);
    if (found) return found;
  }
  return null;
}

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
  // Also when the address names a project that isn't there (any more).
  useEffect(() => {
    if (!project && list.length) {
      setProjectKey((list.find((p) => p.status === "active") ?? list[0]).key);
    }
  }, [list, project]);

  const [bugRef, setBugRef] = useState("");
  const [fetching, setFetching] = useState(false);
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [selection, setSelection] = useState<TicketSelection | null>(null);
  const [dialog, setDialog] = useState<null | { step: 1 | 2 }>(null);
  const mine = useUploads(project?.key);
  const { items: uploads, ticks: uploadTicks, setTicks: setUploadTicks, add: addFiles, remove: removeUpload } = mine;
  const [chooseUpload, setChooseUpload] = useState<string | null>(null);
  const [description, setDescription] = useState("");
  const [request, setRequest] = useState("");
  const [agent, setAgent] = useState<AgentType>("flow");
  const [picked, setPicked] = useState("");
  const [softwareId, setSoftwareId] = useState<string | null>(null); // chosen by hand
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const picksGood = useRef(false); // "Add good run" opened the file picker
  const [marks, setMarks] = useState<Record<string, boolean>>({}); // "Good run" clicked, by the row's key
  const [dragging, setDragging] = useState(false);

  // A new project starts a new form: its own ticket, files and model. What was typed by hand stays.
  const current = useRef(projectKey);
  useEffect(() => {
    if (current.current !== projectKey) {
      setBugRef("");
      setPicked("");
      if (ticket && description === ticket.description) setDescription("");
    }
    current.current = projectKey;
    setFetching(false);
    setTicket(null);
    setSelection(null);
    mine.clear();
    setMarks({});
    setFetchError(null);
    setError(null);
    setAgent("flow");
    setSoftwareId(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectKey]);
  // The project's own model until somebody picks another, whichever list comes first.
  const usable = (id?: string) => (id && (!models.data || models.data.some((m) => m.id === id)) ? id : "");
  const modelId = picked || usable(project?.default_model?.id) || models.data?.[0]?.id || "";

  async function fetchTicket(e?: FormEvent) {
    e?.preventDefault();
    if (!project || !bugRef.trim()) return;
    setFetching(true);
    setFetchError(null);
    try {
      const t = await api.fetchTicket(project.key, bugRef.trim());
      if (current.current !== project.key) return; // another project was chosen in the meantime
      const same = ticket?.id === t.id;
      setTicket(t);
      if (!same) setSelection(null);
      setBugRef(t.key);
      if (!description.trim() || description === ticket?.description) setDescription(t.description);
      setDialog({ step: same && selection ? 2 : 1 });
    } catch (err) {
      if (current.current === project.key) setFetchError((err as Error).message);
    } finally {
      if (current.current === project.key) setFetching(false);
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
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
          from: u.parts ? `Your split zip, ${u.parts} parts` : "Your file",
          size: u.size,
          status: uploadStatus(u),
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
          good: u.good,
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
          good: u.good,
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
  const isGood = (r: Row) => marks[r.key] ?? r.good ?? false;
  const goodFiles = files.filter(isGood);
  const others = files.length - goodFiles.length;
  const onlyGood = files.length > 0 && !others;
  const totalBytes = files.reduce((s, r) => s + r.size, 0);
  const ownBytes = files.filter((r) => r.key.startsWith("upload|")).reduce((s, r) => s + r.size, 0);
  const lim: Limits | undefined = limits.data;
  // Without one of these the form can't work, so it says what went wrong.
  const missing = [projects, models, limits].find((x) => !x.data && x.error)?.error;
  const locked = project?.status === "locked";
  const oneFlow = agent === "flow";
  const logsOptional = oneFlow || agent === "fta";
  const chosen = uploads.find((u) => u.upload?.id === chooseUpload);
  // The code graphs of several software versions, when people can choose one.
  const versions = project?.graphs ?? [];
  const software = chosenSoftware(versions, project?.graph ?? null, ticket, softwareId);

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
        ...(!oneFlow && { agent }),
        model_id: modelId || null,
        comment_ids: selection?.commentIds ?? [],
        files: files.map((r) => ({ ...parsePickKey(r.key), ...(isGood(r) && { good_run: true }) })),
        ...(software && { graph_version_id: software.id }),
      });
      startedHere(inv.id);
      reloadInvestigations();
      navigate(`/investigations/${inv.id}`);
    } catch (err) {
      setError((err as Error).message);
      setStarting(false);
      if (software) projects.reload(); // perhaps someone took this version out
    }
  }

  const comparedWith =
    others === 1
      ? `compared with ${files.find((r) => !isGood(r))!.name}`
      : others
        ? `compared with the ${others} others`
        : "nothing to compare with yet";
  const pickFiles = (good: boolean) => {
    picksGood.current = good;
    fileInput.current?.click();
  };
  const fileRow = (r: Row, good: boolean) => (
    <div role="listitem" className={`fr${r.type === "archive" ? " head" : ""}${good ? " gr-good" : ""}`} key={r.key}>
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
            <button type="button" className="elk" onClick={() => setChooseUpload(r.key.slice(4))}>
              Choose files
            </button>
          ) : good ? (
            <span>{comparedWith}</span>
          ) : (
            <span className="ok">Ready</span>
          )}
        </small>
      </span>
      {!r.status && r.type !== "archive" && (
        <GoodRunMark name={r.name} on={good} onChange={(on) => setMarks((m) => ({ ...m, [r.key]: on }))} />
      )}
      <button type="button" className="rm" aria-label={`Remove ${r.name}`} title="Remove" onClick={r.remove}>
        <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="2" />
        </svg>
      </button>
    </div>
  );

  return (
    <main className="page narrow">
      <div className="page-head" style={{ alignItems: "baseline" }}>
        <h1>New investigation</h1>
        <span className="muted" style={{ fontSize: 14 }}>
          Add a {project ? TRACKER_LABELS[project.tracker_type] : "Jira or RTC"} ticket, your own
          log files, or both.
        </span>
      </div>

      <form className="ecard nform" aria-label="New investigation" onSubmit={(e) => e.preventDefault()}>
        {missing && (
          <div className="error" role="alert">
            {missing}{" "}
            <button
              type="button"
              className="elk"
              onClick={() => [projects, models, limits].forEach((x) => x.error && x.reload())}
            >
              Try again
            </button>
          </div>
        )}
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
            {versions.length > 0 ? (
              <span className="hint">Code graphs of {versions.length} software versions</span>
            ) : (
              <span className="hint">
                {project &&
                  graphText(
                    project.graph,
                    logsOptional
                      ? "No code graph yet: the agent works from the ticket, and from logs if you add them"
                      : "No code graph yet: the agent works from the logs only",
                  )}
                {!projects.data && !projects.error && "Loading…"}
                {projects.data?.length === 0 && "No projects yet: ask the LUMINA Admin."}
              </span>
            )}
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
                  onChange={(e) => setPicked(e.target.value)}
                >
                  {(models.data ?? []).map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </select>
                {project?.default_model?.id === modelId && <span>project default</span>}
                {models.data?.length === 0 && <span className="error">No models yet: ask the LUMINA Admin.</span>}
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

        {versions.length > 0 && (
          <SoftwarePicker
            versions={versions}
            value={software}
            ticket={ticket}
            byHand={!!softwareId && software?.id === softwareId}
            onPick={setSoftwareId}
            disabled={locked}
          />
        )}

        {project?.agent_choice && (
          <label className="hint nrun">
            <span>Agent</span>
            <select
              className="msel"
              value={agent}
              onChange={(e) => setAgent(e.target.value as AgentType)}
              title="Your admin lets you pick an older agent, to compare it with the one flow"
            >
              <option value="flow">{AGENT_LABELS.flow}</option>
              {OLDER.map((a) => (
                <option key={a.key} value={a.key}>
                  {AGENT_LABELS[a.key]} (older)
                </option>
              ))}
            </select>
            {!oneFlow && <span>{OLDER.find((a) => a.key === agent)?.desc}</span>}
          </label>
        )}

        <div className="ngrid2">
          <div className="ncol" style={{ minWidth: 0 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
              <span className="lbl" id="loglbl">
                Log {!logsOptional && <i aria-hidden="true">*</i>}{" "}
                <small>
                  {logsOptional && "optional · "}
                  {count(others, "input")}{" "}
                  {goodFiles.length ? `+ ${count(goodFiles.length, "good run")}` : "selected"} · {fmtBytes(totalBytes)}
                </small>
              </span>
              <span className="gr-add">
                {[false, true].map((good) => (
                  <button
                    key={String(good)}
                    type="button"
                    className="mini"
                    title={good ? "A log of the same steps, from a run that worked" : undefined}
                    onClick={() => pickFiles(good)}
                    disabled={!project || locked}
                  >
                    <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
                      <path d="M12 5v14M5 12h14" stroke="currentColor" strokeWidth="2" />
                    </svg>
                    {good ? "Add good run" : "Add files"}
                  </button>
                ))}
              </span>
              <input
                ref={fileInput}
                type="file"
                multiple
                hidden
                onChange={(e) => {
                  if (e.target.files) addFiles(e.target.files, undefined, picksGood.current);
                  e.target.value = "";
                }}
              />
            </div>
            <div role="list" aria-labelledby="loglbl" className="flist">
              {rows.filter((r) => !goodFiles.includes(r)).map((r) => fileRow(r, false))}
              {goodFiles.length > 0 && (
                <div className="gr-gh">
                  <b>Good run</b> It worked here. LUMINA compares the other logs with it.
                </div>
              )}
              {goodFiles.map((r) => fileRow(r, true))}
              {!rows.length && (
                <div className="muted pad">
                  {logsOptional
                    ? "No files yet. With a log of the failure LUMINA finds where it went wrong. Without one it works from the ticket and the code, and the report says which logs to collect."
                    : `No files yet. ${AGENT_LABELS[agent]} needs a log of the failure.`}
                </div>
              )}
            </div>
            {onlyGood && oneFlow ? (
              <span className="gr-tip">
                Every file is marked as a good run. If you have a log with the problem, add it too, now or later.
              </span>
            ) : onlyGood ? (
              <span className="error" role="alert">
                Every file is marked as a good run. Add a log with the problem too.
              </span>
            ) : goodFiles.length > 0 ? (
              <span className="gr-tip">
                The good run can be from another day or another bench. If something was different in it, say so in the
                additional request.
              </span>
            ) : (
              files.length > 0 && (
                <span className="gr-tip">
                  Do you have a log where it worked? Mark it as <b>Good run</b>, and LUMINA looks for the first place
                  where the two differ.
                </span>
              )
            )}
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
              Additional request <small>optional, LUMINA follows it</small>
            </label>
            <textarea
              id="req"
              className="fld"
              placeholder={
                goodFiles.length
                  ? "What should have happened, how to check it, what not to use, or what was different in the good run"
                  : "What should have happened, how to check it, or what not to use. Or: no report, just the analysis"
              }
              style={{ minHeight: 64, flex: "1 1 auto" }}
              value={request}
              onChange={(e) => setRequest(e.target.value)}
            />
            {error && <div className="error">{error}</div>}
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, marginTop: 6 }}>
              <span className="hint">
                Started by <strong style={{ color: "#1a1a1a" }}>{user}</strong>
                {mine.busy && " · waiting for your uploads"}
              </span>
              <button
                type="button"
                className="ebtn red go"
                disabled={
                  !project ||
                  locked ||
                  starting ||
                  fetching ||
                  mine.busy ||
                  (!files.length && !logsOptional) ||
                  (onlyGood && !oneFlow) ||
                  (versions.length > 0 && !software) ||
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
      <AskFeedback busy={!!(bugRef || ticket || uploads.length || description || request)} />
      {chosen?.tree && (
        <ChooseFiles
          tree={chosen.tree}
          name={chosen.name}
          projectName={project?.name ?? "the project"}
          ticked={uploadTicks}
          onChange={setUploadTicks}
          onClose={() => setChooseUpload(null)}
        />
      )}
    </main>
  );
}
