import { useState, type FormEvent } from "react";
import { Navigate, useParams } from "react-router-dom";
import { adminApi, type LlmModel, type ModelEffort, type ModelProvider } from "../../api";
import { Dialog } from "../../components/Dialog";
import { Tabs } from "../../components/Tabs";
import { useAsync } from "../../useAsync";
import { AdminDecision } from "./AdminDecision";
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
  const [provider, setProvider] = useState<ModelProvider>(model?.provider ?? "proxy");
  const [windowSize, setWindowSize] = useState(String(model?.context_window ?? 400000));
  const [soft, setSoft] = useState(String(model?.soft_limit_tokens ?? 250000));
  const [hard, setHard] = useState(String(model?.hard_limit_tokens ?? 275000));
  const [enabled, setEnabled] = useState(model?.enabled ?? true);
  const [notes, setNotes] = useState(model?.notes ?? "");
  const [effort, setEffort] = useState<ModelEffort>(model?.effort ?? "");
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
  const now = JSON.stringify([deployment.trim(), effort]);

  async function tryIt() {
    setTrying(true);
    setTried(null);
    try {
      const r = await adminApi.tryModel({ deployment: deployment.trim(), provider, effort });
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
          Where it runs
          <select value={provider} onChange={(e) => setProvider(e.target.value as ModelProvider)}>
            <option value="proxy">The company's LLM proxy</option>
            <option value="demo">Demo: scripted steps, no LLM (to try LUMINA)</option>
          </select>
        </label>
        {provider === "proxy" && (
          <div className="effort">
            <div className="effort-pick">
              <label className="field">
                Effort level
                <select value={effort} onChange={(e) => setEffort(e.target.value as ModelEffort)}>
                  {EFFORTS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.text}
                    </option>
                  ))}
                </select>
              </label>
              <button type="button" className="btn" onClick={tryIt} disabled={trying || !deployment.trim()}>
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
  { part: "proxy", name: "LLM proxy" },
  { part: "limits", name: "Long investigations" },
  { part: "decision", name: "Decision model" },
];

/** /admin/models and its tabs: the models, how LUMINA reaches them, and how it saves their context. */
export function AdminModels() {
  const { part = "" } = useParams();
  const models = useAsync(adminApi.models);
  const [open, setOpen] = useState<{ model?: LlmModel } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { reload } = useAdminHome();
  const changed = () => {
    models.reload();
    reload();
  };

  if (!PARTS.some((p) => p.part === part)) return <Navigate to="/admin/models" replace />;
  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Models</h1>
          <p>
            Models behind the company's LLM proxy. Each project has one that it starts with; people can
            switch to any model that is enabled.
          </p>
        </div>
        {part === "" && (
          <button className="btn pri" onClick={() => setOpen({})}>
            Add a model
          </button>
        )}
      </div>
      <Tabs
        label="Parts of this page"
        tabs={PARTS.map((p) => ({ to: `/admin/models${p.part && `/${p.part}`}`, name: p.name }))}
      />
      {(models.error || error) && <div className="error">{models.error || error}</div>}
      {part === "proxy" && models.data && <ProxyCard models={models.data} onSaved={reload} />}
      {part === "limits" && <HarnessCard />}
      {part === "decision" && <AdminDecision />}
      {part === "" && (
        <section className="card scroll" aria-label="Models">
          <table className="t">
            <thead>
              <tr>
                <th scope="col">Model</th>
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
                  <td className="mono long wide">
                    {m.deployment}
                    {m.provider === "demo" && (
                      <span className="tag warn" style={{ marginLeft: 8 }}>
                        Demo
                      </span>
                    )}
                  </td>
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
                      <button className="lk" onClick={() => setOpen({ model: m })}>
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
                  <td colSpan={8} className="muted" style={{ padding: 24, textAlign: "center" }}>
                    No models yet. Add the models the LLM proxy offers.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </section>
      )}
      {open && (
        <ModelForm
          model={open.model}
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

/** How LUMINA reaches the LLM proxy (F-26: confirmed with the sample request). */
function ProxyCard({ models, onSaved }: { models: LlmModel[]; onSaved: () => void }) {
  const proxy = useAsync(adminApi.proxy);
  const [form, setForm] = useState<Record<string, string | boolean>>({});
  const [key, setKey] = useState("");
  const [testModel, setTestModel] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const p = proxy.data;
  const val = (k: string): string => String(form[k] ?? (p ? (p as unknown as Record<string, unknown>)[k] : "") ?? "");
  const set = (k: string) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      await adminApi.saveProxy({
        api_style: val("api_style") as "azure" | "openai",
        base_url: val("base_url"),
        api_version: val("api_version"),
        cost_field: val("cost_field"),
        cost_header: val("cost_header"),
        ca_bundle: val("ca_bundle"),
        timeout_seconds: Number(val("timeout_seconds")) || 300,
        key: key || null,
      });
      setKey("");
      setForm({});
      proxy.reload();
      onSaved();
      setMsg({ ok: true, text: "Saved." });
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  async function test() {
    const id = testModel || models.find((m) => m.enabled)?.id;
    if (!id) return setMsg({ ok: false, text: "Add a model first." });
    setBusy(true);
    setMsg(null);
    try {
      const r = await adminApi.testProxy(id);
      setMsg({ ok: r.ok, text: r.message });
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card proxy-card" aria-labelledby="h-proxy">
      <h2 id="h-proxy">How LUMINA reaches the models</h2>
      <form onSubmit={save} className="proxy-form">
        <label className="field">
          API style
          <select value={val("api_style")} onChange={set("api_style")}>
            <option value="azure">Azure OpenAI (api-key header)</option>
            <option value="openai">OpenAI (Bearer token)</option>
          </select>
        </label>
        <label className="field">
          API version
          <input className="mono" value={val("api_version")} onChange={set("api_version")} />
        </label>
        <label className="field wide">
          Address
          <input
            className="mono"
            value={val("base_url")}
            onChange={set("base_url")}
            placeholder="https://llm-proxy.example.internal"
          />
        </label>
        <label className="field wide">
          Key
          <input
            type="password"
            autoComplete="new-password"
            value={key}
            onChange={(e) => setKey(e.target.value)}
            placeholder={p?.has_key ? "Set (stays hidden). Type to replace." : "Not set"}
          />
        </label>
        <label className="field">
          Cost field in the response
          <input className="mono" value={val("cost_field")} onChange={set("cost_field")} />
          <span className="hint">Looked up in usage, then at the top. Dots for nesting.</span>
        </label>
        <label className="field">
          Cost header (optional)
          <input className="mono" value={val("cost_header")} onChange={set("cost_header")} />
        </label>
        <label className="field">
          Company CA bundle (optional)
          <input className="mono" value={val("ca_bundle")} onChange={set("ca_bundle")} />
        </label>
        <label className="field">
          Timeout (seconds)
          <input type="number" value={val("timeout_seconds")} onChange={set("timeout_seconds")} />
        </label>
        <div className="proxy-actions wide">
          {msg && <span className={msg.ok ? "tag ok" : "error"}>{msg.text}</span>}
          <select
            aria-label="Model to test"
            value={testModel}
            onChange={(e) => setTestModel(e.target.value)}
            className="proxy-test"
          >
            {models
              .filter((m) => m.enabled)
              .map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
          </select>
          <button type="button" className="btn" onClick={test} disabled={busy}>
            Test
          </button>
          <button type="submit" className="btn pri" disabled={busy}>
            Save
          </button>
        </div>
      </form>
    </section>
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
        <div className="proxy-actions">
          {msg && <span className={msg.ok ? "tag ok" : "error"}>{msg.text}</span>}
          <button type="submit" className="btn pri">
            Save
          </button>
        </div>
      </form>
    </section>
  );
}
