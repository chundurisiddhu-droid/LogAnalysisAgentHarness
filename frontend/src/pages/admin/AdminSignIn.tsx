import { useEffect, useState, type FormEvent } from "react";
import { peopleApi, signInApi, type SignInMode, type SignInSettings, type SignInValues } from "../../api";
import { Link } from "react-router-dom";
import { Dialog } from "../../components/Dialog";
import { count, fmtWhen } from "../../format";
import { useAsync } from "../../useAsync";
import { ProjectAccess } from "./ProjectAccess";

const POSITIONS: { mode: SignInMode; name: string; text: string }[] = [
  { mode: "off", name: "Off", text: "People type a name. Nobody checks it, and whoever reaches LUMINA can read everything." },
  { mode: "test", name: "Test", text: "Nothing changes for people. Here you can try the company sign-in." },
  { mode: "on", name: "On", text: "Everyone signs in with their company account, and their name comes from there." },
];

const FIELDS = [
  "address", "issuer", "client_id", "credential_expires_on", "name_field", "scopes", "hours", "ca_bundle",
] as const satisfies readonly (keyof SignInValues)[];

function values(s: SignInSettings): SignInValues {
  return Object.fromEntries(FIELDS.map((k) => [k, s[k]])) as unknown as SignInValues;
}

/** /admin/sign-in: company sign-in (SSO) with OpenID Connect. */
export function AdminSignIn() {
  const saved = useAsync(signInApi.get);
  const [now, setNow] = useState<SignInSettings | null>(null);
  useEffect(() => {
    if (saved.data) setNow(saved.data);
  }, [saved.data]);
  // Someone was made LUMINA Admin: what is still to do before On has changed.
  const again = () => void signInApi.get().then(setNow, () => undefined);

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Company sign-in</h1>
          <p>Single sign-on (SSO) with your company's sign-in service, over OpenID Connect.</p>
        </div>
      </div>
      {saved.error && <div className="error">{saved.error}</div>}
      {now && (
        <div className="adm-scroll">
          <Position now={now} onChange={setNow} />
          {now.mode === "on" && <ProjectAccess signInOn />}
          <div className="csi-grid">
            <Settings now={now} onChange={setNow} />
            <div className="csi-col">
              <ForIt now={now} />
              <TryIt now={now} onAdmin={again} />
            </div>
          </div>
          {now.mode !== "on" && <ProjectAccess signInOn={false} />}
        </div>
      )}
    </>
  );
}

/** Off, Test or On. On and back are asked about, because everyone notices. */
function Position({ now, onChange }: { now: SignInSettings; onChange: (s: SignInSettings) => void }) {
  const [wanted, setWanted] = useState<SignInMode | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function set(mode: SignInMode) {
    setBusy(true);
    setError(null);
    try {
      onChange(await signInApi.setMode(mode));
      setWanted(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" aria-label="Position">
      <div className="csi-pos" role="radiogroup" aria-label="Company sign-in">
        {POSITIONS.map((p) => {
          const todo = now.missing[p.mode];
          const chosen = now.mode === p.mode;
          return (
            <label key={p.mode} className={chosen ? "choice on" : "choice"}>
              <input
                type="radio"
                name="position"
                checked={chosen}
                disabled={busy || (!chosen && todo.length > 0)}
                onChange={() => (p.mode === "on" || now.mode === "on" ? setWanted(p.mode) : void set(p.mode))}
              />
              <span>
                <strong>{p.name}</strong>
                <small>{p.text}</small>
                {!chosen && todo.length > 0 && <small className="csi-todo">First: {todo.join(" ")}</small>}
              </span>
            </label>
          );
        })}
      </div>
      {now.mode === "on" && (
        <p className="muted csi-p">
          {count(now.signed_in, "person is", "people are")} signed in. If nobody can get in, run{" "}
          <code>lumina sign-in off</code> on the server.
        </p>
      )}
      {error && !wanted && <div className="error">{error}</div>}
      {wanted && (
        <Dialog
          title={wanted === "on" ? "Switch company sign-in on?" : "Switch company sign-in off?"}
          onClose={() => setWanted(null)}
        >
          {wanted === "on" ? (
            <p className="csi-p">
              From now on LUMINA opens only for people who sign in with their company account. Whoever is
              working in LUMINA is asked to sign in and keeps what they have typed. Roles then count for company
              accounts, and an ID opens nothing any more, except for a LUMINA Admin. On the page{" "}
              <Link to="/admin/people">People</Link> you give each earlier role to the person's company account, once
              they have signed in. Investigations started before keep the typed name: until you say whose it is, only a LUMINA
              Admin can cancel or delete those.
            </p>
          ) : (
            <p className="csi-p">
              LUMINA is then open to everyone on the network again, and people type their name. Everyone who
              is signed in now ({now.signed_in}) is signed out, and admins need an ID and a password again. The
              settings and the roles stay.
            </p>
          )}
          {error && <div className="error">{error}</div>}
          <div className="dlg-actions">
            <button className="btn" onClick={() => setWanted(null)}>
              Cancel
            </button>
            <button className="btn pri" disabled={busy} onClick={() => void set(wanted)}>
              {wanted === "on" ? "Switch on" : "Switch off"}
            </button>
          </div>
        </Dialog>
      )}
    </section>
  );
}

function Settings({ now, onChange }: { now: SignInSettings; onChange: (s: SignInSettings) => void }) {
  const [form, setForm] = useState<SignInValues>(() => values(now));
  const [kind, setKind] = useState<"secret" | "certificate">(now.credential_kind || "secret");
  const [credential, setCredential] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const on = now.mode === "on";
  // Where this page was opened is nearly always the right address.
  const here = window.location.protocol === "https:" ? window.location.origin : "";

  const text = (k: Exclude<keyof SignInValues, "hours">) => ({
    value: form[k],
    onChange: (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value }),
  });

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      const { credential_expires_on, ...rest } = form;
      const next = await signInApi.save({
        ...rest,
        address: form.address || here,
        ...(credential ? { credential } : {}),
        // LUMINA reads a certificate's own date.
        ...(kind === "secret" ? { credential_expires_on } : {}),
      });
      onChange(next);
      setForm(values(next));
      setCredential("");
      setMsg({ ok: true, text: next.test?.current ? "Saved." : "Saved. Now try the sign-in." });
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  const stored = now.credential_kind === kind;
  return (
    <section className="card" aria-labelledby="csi-s">
      <h2 id="csi-s">Settings from your IT team</h2>
      <form onSubmit={save}>
        <label className="field">
          LUMINA's address
          <input className="mono" {...text("address")} placeholder={here || "https://lumina.example.com"} disabled={on} />
        </label>
        <label className="field">
          Issuer
          <input
            className="mono"
            {...text("issuer")}
            placeholder="https://login.microsoftonline.com/<tenant ID>/v2.0"
            disabled={on}
          />
          <span className="hint">The address of the company's sign-in service. LUMINA reads the rest from it.</span>
        </label>
        <label className="field">
          Client ID
          <input className="mono" {...text("client_id")} disabled={on} />
          {on && <span className="hint">Set it to Test to change these three.</span>}
        </label>
        <div className="sb-row">
          <label className="field">
            LUMINA proves itself with
            <select value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
              <option value="secret">a client secret</option>
              <option value="certificate">a certificate</option>
            </select>
          </label>
          <label className="field">
            Expires on
            <input
              type="date"
              {...text("credential_expires_on")}
              disabled={kind === "certificate"}
              title={kind === "certificate" ? "LUMINA reads it from the certificate" : undefined}
            />
          </label>
        </div>
        <label className="field">
          {kind === "secret" ? "Client secret" : "Private key and certificate (PEM)"}
          {kind === "secret" ? (
            <input
              type="password"
              autoComplete="new-password"
              value={credential}
              onChange={(e) => setCredential(e.target.value)}
              placeholder={stored ? "Set (stays hidden). Type to replace." : "Not set"}
            />
          ) : (
            <textarea
              className="mono"
              rows={4}
              value={credential}
              onChange={(e) => setCredential(e.target.value)}
              placeholder={
                stored
                  ? "Set (stays hidden). Paste to replace."
                  : "-----BEGIN PRIVATE KEY----- … -----BEGIN CERTIFICATE----- …"
              }
            />
          )}
        </label>
        <details className="csi-more">
          <summary>More settings</summary>
          <div className="sb-row">
            <label className="field">
              Field with the person's name
              <input className="mono" {...text("name_field")} />
            </label>
            <label className="field">
              Signed in for (hours)
              <input
                type="number"
                min={1}
                max={168}
                value={form.hours}
                onChange={(e) => setForm({ ...form, hours: Number(e.target.value) })}
              />
            </label>
            <label className="field">
              Scopes
              <input className="mono" {...text("scopes")} />
            </label>
            <label className="field">
              Company CA bundle (a file on the server)
              <input className="mono" {...text("ca_bundle")} placeholder="/etc/pki/tls/certs/ca-bundle.crt" />
            </label>
          </div>
        </details>
        <div className="proxy-actions">
          {msg && <span className={msg.ok ? "tag ok" : "error"}>{msg.text}</span>}
          <button type="submit" className="btn pri" disabled={busy}>
            Save
          </button>
        </div>
      </form>
    </section>
  );
}

/** What the IT team has to register for LUMINA. */
function ForIt({ now }: { now: SignInSettings }) {
  const address = now.address || "https://<LUMINA's address>";
  return (
    <section className="card" aria-labelledby="csi-it">
      <h2 id="csi-it">What your IT team registers</h2>
      <p className="csi-p">A web application with a server (confidential client), authorization code flow with PKCE:</p>
      <dl className="csi-dl">
        <dt>Redirect address</dt>
        <dd className="mono">{address + now.callback_path}</dd>
        <dt>Address after signing out</dt>
        <dd className="mono">{address + now.signed_out_path}</dd>
        <dt>Scopes</dt>
        <dd className="mono">{now.scopes}</dd>
      </dl>
    </section>
  );
}

function TryIt({ now, onAdmin }: { now: SignInSettings; onAdmin: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const t = now.test;

  async function go() {
    setBusy(true);
    setError(null);
    try {
      window.location.assign((await signInApi.tryIt()).url);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  async function makeAdmin(id: string) {
    setBusy(true);
    setError(null);
    try {
      await peopleApi.setAdmin(id, true);
      onAdmin();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" aria-labelledby="csi-t">
      <h2 id="csi-t">Try it</h2>
      <p className="csi-p">
        You sign in on the company's page and come back here. LUMINA shows what it was told about you.
        Nothing else changes, except that you are then listed on the page{" "}
        <Link to="/admin/people">People</Link>.
      </p>
      <div>
        <button className="btn" disabled={busy || now.mode === "off"} onClick={() => void go()}>
          {now.mode === "off" ? "Set it to Test first" : "Try the sign-in"}
        </button>
      </div>
      {error && <div className="error">{error}</div>}
      {t && (
        <div className="csi-res">
          <span className={`tag ${t.ok ? (t.current ? "ok" : "old") : "fail"}`}>
            {t.ok ? "It worked" : "It didn't work"}
          </span>{" "}
          <span className="muted">
            {fmtWhen(t.at)}, by {t.by}
            {!t.current && ". The settings changed since then, so try it again."}
          </span>
          {t.ok ? (
            <dl className="csi-dl">
              <dt>Name</dt>
              <dd>
                <strong>{t.name}</strong> <span className="muted">(from {t.name_from})</span>
              </dd>
              <dt>E-mail</dt>
              <dd>{t.email || "not sent"}</dd>
              <dt>Fields sent</dt>
              <dd className="mono">{t.fields.join(", ")}</dd>
              {t.person_id && (
                <>
                  <dt>Role</dt>
                  <dd>
                    {t.is_admin ? (
                      "LUMINA Admin"
                    ) : (
                      <button className="btn" disabled={busy} onClick={() => void makeAdmin(t.person_id!)}>
                        Make {t.name} a LUMINA Admin
                      </button>
                    )}
                  </dd>
                </>
              )}
            </dl>
          ) : (
            <pre className="sb-out">{t.message}</pre>
          )}
        </div>
      )}
    </section>
  );
}
