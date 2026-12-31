import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  adminApi,
  peopleApi,
  ROLE_LABELS,
  type AdminProject,
  type Person,
  type ProjectRoleName,
  type TypedName,
} from "../../api";
import { AddPerson, FirstPassword, HandOver, RoleOptions } from "../../components/AddPerson";
import { Dialog } from "../../components/Dialog";
import { EarlierRolesCard } from "../../components/EarlierRoles";
import { PersonSelect } from "../../components/PersonSelect";
import { count, fmtWhen } from "../../format";
import { useLogin } from "../../identity";
import { firstPassword, MIN_PASSWORD } from "../../passwords";
import { useAsync } from "../../useAsync";
import { PeopleTabs } from "./AdminAccessRequests";

const EVERYONE = 1000;
const NOBODY = "none"; // in the list of projects: whoever has no role at all

/** /admin/people: who may do what, with which login or company account; who is blocked; and with
 * company sign-in, whose a typed name is. ``?add=1`` opens the form for someone new. */
export function AdminPeople() {
  const [typing, setTyping] = useState("");
  const [q, setQ] = useState("");
  const [projectId, setProjectId] = useState("");
  const projects = useAsync(() => adminApi.projects());
  const found = useAsync(
    () => peopleApi.list(projectId === NOBODY ? { q, no_role: true } : { q, project_id: projectId }),
    [q, projectId],
  );
  const [openId, setOpenId] = useState<string | null>(null);
  const [asked, setAsked] = useSearchParams();

  useEffect(() => {
    const later = setTimeout(() => setQ(typing.trim()), 250);
    return () => clearTimeout(later);
  }, [typing]);

  const data = found.data;
  const all = !q && !projectId;
  const open = data?.people.find((p) => p.id === openId);
  // MCP keys and earlier names belong to people only once the company sign-in says who they are.
  const company = Boolean(data && (data.sign_in_on || data.people.some((p) => p.company)));
  return (
    <>
      <div className="adm-head">
        <div>
          <h1>People</h1>
          <p>
            {data?.access_on
              ? "Who may open which project, and who looks after them."
              : data?.sign_in_on
                ? "Everybody who signed in with their company account. Give a role to those who look after a project, or LUMINA."
                : "Who looks after LUMINA and its projects. Several people can have the same role. Whoever only runs investigations needs no ID."}
          </p>
        </div>
        {data && (
          <button className={data.sign_in_on ? "btn" : "btn pri"} onClick={() => setAsked({ add: "1" })}>
            {data.sign_in_on ? "Add an ID for a LUMINA Admin" : "Add a person"}
          </button>
        )}
      </div>
      {data?.access_on && <PeopleTabs />}
      <div className="adm-scroll">
        {company && !data?.sign_in_on && (
          <p className="ppl-off">
            <Link to="/admin/sign-in">Company sign-in</Link> is not on. Until it is, the roles of company
            accounts open nothing: people need an ID and a password.
          </p>
        )}
        {data && all && <EarlierRolesCard earlier={data.earlier} onDone={found.reload} />}
        <div className="ppl-find">
          <label className="field">
            Search
            <input
              type="search"
              value={typing}
              onChange={(e) => setTyping(e.target.value)}
              placeholder={company ? "Name, ID, e-mail or earlier name" : "Name or ID"}
            />
          </label>
          <label className="field">
            Role in
            <select value={projectId} onChange={(e) => setProjectId(e.target.value)}>
              <option value="">any project, or none</option>
              {(projects.data ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.key})
                </option>
              ))}
              {company && <option value={NOBODY}>no project yet</option>}
            </select>
          </label>
        </div>
        {found.error && <div className="error">{found.error}</div>}
        {data && (
          <section className="card scroll" aria-label="People">
            <table className="t">
              <thead>
                <tr>
                  <th scope="col">Person</th>
                  <th scope="col">Roles</th>
                  <th scope="col">Signed in</th>
                  {company && (
                    <th scope="col" className="num">
                      MCP keys
                    </th>
                  )}
                  <th scope="col">
                    <span className="sr">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.people.map((p) => (
                  <Row
                    key={p.id}
                    p={p}
                    limited={data.access_on}
                    company={company}
                    onOpen={() => setOpenId(p.id)}
                  />
                ))}
                {data.people.length === 0 && (
                  <tr>
                    <td colSpan={5} className="muted" style={{ padding: 18 }}>
                      {all ? "Nobody yet." : "Nobody fits."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </section>
        )}
        {data && data.total > data.people.length && (
          <p className="muted ppl-more">
            The first {data.people.length} of {count(data.total, "person", "people")}. Search to find the others.
          </p>
        )}
        {data && company && all && data.typed_names.length > 0 && (
          <TypedNames names={data.typed_names} onDone={found.reload} />
        )}
      </div>
      {open && (
        <PersonDialog
          p={open}
          projects={projects.data ?? []}
          on={Boolean(data?.sign_in_on)}
          limited={Boolean(data?.access_on)}
          onDone={found.reload}
          onClose={() => setOpenId(null)}
        />
      )}
      {asked.has("add") && data && projects.data && (
        <AddPerson
          projects={projects.data}
          projectId={asked.get("project") ?? undefined}
          company={Boolean(data?.sign_in_on)}
          onDone={found.reload}
          onClose={() => setAsked({}, { replace: true })}
        />
      )}
    </>
  );
}

function Row({
  p,
  limited,
  company,
  onOpen,
}: {
  p: Person;
  /** Without a role, nobody opens a project. */
  limited: boolean;
  company: boolean;
  onOpen: () => void;
}) {
  return (
    <tr className={p.blocked_at ? "mk-revoked" : undefined}>
      <th scope="row" className="long wide" style={{ fontWeight: 600 }}>
        {p.name} {p.blocked_at && <span className="tag fail">Blocked</span>}
        {p.login?.shared && <span className="tag warn">Shared</span>}
        <div className="muted ppl-sub">
          {p.login && (
            <>
              ID <span className="mono">{p.login.login_id}</span>
            </>
          )}
          {p.login && p.email && ", "}
          {p.email}
          {p.typed_names.length > 0 && (
            <>
              {(p.login || p.email) && ", "}earlier: {p.typed_names.join(", ")}
            </>
          )}
        </div>
      </th>
      <td className="long wide">
        {p.admin && <div>LUMINA Admin</div>}
        {p.roles.map((r) => (
          <div key={r.project_id}>
            {ROLE_LABELS[r.role]} of {r.project_key}
          </div>
        ))}
        {!p.admin &&
          p.roles.length === 0 &&
          (limited && p.company ? <span className="tag old">No project yet</span> : <span className="muted">None</span>)}
      </td>
      <td>
        {p.last_sign_in_at ? (
          fmtWhen(p.last_sign_in_at)
        ) : (
          <span className="muted">{p.company ? "Only tried it" : "Not yet"}</span>
        )}
        {p.signed_in ? (
          <div className="muted ppl-sub">still signed in</div>
        ) : (
          p.login?.must_change && p.last_sign_in_at && <div className="muted ppl-sub">has a new link</div>
        )}
      </td>
      {company && <td className="num">{p.mcp_keys}</td>}
      <td>
        <button className="lk" onClick={onOpen} aria-label={`Change ${p.name}`}>
          Change
        </button>
      </td>
    </tr>
  );
}

/** Someone's ID and password: a new link when they forgot theirs, or none any more. */
function LoginPart({ p, on, onDone, onGone }: { p: Person; on: boolean; onDone: () => void; onGone: () => void }) {
  const mine = useLogin()?.login_id === p.login?.login_id;
  const [step, setStep] = useState<"password" | "sent" | "remove" | null>(null);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!p.login) return null;
  const shared = p.login.shared;

  async function run(change: () => Promise<unknown>, then: () => void) {
    setBusy(true);
    setError(null);
    try {
      await change();
      then();
      onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="ppl-l">
      <h3 id="ppl-l">ID and password</h3>
      <div className="ppl-line">
        <span className="ppl-what mono">{p.login.login_id}</span>
        {!step &&
          (mine ? (
            <Link to="/admin/password">Change your password</Link>
          ) : (
            <>
              <button
                className="lk"
                onClick={() => {
                  setPassword(firstPassword());
                  setStep("password");
                }}
              >
                {shared ? "New password…" : "New link…"}
              </button>
              <button className="lk red" onClick={() => setStep("remove")}>
                Remove…
              </button>
            </>
          ))}
      </div>
      {shared && (
        <p className="muted ppl-sub">
          Several people know this password. It is from the time before everyone had their own ID. Once they do,
          remove it.
        </p>
      )}
      {step === "password" && (
        <form
          className="ppl-dlg"
          onSubmit={(e) => {
            e.preventDefault();
            void run(
              () => peopleApi.setPassword(p.id, password),
              () => setStep("sent"),
            );
          }}
        >
          {shared && <FirstPassword value={password} onChange={setPassword} />}
          <p className="muted ppl-sub">
            {shared
              ? "The old password stops working and whoever uses it is signed out."
              : `With the new link ${p.name} chooses a new password. The old one stops working, and they are signed out.`}
          </p>
          <div className="dlg-actions">
            <button type="button" className="btn" onClick={() => setStep(null)}>
              Cancel
            </button>
            <button type="submit" className="btn pri" disabled={busy || password.length < MIN_PASSWORD}>
              {shared ? "Set this password" : "Get the link"}
            </button>
          </div>
        </form>
      )}
      {step === "sent" && <HandOver p={p} password={password} company={on} again={!p.login.must_change || Boolean(p.last_sign_in_at)} />}
      {step === "remove" && (
        <div className="ppl-block">
          <p>
            {shared ? "Whoever uses it" : p.name} is signed out at once, and this ID opens nothing any more.
            {!p.company && " Its roles go too."} What was done with it stays in the audit log.
          </p>
          <div className="dlg-actions">
            <button className="btn" onClick={() => setStep(null)}>
              Cancel
            </button>
            <button className="btn pri" disabled={busy} onClick={() => void run(() => peopleApi.removeLogin(p.id), onGone)}>
              Remove {p.login.login_id}
            </button>
          </div>
        </div>
      )}
      {error && <div className="error">{error}</div>}
    </section>
  );
}

/** One person: login, roles, earlier names, blocking. Every change counts at once. */
function PersonDialog({
  p,
  projects,
  on,
  limited,
  onDone,
  onClose,
}: {
  p: Person;
  projects: AdminProject[];
  /** Company sign-in is on. */
  on: boolean;
  /** Without a role, nobody opens a project. */
  limited: boolean;
  onDone: () => void;
  onClose: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [projectId, setProjectId] = useState("");
  const [role, setRole] = useState<ProjectRoleName | "">("");
  const users = p.company && on; // only a company account can be a User

  async function run(change: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await change();
      onDone();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  const without = projects.filter((x) => !p.roles.some((r) => r.project_id === x.id));
  return (
    <Dialog title={p.name} onClose={onClose}>
      <div className="ppl-dlg">
        <p className="muted ppl-sub">
          {p.email && `${p.email} · `}
          {p.last_sign_in_at ? `Last signed in: ${fmtWhen(p.last_sign_in_at)}` : "Never signed in"}
          {p.login?.created_by && ` · Added by ${p.login.created_by}`}
        </p>
        <LoginPart p={p} on={on} onDone={onDone} onGone={onClose} />
        <label className={p.admin ? "choice on" : "choice"}>
          <input
            type="checkbox"
            checked={p.admin}
            disabled={busy}
            onChange={(e) => void run(() => peopleApi.setAdmin(p.id, e.target.checked))}
          />
          <span>
            <strong>LUMINA Admin</strong>
            <small>Everything: all projects, skills, models, people, scripts, the audit log.</small>
          </span>
        </label>

        <section aria-labelledby="ppl-r">
          <h3 id="ppl-r">Roles in projects</h3>
          {p.roles.map((r) => (
            <div className="ppl-line" key={r.project_id}>
              <span className="ppl-what">{r.project_name}</span>
              <select
                aria-label={`Role in ${r.project_name}`}
                value={r.role}
                disabled={busy}
                onChange={(e) =>
                  void run(() => peopleApi.setRole(p.id, r.project_id, e.target.value as ProjectRoleName))
                }
              >
                <RoleOptions user={users || r.role === "user"} />
              </select>
              <button
                className="lk"
                disabled={busy}
                aria-label={`Take the role in ${r.project_name} away`}
                onClick={() => void run(() => peopleApi.setRole(p.id, r.project_id, null))}
              >
                Take away
              </button>
            </div>
          ))}
          {without.length > 0 && (
            <div className="ppl-line">
              <select
                className="ppl-what"
                aria-label="Project"
                value={projectId}
                onChange={(e) => setProjectId(e.target.value)}
              >
                <option value="">Choose a project</option>
                {without.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name} ({x.key})
                  </option>
                ))}
              </select>
              <select
                aria-label="Role"
                value={role}
                onChange={(e) => setRole(e.target.value as ProjectRoleName | "")}
              >
                <RoleOptions user={users} ask />
              </select>
              <button
                className="btn"
                disabled={busy || !projectId || !role}
                onClick={async () => {
                  if (!role || !(await run(() => peopleApi.setRole(p.id, projectId, role)))) return;
                  setProjectId("");
                  setRole("");
                }}
              >
                Give
              </button>
            </div>
          )}
          <p className="muted ppl-sub">
            {users && !limited && "Everyone opens every project now, so the role User counts once project access is on. "}
            {users && limited
              ? "A User runs investigations and reads reports. A Graph Manager also looks after the code graph. A Project Admin does all of this, changes skills and instructions, and lets people in."
              : "A Graph Manager looks after the project's code graph. A Project Admin does that too, and changes the project's skills and instructions."}
          </p>
        </section>

        {p.typed_names.length > 0 && (
          <section aria-labelledby="ppl-n">
            <h3 id="ppl-n">Earlier names</h3>
            {p.typed_names.map((name) => (
              <div className="ppl-line" key={name}>
                <span className="ppl-what">{name}</span>
                <button
                  className="lk"
                  disabled={busy}
                  aria-label={`${name} is someone else`}
                  onClick={() => void run(() => peopleApi.unlinkName(p.id, name))}
                >
                  Not theirs
                </button>
              </div>
            ))}
          </section>
        )}

        {error && <div className="error">{error}</div>}
        {asking ? (
          <div className="ppl-block">
            <p>
              {p.name} is signed out at once and can't sign in again. {p.company && "Their MCP keys stop. "}What
              they did stays, and you can let them in again.
            </p>
            <p>
              Everyone who is signed in with a shared ID has to sign in again, in case it was them. If they know
              such a password, change or remove that one too.
            </p>
            <div className="dlg-actions">
              <button className="btn" onClick={() => setAsking(false)}>
                Cancel
              </button>
              <button
                className="btn pri"
                disabled={busy}
                onClick={async () => {
                  if (await run(() => peopleApi.block(p.id))) setAsking(false);
                }}
              >
                Block {p.name}
              </button>
            </div>
          </div>
        ) : (
          <div className="dlg-actions ppl-end">
            {p.blocked_at ? (
              <>
                <span className="muted">
                  Blocked {fmtWhen(p.blocked_at)} by {p.blocked_by}.
                </span>
                <button className="btn" disabled={busy} onClick={() => void run(() => peopleApi.unblock(p.id))}>
                  Let them in again
                </button>
              </>
            ) : (
              <button className="lk red" onClick={() => setAsking(true)}>
                Block…
              </button>
            )}
            <button className="btn pri" onClick={onClose}>
              Done
            </button>
          </div>
        )}
      </div>
    </Dialog>
  );
}

/** Names from the time when people typed one. Nothing is rewritten when a name gets its person: they
 * may then cancel and delete what was started under it, and its MCP keys are theirs. */
function TypedNames({ names, onDone }: { names: TypedName[]; onDone: () => void }) {
  const people = useAsync(() => peopleApi.list({ limit: EVERYONE }));
  const [picked, setPicked] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  async function link(name: string) {
    setError(null);
    try {
      await peopleApi.linkName(picked[name], name);
      onDone();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <section className="card scroll" aria-labelledby="ppl-t">
      <div className="ppl-th">
        <h2 id="ppl-t">Names that were typed</h2>
        <p className="muted">
          From the time before the company sign-in. Say whose a name is, and that person can cancel and delete
          what they started under it, and their old MCP key goes on. The investigations keep showing the typed
          name. LUMINA never guesses: anyone could have typed any name.
        </p>
        {error && <div className="error">{error}</div>}
      </div>
      <table className="t">
        <thead>
          <tr>
            <th scope="col">Typed name</th>
            <th scope="col" className="num">
              Investigations
            </th>
            <th scope="col" className="num">
              MCP keys
            </th>
            <th scope="col">Last used</th>
            <th scope="col">Belongs to</th>
          </tr>
        </thead>
        <tbody>
          {names.map((n) => (
            <tr key={n.name}>
              <th scope="row" className="long wide" style={{ fontWeight: 600 }}>
                {n.name}
              </th>
              <td className="num">{n.investigations}</td>
              <td className="num">{n.mcp_keys}</td>
              <td>{n.last_at ? fmtWhen(n.last_at) : <span className="muted">Never</span>}</td>
              <td>
                <span className="ppl-link">
                  <PersonSelect
                    people={(people.data?.people ?? []).filter((p) => p.company)}
                    label={`Who is ${n.name}?`}
                    value={picked[n.name] ?? ""}
                    onChange={(id) => setPicked({ ...picked, [n.name]: id })}
                  />
                  <button
                    className="btn"
                    disabled={!picked[n.name]}
                    aria-label={`Save who ${n.name} is`}
                    onClick={() => void link(n.name)}
                  >
                    Save
                  </button>
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
