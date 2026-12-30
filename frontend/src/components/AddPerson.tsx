import { useState, type FormEvent } from "react";
import { peopleApi, ROLE_LABELS, type AdminProject, type Person, type ProjectRoleName } from "../api";
import { firstPassword, idFor, MIN_PASSWORD } from "../passwords";
import { Dialog } from "./Dialog";
import { Snippet } from "./Snippet";

/** The roles in a project, as options. ``user``: also the one of whoever only opens it, which is for
 * company accounts (F-56). */
export function RoleOptions({ user = false }: { user?: boolean }) {
  const roles = (Object.keys(ROLE_LABELS) as ProjectRoleName[]).filter((r) => user || r !== "user");
  return (
    <>
      {roles.map((r) => (
        <option key={r} value={r}>
          {ROLE_LABELS[r]}
        </option>
      ))}
    </>
  );
}

/** Where someone goes first: LUMINA Admin, or the page of their project. LUMINA can be served below
 * another address, so it is cut off from this page's own. */
function firstPage(p: Person): string {
  const lumina = window.location.href.split("/admin/")[0];
  const role = p.roles[0];
  if (p.admin || !role) return `${lumina}/admin`;
  return `${lumina}/${role.role === "project_admin" ? "manage" : "graphs"}/${role.project_key}`;
}

/** What someone gets from the LUMINA Admin. It is shown this once: LUMINA can't read a password again. */
export function HandOver({ p, password }: { p: Person; password: string }) {
  return (
    <>
      <p className="ppl-hand">
        {p.login?.shared
          ? "Everyone who uses this ID needs the new password."
          : `Send this to ${p.name}. LUMINA doesn't send it, and shows the password only now. They choose their own when they first sign in.`}
      </p>
      <Snippet
        title={p.login?.shared ? "To send" : `For ${p.name}`}
        text={`LUMINA: ${firstPage(p)}\nID: ${p.login?.login_id}\nPassword: ${password}`}
      />
    </>
  );
}

/** A first password, made up here. It can be typed over. */
export function FirstPassword({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <div className="ppl-pw">
      <label className="field">
        First password
        <input
          className="mono"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          autoComplete="off"
          spellCheck={false}
          minLength={MIN_PASSWORD}
          required
        />
      </label>
      <button type="button" className="btn" onClick={() => onChange(firstPassword())}>
        Make another
      </button>
    </div>
  );
}

interface RoleLine {
  project_id: string;
  role: ProjectRoleName;
}

/** Someone new: their name, an ID, a first password, and what they look after. */
export function AddPerson({
  projects,
  projectId,
  onDone,
  onClose,
}: {
  projects: AdminProject[];
  /** The project it was opened for, if any. */
  projectId?: string;
  onDone: () => void;
  onClose: () => void;
}) {
  const [name, setName] = useState("");
  const [typedId, setTypedId] = useState<string | null>(null);
  const [password, setPassword] = useState(firstPassword);
  const [admin, setAdmin] = useState(false);
  const [lines, setLines] = useState<RoleLine[]>([{ project_id: projectId ?? "", role: "graph_manager" }]);
  const [made, setMade] = useState<Person | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loginId = typedId ?? idFor(name);
  const roles = admin ? [] : lines.filter((l) => l.project_id);
  const change = (i: number, to: Partial<RoleLine>) =>
    setLines(lines.map((l, n) => (n === i ? { ...l, ...to } : l)));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setMade(await peopleApi.add({ name, login_id: loginId, password, admin, roles }));
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (made) {
    return (
      <Dialog title={`${made.name} can sign in now`} onClose={onClose}>
        <HandOver p={made} password={password} />
        <div className="dlg-actions">
          <button className="btn pri" onClick={onClose}>
            Done
          </button>
        </div>
      </Dialog>
    );
  }
  return (
    <Dialog title="Add a person" onClose={onClose}>
      <form className="ppl-dlg" onSubmit={submit}>
        <div className="row">
          <label className="field">
            Name
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="First and last name"
              autoComplete="off"
              maxLength={80}
              required
            />
          </label>
          <label className="field">
            ID to sign in with
            <input
              className="mono"
              value={loginId}
              onChange={(e) => setTypedId(e.target.value)}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={64}
              required
            />
          </label>
        </div>
        <FirstPassword value={password} onChange={setPassword} />

        <section aria-labelledby="add-r">
          <h3 id="add-r">What they look after</h3>
          <label className={admin ? "choice on" : "choice"}>
            <input type="checkbox" checked={admin} onChange={(e) => setAdmin(e.target.checked)} />
            <span>
              <strong>LUMINA Admin</strong>
              <small>Everything: all projects, skills, models, people, scripts, the audit log.</small>
            </span>
          </label>
          {!admin && (
            <>
              {lines.map((line, i) => (
                <div className="ppl-line" key={i}>
                  <select
                    className="ppl-what"
                    aria-label={i ? `Project ${i + 1}` : "Project"}
                    value={line.project_id}
                    onChange={(e) => change(i, { project_id: e.target.value })}
                  >
                    <option value="">Choose a project</option>
                    {projects
                      .filter((p) => p.id === line.project_id || !lines.some((l) => l.project_id === p.id))
                      .map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} ({p.key})
                        </option>
                      ))}
                  </select>
                  <select
                    aria-label={i ? `Role ${i + 1}` : "Role"}
                    value={line.role}
                    onChange={(e) => change(i, { role: e.target.value as ProjectRoleName })}
                  >
                    <RoleOptions />
                  </select>
                </div>
              ))}
              {lines.length < projects.length && lines.every((l) => l.project_id) && (
                <button
                  type="button"
                  className="lk"
                  onClick={() => setLines([...lines, { project_id: "", role: "graph_manager" }])}
                >
                  One more project
                </button>
              )}
              <p className="muted ppl-sub">
                A Graph Manager looks after the project's code graph. A Project Admin does that too, and changes
                the project's skills and instructions.
              </p>
            </>
          )}
        </section>

        {error && <div className="error">{error}</div>}
        <div className="dlg-actions">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button
            type="submit"
            className="btn pri"
            disabled={busy || !name.trim() || !loginId || password.length < MIN_PASSWORD || !(admin || roles.length)}
          >
            Add
          </button>
        </div>
      </form>
    </Dialog>
  );
}
