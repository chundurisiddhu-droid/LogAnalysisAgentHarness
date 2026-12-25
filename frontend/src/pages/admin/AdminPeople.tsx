import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  adminApi,
  peopleApi,
  ROLE_LABELS,
  type AdminProject,
  type Person,
  type ProjectRoleName,
  type TypedName,
} from "../../api";
import { Dialog } from "../../components/Dialog";
import { PersonSelect } from "../../components/PersonSelect";
import { count, fmtWhen } from "../../format";
import { useAsync } from "../../useAsync";

const EVERYONE = 1000;

/** /admin/people: who may do what, who is blocked, and whose a typed name is (company sign-in). */
export function AdminPeople() {
  const [typing, setTyping] = useState("");
  const [q, setQ] = useState("");
  const [projectId, setProjectId] = useState("");
  const projects = useAsync(() => adminApi.projects());
  const found = useAsync(() => peopleApi.list({ q, project_id: projectId }), [q, projectId]);
  const [openId, setOpenId] = useState<string | null>(null);

  useEffect(() => {
    const later = setTimeout(() => setQ(typing.trim()), 250);
    return () => clearTimeout(later);
  }, [typing]);

  const data = found.data;
  const all = !q && !projectId;
  const open = data?.people.find((p) => p.id === openId);
  return (
    <>
      <div className="adm-head">
        <div>
          <h1>People</h1>
          <p>
            Everyone who signed in with their company account: their roles, their earlier names, and who is
            blocked.
          </p>
        </div>
      </div>
      <div className="adm-scroll">
        {data && !data.sign_in_on && (
          <p className="ppl-off">
            <Link to="/admin/sign-in">Company sign-in</Link> is not on. Roles given here count from the day it
            is; until then the passwords do.
          </p>
        )}
        <div className="ppl-find">
          <label className="field">
            Search
            <input
              type="search"
              value={typing}
              onChange={(e) => setTyping(e.target.value)}
              placeholder="Name, e-mail or earlier name"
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
                  <th scope="col" className="num">
                    MCP keys
                  </th>
                  <th scope="col">
                    <span className="sr">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.people.map((p) => (
                  <Row key={p.id} p={p} onOpen={() => setOpenId(p.id)} />
                ))}
                {data.people.length === 0 && (
                  <tr>
                    <td colSpan={5} className="muted" style={{ padding: 18 }}>
                      {all
                        ? "Nobody yet. People are listed after they signed in for the first time. Whoever tries the sign-in on the page Company sign-in is listed too."
                        : "Nobody fits."}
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
        {data && all && data.typed_names.length > 0 && (
          <TypedNames names={data.typed_names} onDone={found.reload} />
        )}
      </div>
      {open && (
        <PersonDialog
          p={open}
          projects={projects.data ?? []}
          onDone={found.reload}
          onClose={() => setOpenId(null)}
        />
      )}
    </>
  );
}

function Row({ p, onOpen }: { p: Person; onOpen: () => void }) {
  return (
    <tr className={p.blocked_at ? "mk-revoked" : undefined}>
      <th scope="row" className="long wide" style={{ fontWeight: 600 }}>
        {p.name} {p.blocked_at && <span className="tag fail">Blocked</span>}
        <div className="muted ppl-sub">
          {p.email}
          {p.typed_names.length > 0 && (
            <>
              {p.email && ", "}earlier: {p.typed_names.join(", ")}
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
        {!p.admin && p.roles.length === 0 && <span className="muted">None</span>}
      </td>
      <td>
        {p.last_sign_in_at ? fmtWhen(p.last_sign_in_at) : <span className="muted">Only tried it</span>}
        {p.signed_in && <div className="muted ppl-sub">still signed in</div>}
      </td>
      <td className="num">{p.mcp_keys}</td>
      <td>
        <button className="lk" onClick={onOpen} aria-label={`Change ${p.name}`}>
          Change
        </button>
      </td>
    </tr>
  );
}

/** One person: roles, earlier names, blocking. Every change counts at once. */
function PersonDialog({
  p,
  projects,
  onDone,
  onClose,
}: {
  p: Person;
  projects: AdminProject[];
  onDone: () => void;
  onClose: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [projectId, setProjectId] = useState("");
  const [role, setRole] = useState<ProjectRoleName>("graph_manager");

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
          {p.email}
          {p.email && p.last_sign_in_at && " · "}
          {p.last_sign_in_at && `Last signed in: ${fmtWhen(p.last_sign_in_at)}`}
        </p>
        <label className={p.admin ? "choice on" : "choice"}>
          <input
            type="checkbox"
            checked={p.admin}
            disabled={busy}
            onChange={(e) => void run(() => peopleApi.setAdmin(p.id, e.target.checked))}
          />
          <span>
            <strong>LUMINA Admin</strong>
            <small>Everything: all projects, models, people, script approvals, the audit log.</small>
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
                <RoleOptions />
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
                onChange={(e) => setRole(e.target.value as ProjectRoleName)}
              >
                <RoleOptions />
              </select>
              <button
                className="btn"
                disabled={busy || !projectId}
                onClick={async () => {
                  if (await run(() => peopleApi.setRole(p.id, projectId, role))) setProjectId("");
                }}
              >
                Give
              </button>
            </div>
          )}
          <p className="muted ppl-sub">
            A Graph Manager looks after the project's code graph. A Project Admin does that too, and changes
            the project's agent setup.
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
              {p.name} is signed out at once and can't sign in again. Their MCP keys stop. What they did stays,
              and you can let them in again.
            </p>
            <p>
              If they know the password of LUMINA Admin, <Link to="/admin/password">change it</Link> too.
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

function RoleOptions() {
  return (
    <>
      {(Object.keys(ROLE_LABELS) as ProjectRoleName[]).map((r) => (
        <option key={r} value={r}>
          {ROLE_LABELS[r]}
        </option>
      ))}
    </>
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
              Questions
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
              <td className="num">{n.questions}</td>
              <td className="num">{n.mcp_keys}</td>
              <td>{n.last_at ? fmtWhen(n.last_at) : <span className="muted">Never</span>}</td>
              <td>
                <span className="ppl-link">
                  <PersonSelect
                    people={people.data?.people ?? []}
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
