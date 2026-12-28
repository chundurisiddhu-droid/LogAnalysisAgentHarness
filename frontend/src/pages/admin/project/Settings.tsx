import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { adminApi, decisionApi, type AdminProject } from "../../../api";
import { Dialog } from "../../../components/Dialog";
import { useAsync } from "../../../useAsync";
import { MODE_TEXT } from "../AdminDecision";

function Basics({ project, onSaved }: { project: AdminProject; onSaved: () => void }) {
  const models = useAsync(adminApi.models);
  const decision = useAsync(decisionApi.get);
  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description ?? "");
  const [agentChoice, setAgentChoice] = useState(project.agent_choice);
  const [modelId, setModelId] = useState(project.default_model?.id ?? "");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const mode = decision.data?.model_id && decision.data.projects.find((p) => p.id === project.id)?.mode;
  // The model it has stays in the list, also when nobody can pick it any more.
  const options = (models.data ?? []).filter((m) => m.enabled || m.id === modelId);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      await adminApi.updateProject(project.id, {
        name,
        description,
        agent_choice: agentChoice,
        ...(modelId ? { default_model_id: modelId } : { clear_default_model: true }),
      });
      onSaved();
      setMsg({ ok: true, text: "Saved." });
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card pad" onSubmit={submit} aria-labelledby="set-h">
      <h2 id="set-h">Basics</h2>
      <div className="two one">
        <label className="field">
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} />
        </label>
        <label className="field">
          Key
          <input className="mono" value={project.key} disabled />
          <span className="hint">Can't be changed.</span>
        </label>
      </div>
      <label className="field">
        Description
        <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={2} maxLength={4000} />
      </label>
      <label className="field half">
        Model
        <select value={modelId} onChange={(e) => setModelId(e.target.value)}>
          <option value="">None: people pick one each time</option>
          {options.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
              {!m.enabled && " (switched off)"}
            </option>
          ))}
        </select>
        <span className="hint">People can pick another one.</span>
      </label>
      <label className={`choice${agentChoice ? " on" : ""}`}>
        <input type="checkbox" checked={agentChoice} onChange={(e) => setAgentChoice(e.target.checked)} />
        <span>
          Let people pick an older agent
          <small>
            To compare RCA, RCA + FTA and FTA with the one flow on tickets you have solved. Off: LUMINA picks the stages
            from the files, and nobody chooses a method.
          </small>
        </span>
      </label>
      <p className="sub">
        Leave out results that don't help: {mode ? MODE_TEXT[mode] : "Off"}. You change that where its numbers are, under{" "}
        <Link to="/admin/models/decision">Decision model</Link>.
      </p>
      {msg && (
        <div className={`trk-result ${msg.ok ? "ok" : "fail"}`} role="status">
          {msg.text}
        </div>
      )}
      <div className="dlg-actions">
        <button type="submit" className="btn pri" disabled={busy || !name.trim()}>
          Save
        </button>
      </div>
    </form>
  );
}

function LockDialog({ project, onDone, onClose }: { project: AdminProject; onDone: () => void; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog title={`Lock ${project.name}?`} onClose={onClose}>
      <p className="dlg-p">
        Nobody can start or continue investigations in a locked project. Its reports stay readable. You can unlock it
        any time.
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
          onClick={() => adminApi.lockProject(project.id, reason).then(onDone, (e: Error) => setError(e.message))}
        >
          Lock project
        </button>
      </div>
    </Dialog>
  );
}

function DeleteDialog({ project, onDone, onClose }: { project: AdminProject; onDone: () => void; onClose: () => void }) {
  const [keep, setKeep] = useState<boolean | null>(null);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog title={`Delete ${project.name}?`} onClose={onClose}>
      <p className="dlg-p">What should happen to its reports?</p>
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
            adminApi.deleteProject(project.id, keep === true).then(onDone, (e: Error) => setError(e.message))
          }
        >
          Delete project
        </button>
      </div>
    </Dialog>
  );
}

/** A project's name and how its investigations start, and the two ways to stop using it. */
export function Settings({ project, onSaved }: { project: AdminProject; onSaved: () => void }) {
  const [open, setOpen] = useState<"lock" | "delete" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();
  const locked = project.status === "locked";
  return (
    <div className="pr-two settings">
      <Basics project={project} onSaved={onSaved} />
      <section className="card stop" aria-labelledby="stop-h">
        <h2 id="stop-h">Stop using this project</h2>
        <div className="stop-row">
          <span>
            <b>{locked ? "Unlock" : "Lock"}</b>
            <span className="sub">
              {locked
                ? `Nobody can start an investigation now.${project.locked_reason ? ` Reason: ${project.locked_reason}` : ""}`
                : "Nobody can start or continue an investigation. Reports stay readable."}
            </span>
          </span>
          <button
            className="btn"
            onClick={() =>
              locked
                ? adminApi.unlockProject(project.id).then(onSaved, (e: Error) => setError(e.message))
                : setOpen("lock")
            }
          >
            {locked ? "Unlock" : "Lock"}
          </button>
        </div>
        <div className="stop-row">
          <span>
            <b>Delete</b>
            <span className="sub">You choose whether its reports stay readable.</span>
          </span>
          <button className="btn red" onClick={() => setOpen("delete")}>
            Delete
          </button>
        </div>
        {error && <div className="error">{error}</div>}
      </section>
      {open === "lock" && (
        <LockDialog
          project={project}
          onDone={() => {
            setOpen(null);
            onSaved();
          }}
          onClose={() => setOpen(null)}
        />
      )}
      {open === "delete" && (
        <DeleteDialog project={project} onDone={() => navigate("/admin/projects")} onClose={() => setOpen(null)} />
      )}
    </div>
  );
}
