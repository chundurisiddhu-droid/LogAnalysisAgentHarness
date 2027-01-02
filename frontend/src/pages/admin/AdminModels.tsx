import { useState, type FormEvent } from "react";
import { Navigate, useParams } from "react-router-dom";
import { adminApi, endpointsApi, type LlmEndpoint, type LlmModel, type ModelEffort } from "../../api";
import { Dialog } from "../../components/Dialog";
import { Tabs } from "../../components/Tabs";
import { calledAt } from "../../llmAddress";
import { useAsync } from "../../useAsync";
import { AdminDecision } from "./AdminDecision";
import { Endpoints } from "./AdminEndpoints";
import { useAdminHome } from "./AdminLayout";

const fmt = (n: number) => n.toLocaleString("en-US");

const EFFORTS: { value: ModelEffort; text: string }[] = [
  { value: "", text: "Model's own default (nothing is sent)" },
  { value: "none", text: "none: no thinking (GPT models only)" },
  { value: "low", text: "low: quickest and cheapest" },
  { value: "medium", text: "medium" },
  { value: "high", text: "high: hard debugging" },
  { value: "xhigh", text: "xhigh: long agent runs" },
  { value: "max", text: "max: slowest and most expensive" },
];

/** In the form, a model that is called nowhere. */
const DEMO = "demo";

function ModelForm({
  model,
  endpoints,
  onDone,
  onClose,
}: {
  model?: LlmModel;
  endpoints: LlmEndpoint[];
  onDone: () => void;
  onClose: () => void;
}) {
  const [name, setName] = useState(model?.name ?? "");
  const [deployment, setDeployment] = useState(model?.deployment ?? "");
  // Where logs go is a choice: nothing is chosen in advance when there are several.
  const [where, setWhere] = useState(
    model?.provider === "demo" ? DEMO : (model?.endpoint_id ?? (!model && endpoints.length === 1 ? endpoints[0].id : "")),
  );
  const provider = where === DEMO ? ("demo" as const) : ("proxy" as const);
  const endpoint_id = where === DEMO ? null : where || null;
  const [windowSize, setWindowSize] = useState(String(model?.context_window ?? 400000));
  const [soft, setSoft] = useState(String(model?.soft_limit_tokens ?? 250000));
  const [hard, setHard] = useState(String(model?.hard_limit_tokens ?? 275000));
  const [enabled, setEnabled] = useState(model?.enabled ?? true);
  const [notes, setNotes] = useState(model?.notes ?? "");
  const [chosen, setChosen] = useState<ModelEffort>(model?.effort ?? "");
  const at = endpoints.find((e) => e.id === where);
  const claude = at?.api_style === "anthropic";
  const url = at && calledAt(at.api_style, at.base_url, at.api_version, deployment);
  const effort = claude && chosen === "none" ? "" : chosen;
  const [tried, setTried] = useState<{ ok: boolean; message: string; of: string } | null>(null);
  const [trying, setTrying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body = {
      name,
      deployment,
      provider,
      endpoint_id,
      context_window: Number(windowSize),
      soft_limit_tokens: Number(soft),
      hard_limit_tokens: Number(hard),
      enabled,
      notes,
      effort,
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

  // An answer counts only for what was tried.
  const now = JSON.stringify([where, deployment.trim(), effort]);

  async function tryIt() {
    setTrying(true);
    setTried(null);
    try {
      const r = await adminApi.tryModel({ deployment: deployment.trim(), provider, endpoint_id, effort });
      setTried({ ...r, of: now });
    } catch (err) {
      setTried({ ok: false, message: (err as Error).message, of: now });
    } finally {
      setTrying(false);
    }
  }

  return (
    <Dialog title={model ? `Edit ${model.name}` : "Add a model"} onClose={onClose}>
      <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <label className="field">
          Name shown to users
          <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} />
        </label>
        <div className="row">
          <label className="field">
            Endpoint
            <select value={where} onChange={(e) => setWhere(e.target.value)} required>
              {(where === "" || endpoints.length === 0) && <option value="">Choose one</option>}
              {endpoints.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.name}
                </option>
              ))}
              <option value={DEMO}>Demo: scripted steps, no LLM</option>
            </select>
            {endpoints.length === 0 && (
              <span className="hint">There is none yet. Add one first, on the tab Endpoints.</span>
            )}
          </label>
          <label className="field">
            Deployment there
            <input
              value={deployment}
              onChange={(e) => setDeployment(e.target.value)}
              required
              className="mono"
              maxLength={200}
            />
          </label>
        </div>
        {url && (
          <p className="ep-url">
            LUMINA calls <span className="mono">{url}</span>
          </p>
        )}
        {provider === "proxy" && (
          <div className="effort">
            <div className="effort-pick">
              <label className="field">
                Effort level
                <select value={effort} onChange={(e) => setChosen(e.target.value as ModelEffort)}>
                  {EFFORTS.filter((o) => !claude || o.value !== "none").map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.text}
                    </option>
                  ))}
                </select>
              </label>
              <button type="button" className="btn" onClick={tryIt} disabled={trying || !where || !deployment.trim()}>
                {trying ? "Testing…" : "Test"}
              </button>
            </div>
            <p className="hint">
              How long the model thinks before it answers. Higher levels cost more. Used for every call to
              this model: investigations, sub-agents, and the decision model if it uses this one. Not every
              model has every level, so press Test.
            </p>
            {tried && tried.of === now && (
              <div className={`effort-tried ${tried.ok ? "ok" : "fail"}`} role="status">
                {tried.message}
              </div>
            )}
          </div>
        )}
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

const PARTS = [
  { part: "", name: "Models" },
  { part: "endpoints", name: "Endpoints" },
  { part: "limits", name: "Long investigations" },
  { part: "decision", name: "Decision model" },
];

/** /admin/models and its tabs: the models, how LUMINA reaches them, and how it saves their context. */
export function AdminModels() {
  const { part = "" } = useParams();
  const models = useAsync(adminApi.models);
  const endpoints = useAsync(endpointsApi.list);
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<{ model?: LlmModel } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { reload } = useAdminHome();
  const changed = () => {
    models.reload();
    endpoints.reload();
    reload();
  };

  // Until 0.47 there was one endpoint, the LLM proxy.
  if (part === "proxy") return <Navigate to="/admin/models/endpoints" replace />;
  if (!PARTS.some((p) => p.part === part)) return <Navigate to="/admin/models" replace />;
  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Models</h1>
          <p>
            {part === "endpoints"
              ? "Where LUMINA reaches the models. Enter each address and its key once here. Each model then belongs to one endpoint."
              : "The models that LUMINA can use. Each project has one that it starts with; people can switch to any model that is enabled."}
          </p>
        </div>
        {part === "" && (
          <button className="btn pri" onClick={() => setOpen({})} disabled={!endpoints.data}>
            Add a model
          </button>
        )}
        {part === "endpoints" && (
          <button className="btn pri" onClick={() => setAdding(true)} disabled={!endpoints.data}>
            Add an endpoint
          </button>
        )}
      </div>
      <Tabs
        label="Parts of this page"
        tabs={PARTS.map((p) => ({ to: `/admin/models${p.part && `/${p.part}`}`, name: p.name }))}
      />
      {(models.error || endpoints.error || error) && (
        <div className="error">{models.error || endpoints.error || error}</div>
      )}
      {part === "endpoints" && endpoints.data && (
        <Endpoints
          endpoints={endpoints.data}
          adding={adding}
          closeAdding={() => setAdding(false)}
          changed={changed}
        />
      )}
      {part === "limits" && <HarnessCard />}
      {part === "decision" && <AdminDecision />}
      {part === "" && (
        <section className="card scroll" aria-label="Models">
          <table className="t">
            <thead>
              <tr>
                <th scope="col">Model</th>
                <th scope="col">Endpoint</th>
                <th scope="col">Deployment</th>
                <th scope="col">Effort</th>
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
                  <th scope="row" className="long" style={{ fontWeight: 600 }}>
                    {m.name}
                    {m.notes && (
                      <div className="muted" style={{ fontWeight: 400, fontSize: 12.5 }}>
                        {m.notes}
                      </div>
                    )}
                  </th>
                  <td className="long">
                    {m.provider === "demo" ? (
                      <span className="tag warn">Demo</span>
                    ) : m.endpoint_id ? (
                      endpoints.data?.find((e) => e.id === m.endpoint_id)?.name
                    ) : (
                      <span className="tag fail">None yet</span>
                    )}
                  </td>
                  <td className="mono long wide">{m.deployment}</td>
                  <td>
                    {m.effort ? <span className="tag level">{m.effort}</span> : <span className="muted">Default</span>}
                  </td>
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
                  <td>
                    <div className="row-acts">
                      <button className="lk" onClick={() => setOpen({ model: m })} disabled={!endpoints.data}>
                        Edit
                      </button>
                      <button
                        className="lk"
                        onClick={() =>
                          adminApi
                            .updateModel(m.id, { enabled: !m.enabled })
                            .then(changed, (e: Error) => setError(e.message))
                        }
                      >
                        {m.enabled ? "Disable" : "Enable"}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
              {models.data?.length === 0 && (
                <tr>
                  <td colSpan={9} className="muted" style={{ padding: 24, textAlign: "center" }}>
                    {endpoints.data?.length === 0
                      ? "No models yet. Add the endpoint first that offers them, on the tab Endpoints."
                      : "No models yet. Add the models that your endpoints offer."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </section>
      )}
      {open && endpoints.data && (
        <ModelForm
          model={open.model}
          endpoints={endpoints.data}
          onDone={() => {
            setOpen(null);
            changed();
          }}
          onClose={() => setOpen(null)}
        />
      )}
    </>
  );
}

/** Tool results over the limit go to a file; the agent sees a preview (H-6). */
function HarnessCard() {
  const h = useAsync(adminApi.harness);
  const [limit, setLimit] = useState<string | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [grace, setGrace] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function save(e: FormEvent) {
    e.preventDefault();
    try {
      await adminApi.saveHarness({
        large_output_tokens: Number(limit ?? h.data?.large_output_tokens),
        preview_tokens: Number(preview ?? h.data?.preview_tokens),
        grace_calls: Number(grace ?? h.data?.grace_calls),
      });
      setLimit(null);
      setPreview(null);
      setGrace(null);
      h.reload();
      setMsg({ ok: true, text: "Saved." });
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    }
  }

  return (
    <section className="card limits-card" aria-labelledby="h-harness">
      <h2 id="h-harness">Tool results and compaction</h2>
      <p className="muted" style={{ margin: 0, fontSize: 13 }}>
        A result over the limit is saved to a file; the agent sees a summary and a preview and
        reads the rest when it needs it. Past a model's soft limit the agent gets a few more tool
        calls to save its notes, then LUMINA compacts the context.
      </p>
      <form onSubmit={save} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <label className="field">
          Save to a file above (tokens)
          <input
            type="number"
            value={limit ?? h.data?.large_output_tokens ?? ""}
            onChange={(e) => setLimit(e.target.value)}
          />
        </label>
        <label className="field">
          Preview the agent sees (tokens)
          <input
            type="number"
            value={preview ?? h.data?.preview_tokens ?? ""}
            onChange={(e) => setPreview(e.target.value)}
          />
        </label>
        <label className="field">
          Tool calls before compaction, past the soft limit
          <input
            type="number"
            min={1}
            max={20}
            value={grace ?? h.data?.grace_calls ?? ""}
            onChange={(e) => setGrace(e.target.value)}
          />
        </label>
        <div className="card-acts">
          {msg && <span className={msg.ok ? "tag ok" : "error"}>{msg.text}</span>}
          <button type="submit" className="btn pri">
            Save
          </button>
        </div>
      </form>
    </section>
  );
}
