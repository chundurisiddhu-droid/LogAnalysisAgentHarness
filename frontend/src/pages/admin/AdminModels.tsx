import { useState, type FormEvent } from "react";
import { adminApi, type LlmModel } from "../../api";
import { Dialog } from "../../components/Dialog";
import { useAsync } from "../../useAsync";

const fmt = (n: number) => n.toLocaleString("en-US");

function ModelForm({
  model,
  onDone,
  onClose,
}: {
  model?: LlmModel;
  onDone: () => void;
  onClose: () => void;
}) {
  const [name, setName] = useState(model?.name ?? "");
  const [deployment, setDeployment] = useState(model?.deployment ?? "");
  const [windowSize, setWindowSize] = useState(String(model?.context_window ?? 400000));
  const [soft, setSoft] = useState(String(model?.soft_limit_tokens ?? 250000));
  const [hard, setHard] = useState(String(model?.hard_limit_tokens ?? 275000));
  const [enabled, setEnabled] = useState(model?.enabled ?? true);
  const [notes, setNotes] = useState(model?.notes ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body = {
      name,
      deployment,
      context_window: Number(windowSize),
      soft_limit_tokens: Number(soft),
      hard_limit_tokens: Number(hard),
      enabled,
      notes,
    };
    try {
      if (model) await adminApi.updateModel(model.id, body);
      else await adminApi.createModel(body);
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog title={model ? `Edit ${model.name}` : "Add a model"} onClose={onClose}>
      <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div className="row">
          <label className="field">
            Name shown to users
            <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} />
          </label>
          <label className="field">
            Deployment at the LLM proxy
            <input
              value={deployment}
              onChange={(e) => setDeployment(e.target.value)}
              required
              className="mono"
              maxLength={200}
            />
          </label>
        </div>
        <label className="field">
          Context window (tokens)
          <input
            type="number"
            min={8000}
            value={windowSize}
            onChange={(e) => setWindowSize(e.target.value)}
            required
          />
        </label>
        <div className="row">
          <label className="field">
            Soft limit (tokens)
            <input type="number" min={4000} value={soft} onChange={(e) => setSoft(e.target.value)} />
            <span className="hint">The agent is asked to save notes and compact.</span>
          </label>
          <label className="field">
            Hard limit (tokens)
            <input type="number" min={4000} value={hard} onChange={(e) => setHard(e.target.value)} />
            <span className="hint">Compaction happens anyway. Must fit the window.</span>
          </label>
        </div>
        <label className="field">
          Notes
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} />
        </label>
        <label className="toggle">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
          Users can pick this model
        </label>
        {error && <div className="error">{error}</div>}
        <div className="dlg-actions">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn pri" disabled={busy}>
            {model ? "Save" : "Add model"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

export function AdminModels() {
  const models = useAsync(adminApi.models);
  const [open, setOpen] = useState<{ model?: LlmModel } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const done = () => {
    setOpen(null);
    models.reload();
  };

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Models and limits</h1>
          <p>
            Models behind the company's LLM proxy. Each project has a default; users can switch to
            any enabled model.
          </p>
        </div>
        <button className="btn pri" onClick={() => setOpen({})}>
          Add a model
        </button>
      </div>
      {(models.error || error) && <div className="error">{models.error || error}</div>}
      <section className="card scroll" aria-label="Models">
        <table className="t">
          <thead>
            <tr>
              <th scope="col">Model</th>
              <th scope="col">Deployment</th>
              <th scope="col" className="num">
                Context window
              </th>
              <th scope="col" className="num">
                Soft limit
              </th>
              <th scope="col" className="num">
                Hard limit
              </th>
              <th scope="col">Status</th>
              <th scope="col">
                <span className="sr">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {(models.data ?? []).map((m) => (
              <tr key={m.id}>
                <th scope="row" style={{ fontWeight: 600 }}>
                  {m.name}
                  {m.notes && (
                    <div className="muted" style={{ fontWeight: 400, fontSize: 12.5 }}>
                      {m.notes}
                    </div>
                  )}
                </th>
                <td className="mono">{m.deployment}</td>
                <td className="num">{fmt(m.context_window)}</td>
                <td className="num">{fmt(m.soft_limit_tokens)}</td>
                <td className="num">{fmt(m.hard_limit_tokens)}</td>
                <td>
                  {m.enabled ? (
                    <span className="tag ok">Enabled</span>
                  ) : (
                    <span className="tag old">Disabled</span>
                  )}
                </td>
                <td style={{ whiteSpace: "nowrap", display: "flex", gap: 12 }}>
                  <button className="lk" onClick={() => setOpen({ model: m })}>
                    Edit
                  </button>
                  <button
                    className="lk"
                    onClick={() =>
                      adminApi
                        .updateModel(m.id, { enabled: !m.enabled })
                        .then(models.reload, (e: Error) => setError(e.message))
                    }
                  >
                    {m.enabled ? "Disable" : "Enable"}
                  </button>
                </td>
              </tr>
            ))}
            {models.data?.length === 0 && (
              <tr>
                <td colSpan={7} className="muted" style={{ padding: 24, textAlign: "center" }}>
                  No models yet. Add the models the LLM proxy offers.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
      {open && <ModelForm model={open.model} onDone={done} onClose={() => setOpen(null)} />}
    </>
  );
}
