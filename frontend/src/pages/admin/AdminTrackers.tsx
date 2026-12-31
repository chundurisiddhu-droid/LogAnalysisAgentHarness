import { Fragment, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { TRACKER_LABELS, graphApi, trackersApi, type Tracker, type TrackerType } from "../../api";
import { Dialog } from "../../components/Dialog";
import { fmtWhen, inText } from "../../format";
import { useAsync } from "../../useAsync";
import { useAdminHome } from "./AdminLayout";

const AUTH_LABELS: Record<string, string> = {
  basic: "User name + API token or password",
  bearer: "Personal access token (Bearer)",
  form: "Jazz form login (j_security_check)",
};
const AUTH_TYPES: Record<TrackerType, string[]> = {
  jira: ["basic", "bearer"],
  rtc: ["form", "basic", "bearer"],
};

/** In a connection's `extra`: the field of a ticket with the software version (F-57). */
const VERSION_FIELD = "version_field";
const versionField = (t?: Tracker) => String(t?.extra?.[VERSION_FIELD] ?? "");

function TrackerForm({
  tracker,
  onDone,
  onClose,
}: {
  tracker?: Tracker;
  onDone: (saved: Tracker) => void;
  onClose: () => void;
}) {
  const [type, setType] = useState<TrackerType>(tracker?.tracker_type ?? "jira");
  const [name, setName] = useState(tracker?.name ?? "");
  const [mode, setMode] = useState(tracker?.mode ?? "live");
  const [baseUrl, setBaseUrl] = useState(tracker?.base_url ?? "");
  const [authType, setAuthType] = useState(tracker?.auth_type ?? AUTH_TYPES[type][0]);
  const [username, setUsername] = useState(tracker?.username ?? "");
  const [secret, setSecret] = useState("");
  const [clearSecret, setClearSecret] = useState(false);
  const [apiVersion, setApiVersion] = useState(tracker?.api_version ?? "3");
  const [verifyTls, setVerifyTls] = useState(tracker?.verify_tls ?? true);
  const [caBundle, setCaBundle] = useState(tracker?.ca_bundle ?? "");
  const [timeout, setTimeoutS] = useState(tracker?.timeout_seconds ?? 60);
  const [post, setPost] = useState(tracker?.post_summaries ?? false);
  // Only when people can choose the software version: LUMINA reads it from the ticket then.
  const several = useAsync(graphApi.choice).data?.on ?? false;
  const [field, setField] = useState(versionField(tracker));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const jira = type === "jira";
  const used = tracker?.projects.length ?? 0;

  function chooseType(next: TrackerType) {
    setType(next);
    setAuthType(AUTH_TYPES[next][0]);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body = {
      name,
      mode,
      base_url: baseUrl,
      auth_type: authType,
      username,
      secret: secret || null,
      api_version: jira ? apiVersion : "",
      verify_tls: verifyTls,
      ca_bundle: caBundle,
      timeout_seconds: timeout,
      post_summaries: post,
      ...(field.trim() !== versionField(tracker) && { extra: { ...tracker?.extra, [VERSION_FIELD]: field.trim() } }),
    };
    try {
      onDone(
        tracker
          ? await trackersApi.update(tracker.id, { ...body, clear_secret: clearSecret })
          : await trackersApi.create({ ...body, tracker_type: type }),
      );
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <Dialog title={tracker ? `Edit ${tracker.name}` : "Add a connection"} onClose={onClose}>
      <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        {used > 0 && (
          <p className="muted trk-used">
            {used === 1 ? "One project uses" : `${used} projects use`} this connection. A change counts for{" "}
            {used === 1 ? "it" : "all of them"}.
          </p>
        )}
        <div className="row">
          <label className="field">
            Name
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={jira ? "e.g. Company Jira" : "e.g. Cluster RTC"}
              required
              maxLength={80}
            />
            <span className="hint">What admins choose from when they add a project.</span>
          </label>
          <label className="field">
            Type
            <select value={type} onChange={(e) => chooseType(e.target.value as TrackerType)} disabled={!!tracker}>
              <option value="jira">Jira</option>
              <option value="rtc">RTC</option>
            </select>
          </label>
        </div>
        <div className="row" role="group" aria-label="Mode">
          <label className={`choice${mode === "live" ? " on" : ""}`}>
            <input type="radio" name="mode" checked={mode === "live"} onChange={() => setMode("live")} />
            <span>
              Live
              <small>The company's {TRACKER_LABELS[type]} server</small>
            </span>
          </label>
          <label className={`choice${mode === "demo" ? " on" : ""}`}>
            <input type="radio" name="mode" checked={mode === "demo"} onChange={() => setMode("demo")} />
            <span>
              Demo
              <small>Made-up tickets with generated logs, to try LUMINA</small>
            </span>
          </label>
        </div>
        {mode === "live" && (
          <>
            <label className="field">
              Address
              <input
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder={jira ? "https://your-site.atlassian.net" : "https://rtc.example.com/ccm"}
                required
              />
              <span className="hint">
                {jira ? "The Jira site address." : "The EWM/RTC address, usually ending in /ccm."}
              </span>
            </label>
            <div className={jira ? "row" : undefined}>
              <label className="field">
                Login
                <select value={authType} onChange={(e) => setAuthType(e.target.value)}>
                  {AUTH_TYPES[type].map((a) => (
                    <option key={a} value={a}>
                      {AUTH_LABELS[a]}
                    </option>
                  ))}
                </select>
              </label>
              {jira && (
                <label className="field">
                  REST API version
                  <select value={apiVersion} onChange={(e) => setApiVersion(e.target.value)}>
                    <option value="3">3 (Jira Cloud)</option>
                    <option value="2">2 (Data Center)</option>
                  </select>
                </label>
              )}
            </div>
            <div className={authType === "bearer" ? undefined : "row"}>
              {authType !== "bearer" && (
                <label className="field">
                  Service account {jira ? "e-mail" : "user name"}
                  <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="off" />
                </label>
              )}
              <label className="field">
                {authType === "bearer" ? "Token" : jira ? "API token" : "Password"}
                <input
                  type="password"
                  value={secret}
                  onChange={(e) => setSecret(e.target.value)}
                  placeholder={tracker?.has_secret ? "Stored. Type to replace it" : "Not set"}
                  autoComplete="new-password"
                />
                <span className="hint">Stored encrypted, never shown again.</span>
              </label>
            </div>
            {tracker?.has_secret && (
              <label className="toggle">
                <input type="checkbox" checked={clearSecret} onChange={(e) => setClearSecret(e.target.checked)} />
                Remove the stored secret
              </label>
            )}
            <div className="row">
              <label className="field">
                Company CA bundle
                <input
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
                  max={600}
                  value={timeout}
                  onChange={(e) => setTimeoutS(Number(e.target.value))}
                />
              </label>
            </div>
            {several && (
              <label className="field">
                Field with the software version
                <input
                  value={field}
                  onChange={(e) => setField(e.target.value)}
                  placeholder={jira ? "versions" : "rtc_cm:foundIn"}
                  maxLength={200}
                />
                <span className="hint">
                  {jira
                    ? 'Optional. Empty: "Affects versions". For another field, its id, such as customfield_10042.'
                    : 'Optional. Empty: "Found In". For another one, its property, such as rtc_cm:com.example.version.'}
                </span>
              </label>
            )}
            <label className="toggle">
              <input type="checkbox" checked={verifyTls} onChange={(e) => setVerifyTls(e.target.checked)} />
              Check the server's certificate (keep this on)
            </label>
          </>
        )}
        <label className={`choice${post ? " on" : ""}`}>
          <input type="checkbox" checked={post} onChange={(e) => setPost(e.target.checked)} />
          <span>
            People can post report summaries to tickets
            <small>
              LUMINA writes them as comments, with this service account. It needs the right to add comments.{" "}
              {jira
                ? "For Jira, Save and test checks this."
                : "RTC shows this only when the first comment is posted."}
            </small>
          </span>
        </label>
        {error && <div className="error">{error}</div>}
        <div className="dlg-actions">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn pri" disabled={busy || !name.trim()}>
            Save and test
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function Login({ t }: { t: Tracker }) {
  if (t.mode === "demo") return <span className="muted">None needed</span>;
  return (
    <>
      {t.auth_type === "bearer" ? "Access token" : t.username || <span className="muted">No user name</span>}
      {!t.has_secret && (
        <div>
          <span className="tag warn">No {t.auth_type === "bearer" ? "token" : "password"} stored</span>
        </div>
      )}
    </>
  );
}

function UsedBy({ t }: { t: Tracker }) {
  if (t.projects.length === 0) return <span className="muted">No project yet</span>;
  const some = t.projects.slice(0, 3);
  const more = t.projects.length - some.length;
  return (
    <span title={more ? t.projects.map((p) => p.name).join(", ") : undefined}>
      {some.map((p, i) => (
        <Fragment key={p.key}>
          {i > 0 && ", "}
          <Link to={`/admin/projects/${p.key}/tickets`}>{p.name}</Link>
        </Fragment>
      ))}
      {more > 0 && ` and ${more} more`}
    </span>
  );
}

/** Whether the login worked when LUMINA used it last, in a test or for a ticket. */
function State({ t }: { t: Tracker }) {
  const changed = `Last changed ${fmtWhen(t.updated_at)}${t.updated_by ? ` by ${t.updated_by}` : ""}`;
  if (t.mode === "demo") return <span className="tag ok" title={changed}>Works</span>;
  if (!t.state) return <span className="tag old" title={changed}>Not tested yet</span>;
  return (
    <>
      <span className={`tag ${t.state.ok ? "ok" : "fail"}`} title={changed}>
        {t.state.ok ? "Works" : "Doesn't work"}
      </span>
      <div className="sub">
        Since {inText(t.state.since)}
        {!t.state.ok && `: ${t.state.message}`}
      </div>
    </>
  );
}

/** /admin/trackers: the Jira and RTC servers and their logins, kept once for all projects (F-39). */
export function AdminTrackers() {
  const trackers = useAsync(trackersApi.list);
  const { reload } = useAdminHome();
  const changed = () => {
    trackers.reload();
    reload();
  };
  const [open, setOpen] = useState<{ tracker?: Tracker } | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [testing, setTesting] = useState<string | null>(null);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  async function test(t: Tracker) {
    setTesting(t.id);
    setResult(null);
    try {
      const r = await trackersApi.test(t.id);
      setResult({ ok: r.ok, text: `${t.name}: ${r.message}` });
    } catch (err) {
      setResult({ ok: false, text: (err as Error).message });
    } finally {
      setTesting(null);
      changed();
    }
  }

  async function remove(t: Tracker) {
    setResult(null);
    try {
      await trackersApi.remove(t.id);
    } catch (err) {
      setResult({ ok: false, text: (err as Error).message });
    }
    setConfirm(null);
    changed();
  }

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Jira and RTC</h1>
          <p>
            Where tickets come from. Enter each login once here. Projects then only choose a connection.
          </p>
        </div>
        <button className="btn pri" onClick={() => setOpen({})}>
          Add a connection
        </button>
      </div>
      {trackers.error && <div className="error">{trackers.error}</div>}
      {result && (
        <div className={`trk-result ${result.ok ? "ok" : "fail"}`} role="status">
          {result.text}
        </div>
      )}
      <section className="card scroll" aria-label="Connections">
        <table className="t">
          <thead>
            <tr>
              <th scope="col">Connection</th>
              <th scope="col">Type</th>
              <th scope="col">Address</th>
              <th scope="col">Service account</th>
              <th scope="col">Used by</th>
              <th scope="col">Post summaries</th>
              <th scope="col">State</th>
              <th scope="col">
                <span className="sr">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {(trackers.data ?? []).map((t) => (
              <tr key={t.id}>
                <th scope="row" className="long wide" style={{ fontWeight: 600 }}>
                  {t.name}
                </th>
                <td>{TRACKER_LABELS[t.tracker_type]}</td>
                <td className="long wide">
                  {t.mode === "demo" ? <span className="tag warn">Demo tickets</span> : <span className="mono">{t.base_url}</span>}
                </td>
                <td className="long">
                  <Login t={t} />
                </td>
                <td className="long">
                  <UsedBy t={t} />
                </td>
                <td>{t.post_summaries ? "On" : <span className="muted">Off</span>}</td>
                <td className="long">
                  <State t={t} />
                </td>
                <td>
                  <div className="row-acts">
                    {confirm === t.id ? (
                      <>
                        <button className="lk red" onClick={() => remove(t)}>
                          Delete for good
                        </button>
                        <button className="lk" onClick={() => setConfirm(null)}>
                          Keep
                        </button>
                      </>
                    ) : (
                      <>
                        <button className="lk" onClick={() => test(t)} disabled={testing !== null}>
                          {testing === t.id ? "Testing…" : "Test"}
                        </button>
                        <button className="lk" onClick={() => setOpen({ tracker: t })}>
                          Edit
                        </button>
                        <button
                          className="lk red"
                          onClick={() => setConfirm(t.id)}
                          disabled={t.projects.length > 0}
                          title={t.projects.length > 0 ? "Projects use it. Choose another connection there first." : undefined}
                        >
                          Delete
                        </button>
                      </>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {trackers.data?.length === 0 && (
              <tr>
                <td colSpan={8} className="muted" style={{ padding: 24, textAlign: "center" }}>
                  No connections yet. Add your Jira or RTC server, or a demo one to try LUMINA.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
      {open && (
        <TrackerForm
          tracker={open.tracker}
          onDone={(saved) => {
            setOpen(null);
            trackers.reload();
            void test(saved);
          }}
          onClose={() => setOpen(null)}
        />
      )}
    </>
  );
}
