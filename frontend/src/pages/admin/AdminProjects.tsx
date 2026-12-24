import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  AGENT_LABELS,
  TRACKER_LABELS,
  adminApi,
  type AdminProject,
  type AgentType,
  trackersApi,
  type ModelRef,
  type Tracker,
} from "../../api";
import { Dialog } from "../../components/Dialog";
import { TrackerSelect, trackerChange, trackerValue } from "../../components/TrackerSelect";
import { useAsync } from "../../useAsync";

const AGENT_HINTS: Record<AgentType, string> = {
  rca: "Root cause analysis. The lighter run.",
  rca_fta: "Builds and checks a fault tree first.",
  fta: "Fault tree only. Works without logs.",
};

function StatusTag({ p }: { p: AdminProject }) {
  if (p.status === "deleted")
    return <span className="tag fail">Deleted{p.keep_reports ? ", reports kept" : ""}</span>;
  if (p.status === "locked") return <span className="tag warn">Locked</span>;
  return <span className="tag ok">Active</span>;
}

function ProjectForm({
  project,
  models,
  trackers,
  onDone,
  onClose,
}: {
  project?: AdminProject;
  models: ModelRef[];
  trackers: Tracker[];
  onDone: () => void;
  onClose: () => void;
}) {
  const [key, setKey] = useState(project?.key ?? "");
  const [name, setName] = useState(project?.name ?? "");
  const [description, setDescription] = useState(project?.description ?? "");
  // For a new project: the only connection there is, else the admin chooses.
  const [tracker, setTracker] = useState(
    project ? trackerValue(project) : trackers.length === 1 ? trackers[0].id : "",
  );
  const [agent, setAgent] = useState<AgentType>(project?.default_agent ?? "rca");
  const [modelId, setModelId] = useState(project?.default_model?.id ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (project) {
        await adminApi.updateProject(project.id, {
          name,
          description,
          ...trackerChange(tracker),
          default_agent: agent,
          ...(modelId ? { default_model_id: modelId } : { clear_default_model: true }),
        });
      } else {
        await adminApi.createProject({
          key,
          name,
          description,
          ...trackerChange(tracker),
          default_agent: agent,
          default_model_id: modelId || null,
        });
      }
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog title={project ? `Edit ${project.name}` : "New project"} onClose={onClose}>
      <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="row">
          <label className="field">
            Name
            <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} />
          </label>
          <label className="field">
            Key
            <input
              value={key}
              onChange={(e) => setKey(e.target.value.toUpperCase())}
              disabled={!!project}
              required
              pattern="[A-Z][A-Z0-9]{1,15}"
              title="2 to 16 letters or digits, starting with a letter"
              className="mono"
            />
            <span className="hint">Short and fixed, e.g. SUZ. Can't be changed later.</span>
          </label>
        </div>
        <label className="field">
          Description
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={2}
            maxLength={4000}
          />
        </label>
        <div className="row">
          <label className="field">
            Tickets from
            <TrackerSelect trackers={trackers} value={tracker} onChange={setTracker} />
            <span className="hint">
              Address and login are kept on the page <Link to="/admin/trackers">Jira and RTC</Link>.
            </span>
          </label>
          <label className="field">
            Default model
            <select value={modelId} onChange={(e) => setModelId(e.target.value)}>
              <option value="">None yet</option>
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="field">
          Default agent
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8 }}>
            {(["rca", "rca_fta", "fta"] as AgentType[]).map((a) => (
              <label key={a} className={`choice${agent === a ? " on" : ""}`}>
                <input
                  type="radio"
                  name="agent"
                  checked={agent === a}
                  onChange={() => setAgent(a)}
                />
                <span>
                  {AGENT_LABELS[a]}
                  <small>
                    {AGENT_HINTS[a]}
                  </small>
                </span>
              </label>
            ))}
          </div>
        </div>
        {error && <div className="error">{error}</div>}
        <div className="dlg-actions">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn pri" disabled={busy || !name || !key || !tracker}>
            {project ? "Save" : "Create project"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function LockDialog({
  project,
  onDone,
  onClose,
}: {
  project: AdminProject;
  onDone: () => void;
  onClose: () => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog title={`Lock ${project.name}?`} onClose={onClose}>
      <p style={{ margin: 0, fontSize: 14 }}>
        Nobody can start or continue investigations in a locked project. Its reports stay readable.
        You can unlock it any time.
      </p>
      <label className="field">
        Reason (shown to users)
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
      </label>
      {error && <div className="error">{error}</div>}
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
        <button
          className="btn pri"
          onClick={() =>
            adminApi.lockProject(project.id, reason).then(onDone, (e: Error) => setError(e.message))
          }
        >
          Lock project
        </button>
      </div>
    </Dialog>
  );
}

function DeleteDialog({
  project,
  onDone,
  onClose,
}: {
  project: AdminProject;
  onDone: () => void;
  onClose: () => void;
}) {
  const [keep, setKeep] = useState<boolean | null>(null);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog title={`Delete ${project.name}?`} onClose={onClose}>
      <p style={{ margin: 0, fontSize: 14 }}>What should happen to its reports?</p>
      <label className={`choice${keep === true ? " on" : ""}`}>
        <input type="radio" name="keep" checked={keep === true} onChange={() => setKeep(true)} />
        <span>
          Keep the reports
          <small>Reports and their links stay readable. Nothing new can start.</small>
        </span>
      </label>
      <label className={`choice${keep === false ? " on" : ""}`}>
        <input type="radio" name="keep" checked={keep === false} onChange={() => setKeep(false)} />
        <span>
          Delete the reports too
          <small>Investigations, reports and their links are removed.</small>
        </span>
      </label>
      <label className="field">
        Type the key {project.key} to confirm
        <input value={typed} onChange={(e) => setTyped(e.target.value)} className="mono" />
      </label>
      {error && <div className="error">{error}</div>}
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
        <button
          className="btn danger"
          disabled={keep === null || typed.trim().toUpperCase() !== project.key}
          onClick={() =>
            adminApi
              .deleteProject(project.id, keep === true)
              .then(onDone, (e: Error) => setError(e.message))
          }
        >
          Delete project
        </button>
      </div>
    </Dialog>
  );
}

type Open =
  | { kind: "new" }
  | { kind: "edit" | "lock" | "delete"; project: AdminProject }
  | null;

export function AdminProjects() {
  const [showDeleted, setShowDeleted] = useState(false);
  const projects = useAsync(() => adminApi.projects(showDeleted), [showDeleted]);
  const models = useAsync(adminApi.models);
  const trackers = useAsync(trackersApi.list);
  const [open, setOpen] = useState<Open>(null);
  const [error, setError] = useState<string | null>(null);
  const enabledModels = (models.data ?? []).filter((m) => m.enabled);

  const done = () => {
    setOpen(null);
    projects.reload();
  };

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Projects</h1>
          <p>
            Each project has one Jira or RTC connection for its tickets, a default agent and a default
            model.
          </p>
        </div>
        <div style={{ display: "flex", gap: 14, alignItems: "center" }}>
          <label className="toggle">
            <input
              type="checkbox"
              checked={showDeleted}
              onChange={(e) => setShowDeleted(e.target.checked)}
            />
            Show deleted
          </label>
          <button className="btn pri" onClick={() => setOpen({ kind: "new" })}>
            New project
          </button>
        </div>
      </div>
      {(projects.error || trackers.error || error) && (
        <div className="error">{projects.error || trackers.error || error}</div>
      )}
      <section className="card scroll" aria-label="Projects">
        <table className="t">
          <thead>
            <tr>
              <th scope="col">Project</th>
              <th scope="col">Key</th>
              <th scope="col">Tickets from</th>
              <th scope="col">Default agent</th>
              <th scope="col">Default model</th>
              <th scope="col">Status</th>
              <th scope="col">
                <span className="sr">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {(projects.data ?? []).map((p) => (
              <tr key={p.id}>
                <th scope="row" className="long" style={{ fontWeight: 600 }}>
                  {p.name}
                  {p.locked_reason && (
                    <div className="muted" style={{ fontWeight: 400, fontSize: 12.5 }}>
                      {p.locked_reason}
                    </div>
                  )}
                </th>
                <td className="mono">{p.key}</td>
                <td className="long">
                  {p.tracker?.name ?? (
                    <span className="muted">{TRACKER_LABELS[p.tracker_type]}, not connected</span>
                  )}
                </td>
                <td className="nowrap">{AGENT_LABELS[p.default_agent]}</td>
                <td className="long">{p.default_model?.name ?? <span className="muted">None</span>}</td>
                <td>
                  <StatusTag p={p} />
                </td>
                <td>
                  <div className="row-acts">
                    {p.status !== "deleted" && (
                      <>
                        <button className="lk" onClick={() => setOpen({ kind: "edit", project: p })}>
                          Edit
                        </button>
                        <Link className="lk" to={`/admin/projects/${p.id}`}>
                          Tickets and files
                        </Link>
                        {p.status === "locked" ? (
                          <button
                            className="lk"
                            onClick={() =>
                              adminApi
                                .unlockProject(p.id)
                                .then(projects.reload, (e: Error) => setError(e.message))
                            }
                          >
                            Unlock
                          </button>
                        ) : (
                          <button className="lk" onClick={() => setOpen({ kind: "lock", project: p })}>
                            Lock
                          </button>
                        )}
                        <button
                          className="lk red"
                          onClick={() => setOpen({ kind: "delete", project: p })}
                        >
                          Delete
                        </button>
                      </>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {projects.data?.length === 0 && (
              <tr>
                <td colSpan={7} className="muted" style={{ padding: 24, textAlign: "center" }}>
                  No projects yet. Add the first one with New project.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
      {open?.kind === "new" && (
        <ProjectForm models={enabledModels} trackers={trackers.data ?? []} onDone={done} onClose={() => setOpen(null)} />
      )}
      {open?.kind === "edit" && (
        <ProjectForm
          project={open.project}
          models={enabledModels}
          trackers={trackers.data ?? []}
          onDone={done}
          onClose={() => setOpen(null)}
        />
      )}
      {open?.kind === "lock" && (
        <LockDialog project={open.project} onDone={done} onClose={() => setOpen(null)} />
      )}
      {open?.kind === "delete" && (
        <DeleteDialog project={open.project} onDone={done} onClose={() => setOpen(null)} />
      )}
    </>
  );
}
