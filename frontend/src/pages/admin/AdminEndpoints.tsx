import { useEffect, useState, type FormEvent } from "react";
import { endpointsApi, type ApiStyle, type LlmEndpoint } from "../../api";
import { Dialog } from "../../components/Dialog";
import { Icon } from "../../components/Icon";
import { fmtWhen, inText } from "../../format";
import { noAnswer } from "../../health";
import { calledAt, DEPLOYMENT, styleOf, withDeployment } from "../../llmAddress";

/** What an admin has to know about each kind of API (docs/17, step 7). */
const STYLES: Record<ApiStyle, { name: string; key: string; address: string; example: string; deployment: string }> = {
  azure: {
    name: "Azure OpenAI",
    key: "The key goes along as api-key.",
    address: "What comes before /openai/deployments/.",
    example: "https://llm-proxy.example.com",
    deployment: "gpt-6.1-sol",
  },
  openai: {
    name: "OpenAI",
    key: "Also for Gemini and others. The key goes along as Bearer token.",
    address: "What comes before /chat/completions. It often ends in /v1 or /openapi.",
    example: "https://llm.example.com/v1",
    deployment: "gpt-6.1-sol",
  },
  anthropic: {
    name: "Anthropic",
    key: "For Claude models. The key goes along as x-api-key.",
    address: "What comes before /v1/messages.",
    example: "https://claude.example.com/anthropic",
    deployment: "claude-opus-5-6",
  },
};

type Said = { ok: boolean; text: string };

function EndpointForm({
  endpoint,
  onDone,
  onClose,
}: {
  endpoint?: LlmEndpoint;
  /** ``tried``: a deployment that answered with just these settings. */
  onDone: (saved: LlmEndpoint, tried: string) => void;
  onClose: () => void;
}) {
  const [name, setName] = useState(endpoint?.name ?? "");
  const [style, setStyle] = useState<ApiStyle>(endpoint?.api_style ?? "azure");
  const [address, setAddress] = useState(endpoint?.base_url ?? "");
  const [key, setKey] = useState("");
  const [version, setVersion] = useState(endpoint ? endpoint.api_version : "2024-10-21");
  const [caBundle, setCaBundle] = useState(endpoint?.ca_bundle ?? "");
  const [timeout, setTimeoutS] = useState(String(endpoint?.timeout_seconds ?? 300));
  const [costField, setCostField] = useState(endpoint?.cost_field ?? "cost");
  const [costHeader, setCostHeader] = useState(endpoint?.cost_header ?? "");
  const [more, setMore] = useState(false);
  const [deployment, setDeployment] = useState("");
  const [tried, setTried] = useState<{ ok: boolean; message: string; of: string } | null>(null);
  const [trying, setTrying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const words = STYLES[style];
  const url = calledAt(style, address, version, deployment);
  const fits = styleOf(address);
  const shared = withDeployment(address, deployment);
  const used = endpoint?.models.length ?? 0;

  const body = {
    api_style: style,
    base_url: address.trim(),
    api_version: version.trim(),
    ca_bundle: caBundle.trim(),
    timeout_seconds: Number(timeout) || 300,
    cost_field: costField.trim(),
    cost_header: costHeader.trim(),
    key: key || null,
  };
  // An answer counts only for what was tried.
  const now = JSON.stringify([body, deployment.trim()]);
  const answer = tried?.of === now ? tried : null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const saved = endpoint
        ? await endpointsApi.update(endpoint.id, { ...body, name })
        : await endpointsApi.create({ ...body, name });
      onDone(saved, answer?.ok ? deployment.trim() : "");
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  async function tryIt() {
    setTrying(true);
    setTried(null);
    try {
      // What is not in this form stays as it is stored.
      const kept = endpoint && { id: endpoint.id, verify_tls: endpoint.verify_tls, extra_headers: endpoint.extra_headers };
      const r = await endpointsApi.try({ ...kept, ...body, name, deployment: deployment.trim() });
      setTried({ ...r, of: now });
    } catch (err) {
      setTried({ ok: false, message: (err as Error).message, of: now });
    } finally {
      setTrying(false);
    }
  }

  return (
    <Dialog title={endpoint ? `Edit ${endpoint.name}` : "Add an endpoint"} onClose={onClose}>
      <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        {used > 0 ? (
          <p className="muted trk-used">
            {used === 1 ? "One model belongs" : `${used} models belong`} to this endpoint. A change counts for{" "}
            {used === 1 ? "it" : "all of them"}.
          </p>
        ) : (
          <p className="ep-note">
            LUMINA sends parts of logs, tickets and code to this address. Add only endpoints that your company allows for
            that.
          </p>
        )}
        <div className="row">
          <label className="field">
            Name
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Claude gateway"
              required
              maxLength={80}
            />
            <span className="hint">Only LUMINA Admins see it.</span>
          </label>
          <label className="field">
            API style
            <select value={style} onChange={(e) => setStyle(e.target.value as ApiStyle)}>
              {Object.entries(STYLES).map(([value, s]) => (
                <option key={value} value={value}>
                  {s.name}
                </option>
              ))}
            </select>
            <span className="hint">{words.key}</span>
          </label>
        </div>
        <label className="field">
          Address
          <input
            className="mono"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            placeholder={words.example}
            required
            maxLength={500}
          />
          <span className="hint">
            {words.address}
            {style !== "azure" && ` If the model's name is in the address, write ${DEPLOYMENT} in its place.`}
          </span>
        </label>
        {url && (
          <p className="ep-url">
            LUMINA calls <span className="mono">{url}</span>
          </p>
        )}
        {fits && fits !== style && (
          <p className="ep-note">
            This looks like an address of the API style {STYLES[fits].name}.{" "}
            <button type="button" className="lk" onClick={() => setStyle(fits)}>
              Use {STYLES[fits].name}
            </button>
          </p>
        )}
        <div className={style === "azure" ? "row" : undefined}>
          <label className="field">
            Key
            <input
              type="password"
              autoComplete="new-password"
              value={key}
              onChange={(e) => setKey(e.target.value)}
              placeholder={endpoint?.has_key ? "Stored. Type to replace it" : "Not set"}
            />
            <span className="hint">Stored encrypted, never shown again.</span>
          </label>
          {style === "azure" && (
            <label className="field">
              API version
              <input className="mono" value={version} onChange={(e) => setVersion(e.target.value)} maxLength={40} />
              <span className="hint">Leave it empty if the address works without one.</span>
            </label>
          )}
        </div>
        <div>
          <button type="button" className="lk ep-more" aria-expanded={more} onClick={() => setMore(!more)}>
            <Icon name={more ? "down" : "right"} size={13} />
            Certificate, timeout and cost
          </button>
          {more && (
            <div className="ep-rest">
              <label className="field">
                Company CA bundle
                <input
                  className="mono"
                  value={caBundle}
                  onChange={(e) => setCaBundle(e.target.value)}
                  placeholder="/path/to/company-ca.pem"
                />
                <span className="hint">Optional: a path on the server.</span>
              </label>
              <label className="field">
                Timeout (seconds)
                <input
                  type="number"
                  min={5}
                  max={3600}
                  value={timeout}
                  onChange={(e) => setTimeoutS(e.target.value)}
                  required
                />
                <span className="hint">How long LUMINA waits for an answer.</span>
              </label>
              <label className="field">
                Cost field in the response
                <input className="mono" value={costField} onChange={(e) => setCostField(e.target.value)} />
                <span className="hint">Looked up in usage, then at the top. Dots for nesting.</span>
              </label>
              <label className="field">
                Cost header
                <input className="mono" value={costHeader} onChange={(e) => setCostHeader(e.target.value)} />
                <span className="hint">Optional, if the cost comes in a header.</span>
              </label>
            </div>
          )}
        </div>
        <div className="effort">
          <div className="effort-pick">
            <label className="field">
              Try it with a deployment
              <input
                className="mono"
                value={deployment}
                onChange={(e) => setDeployment(e.target.value)}
                placeholder={`e.g. ${words.deployment}`}
                maxLength={200}
              />
            </label>
            <button
              type="button"
              className="btn"
              onClick={tryIt}
              disabled={trying || !deployment.trim() || !address.trim()}
            >
              {trying ? "Testing…" : "Test"}
            </button>
          </div>
          {shared && (
            <p className="ep-note">
              The address has the name of this model in it. With {DEPLOYMENT} in its place, other models can use this
              endpoint too.{" "}
              <button type="button" className="lk" onClick={() => setAddress(shared)}>
                Use {DEPLOYMENT}
              </button>
            </p>
          )}
          {answer && (
            <div
              className={`effort-tried ep-said ${answer.ok ? "ok" : "fail"}`}
              role="status"
              // With the rest of the form open, it would come up below the edge.
              ref={(el) => el?.scrollIntoView?.({ block: "nearest" })}
            >
              {answer.message}
            </div>
          )}
        </div>
        {error && <div className="error">{error}</div>}
        <div className="dlg-actions">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn pri" disabled={busy || !name.trim() || !address.trim()}>
            {endpoint ? "Save" : "Add endpoint"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

/** Whether it answered the last time, in a test or when somebody worked with one of its models. */
function State({ e }: { e: LlmEndpoint }) {
  const changed = `Last changed ${fmtWhen(e.updated_at)}${e.updated_by ? ` by ${e.updated_by}` : ""}`;
  if (!e.state) return <span className="tag old" title={changed}>Not tested yet</span>;
  const { ok, since, message, model, problem } = e.state;
  return (
    <>
      <span className={`tag ${ok ? "ok" : "fail"}`} title={changed}>
        {ok ? "Works" : "Doesn't work"}
      </span>
      <div className="sub">
        Since {inText(since)}
        {!ok && `: ${problem ? `${model}, ${noAnswer(problem)}` : message}`}
      </div>
    </>
  );
}

/** /admin/models/endpoints: where LUMINA reaches the models, each with its own key (F-64). */
export function Endpoints({
  endpoints,
  adding,
  closeAdding,
  changed,
}: {
  endpoints: LlmEndpoint[];
  adding: boolean;
  closeAdding: () => void;
  changed: () => void;
}) {
  const [edit, setEdit] = useState<LlmEndpoint | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [testing, setTesting] = useState<string | null>(null);
  const [said, setSaid] = useState<Said | null>(null);
  useEffect(() => {
    if (adding) setSaid(null);
  }, [adding]);

  async function test(e: LlmEndpoint, before = "") {
    setTesting(e.id);
    setSaid(null);
    try {
      const r = await endpointsApi.test(e.id);
      setSaid({ ok: r.ok, text: `${before}${e.name}: ${r.message}` });
    } catch (err) {
      setSaid({ ok: false, text: (err as Error).message });
    } finally {
      setTesting(null);
      changed();
    }
  }

  async function saved(e: LlmEndpoint, tried: string) {
    const added = adding;
    closeAdding();
    setEdit(null);
    changed();
    // What it said before the change doesn't count any more, so LUMINA asks again.
    if (!e.state && !added && e.models.some((m) => m.enabled)) return test(e);
    setSaid({
      ok: true,
      text: added ? `${e.name} is added. Now add its models on the tab Models.` : `${e.name} is saved.`,
    });
    if (tried && !e.state) {
      await endpointsApi.test(e.id, tried).catch(() => undefined);
      changed();
    }
  }

  async function remove(e: LlmEndpoint) {
    setSaid(null);
    try {
      await endpointsApi.remove(e.id);
      setSaid({ ok: true, text: `${e.name} is deleted.` });
    } catch (err) {
      setSaid({ ok: false, text: (err as Error).message });
    }
    setConfirm(null);
    changed();
  }

  return (
    <>
      {said && (
        <div className={`trk-result ${said.ok ? "ok" : "fail"}`} role="status">
          {said.text}
        </div>
      )}
      <section className="card scroll" aria-label="Endpoints">
        <table className="t">
          <thead>
            <tr>
              <th scope="col">Endpoint</th>
              <th scope="col">API</th>
              <th scope="col">Address</th>
              <th scope="col">Key</th>
              <th scope="col">Models</th>
              <th scope="col">State</th>
              <th scope="col">
                <span className="sr">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {endpoints.map((e) => (
              <tr key={e.id}>
                <th scope="row" className="long wide" style={{ fontWeight: 600 }}>
                  {e.name}
                </th>
                <td className="nowrap">{STYLES[e.api_style]?.name ?? e.api_style}</td>
                <td className="long wide">
                  <span className="mono">{e.base_url}</span>
                </td>
                <td>{e.has_key ? "Stored" : <span className="tag warn">No key stored</span>}</td>
                <td className="long">
                  {e.models.length ? (
                    e.models.map((m) => m.name).join(", ")
                  ) : (
                    <span className="muted">None yet</span>
                  )}
                </td>
                <td className="long">
                  <State e={e} />
                </td>
                <td>
                  <div className="row-acts">
                    {confirm === e.id ? (
                      <>
                        <button className="lk red" onClick={() => remove(e)}>
                          Delete for good
                        </button>
                        <button className="lk" onClick={() => setConfirm(null)}>
                          Keep
                        </button>
                      </>
                    ) : (
                      <>
                        <button className="lk" onClick={() => test(e)} disabled={testing !== null}>
                          {testing === e.id ? "Testing…" : "Test"}
                        </button>
                        <button
                          className="lk"
                          onClick={() => {
                            setSaid(null);
                            setEdit(e);
                          }}
                        >
                          Edit
                        </button>
                        <button
                          className="lk red"
                          onClick={() => setConfirm(e.id)}
                          disabled={e.models.length > 0}
                          title={e.models.length > 0 ? "Models use it. Choose another endpoint for them first." : undefined}
                        >
                          Delete
                        </button>
                      </>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {endpoints.length === 0 && (
              <tr>
                <td colSpan={7} className="muted" style={{ padding: 24, textAlign: "center" }}>
                  No endpoints yet. Add the address where your company offers language models.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
      {(adding || edit) && (
        <EndpointForm
          endpoint={edit ?? undefined}
          onDone={saved}
          onClose={() => {
            closeAdding();
            setEdit(null);
          }}
        />
      )}
    </>
  );
}
