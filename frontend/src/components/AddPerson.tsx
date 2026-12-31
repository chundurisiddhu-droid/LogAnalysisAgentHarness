import { useState, type FormEvent } from "react";
import { peopleApi, ROLE_LABELS, type AdminProject, type Person, type ProjectRoleName } from "../api";
import { firstPassword, idFor, linkFor, MIN_PASSWORD } from "../passwords";
import { LOGIN_PAGE, whatTheyAre } from "../roles";
import { Dialog } from "./Dialog";
import { Snippet } from "./Snippet";

/** The roles in a project, as options. ``user``: also the one of whoever only opens it, which is for
 * company accounts (F-56). ``ask``: none is chosen beforehand. */
export function RoleOptions({ user = false, ask = false }: { user?: boolean; ask?: boolean }) {
  const roles = (Object.keys(ROLE_LABELS) as ProjectRoleName[]).filter((r) => user || r !== "user");
  return (
    <>
      {ask && <option value="">Choose a role</option>}
      {roles.map((r) => (
        <option key={r} value={r}>
          {ROLE_LABELS[r]}
        </option>
      ))}
    </>
  );
}

/** The address of LUMINA. It can be served below another one, so it is cut off from this page's own. */
const lumina = () => window.location.href.split("/admin/")[0];

/** What a LUMINA Admin sends to someone, with the link that works once. */
function message(p: Person, first: string, company: boolean, again: boolean): string {
  const id = p.login?.login_id ?? "";
  if (p.login?.shared) return `Click Admin login at ${lumina()}\nID: ${id}\nPassword: ${first}`;
  const roles = p.roles.flatMap((r) => (r.role === "user" ? [] : [{ project_name: r.project_name, role: r.role }]));
  const what = again ? "here is a new link for LUMINA" : `you are ${whatTheyAre({ admin: p.admin, roles })} in LUMINA`;
  const then = company
    ? `Your ID is ${id}. It lets you in at ${lumina()}${LOGIN_PAGE} when the company sign-in doesn't answer.`
    : `After that, click Admin login at ${lumina()}\nYour ID is ${id}`;
  return `Hello ${p.name}, ${what}.\n\nChoose your password here. The link works once:\n${lumina()}${linkFor(id, first)}\n\n${then}`;
}

/** What someone gets from the LUMINA Admin. It is shown this once: LUMINA can't read a password again. */
export function HandOver({
  p,
  password,
  company,
  again = false,
}: {
  p: Person;
  password: string;
  /** Company sign-in is on. */
  company: boolean;
  /** They had a password before. */
  again?: boolean;
}) {
  return (
    <>
      <p className="ppl-hand">
        {p.login?.shared
          ? "Everyone who uses this ID needs the new password."
          : `LUMINA doesn't send it, and shows the link only now. It works once, and only for ${p.name}.`}
      </p>
      <Snippet title={p.login?.shared ? "To send" : `For ${p.name}`} text={message(p, password, company, again)} />
    </>
  );
}

/** A new password for an ID that several people use, made up here. It can be typed over. */
export function FirstPassword({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <div className="ppl-pw">
      <label className="field">
        New password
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
  role: ProjectRoleName | "";
}

const NEW_LINE: RoleLine = { project_id: "", role: "" };
const ADMIN = "lumina_admin";

/** Someone new: their name, an ID, and what they look after. They choose their password themselves. */
export function AddPerson({
  projects,
  projectId,
  company,
  onDone,
  onClose,
}: {
  projects: AdminProject[];
  /** The project it was opened for, if any. */
  projectId?: string;
  /** Company sign-in is on: then only a LUMINA Admin's ID opens something. */
  company: boolean;
  onDone: () => void;
  onClose: () => void;
}) {
  const [name, setName] = useState("");
  const [typedId, setTypedId] = useState<string | null>(null);
  const [first] = useState(firstPassword);
  const [everything, setEverything] = useState(false);
  const [lines, setLines] = useState<RoleLine[]>([{ ...NEW_LINE, project_id: projectId ?? "" }]);
  const [made, setMade] = useState<Person | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const admin = company || everything;
  const loginId = typedId ?? idFor(name);
  const roles = admin ? [] : lines.flatMap((l) => (l.project_id && l.role ? [{ project_id: l.project_id, role: l.role }] : []));
  const complete = admin || (roles.length > 0 && lines.every((l) => Boolean(l.project_id) === Boolean(l.role)));
  const change = (i: number, to: Partial<RoleLine>) =>
    setLines(lines.map((l, n) => (n === i ? { ...l, ...to } : l)));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setMade(await peopleApi.add({ name, login_id: loginId, password: first, admin, roles }));
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (made) {
    return (
      <Dialog title={`Send this to ${made.name}`} onClose={onClose}>
        <HandOver p={made} password={first} company={company} />
        <div className="dlg-actions">
          <button className="btn pri" onClick={onClose}>
            Done
          </button>
        </div>
      </Dialog>
    );
  }
  return (
    <Dialog title={company ? "Add an ID for a LUMINA Admin" : "Add a person"} onClose={onClose}>
      <form className="ppl-dlg" onSubmit={submit}>
        {company && (
          <p className="ppl-hand">
            It opens LUMINA Admin when the company sign-in doesn't answer. For everything else people use their company
            account: give roles to those.
          </p>
        )}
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
            ID to log in with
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
        {!company && (
          <section aria-labelledby="add-r">
            <h3 id="add-r">What they look after</h3>
            {(admin ? lines.slice(0, 1) : lines).map((line, i) => (
              <div className="ppl-line" key={i}>
                <select
                  className="ppl-what"
                  aria-label={i ? `Project ${i + 1}` : "Project"}
                  value={admin ? "" : line.project_id}
                  disabled={admin}
                  onChange={(e) => change(i, { project_id: e.target.value })}
                >
                  <option value="">{admin ? "All projects" : "Choose a project"}</option>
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
                  value={admin ? ADMIN : line.role}
                  onChange={(e) => {
                    setEverything(e.target.value === ADMIN);
                    change(i, { role: e.target.value === ADMIN ? "" : (e.target.value as RoleLine["role"]) });
                  }}
                >
                  <RoleOptions ask />
                  {i === 0 && <option value={ADMIN}>LUMINA Admin</option>}
                </select>
              </div>
            ))}
            {!admin && lines.length < projects.length && lines.every((l) => l.project_id && l.role) && (
              <button type="button" className="lk" onClick={() => setLines([...lines, NEW_LINE])}>
                One more project
              </button>
            )}
            <p className="muted ppl-sub">
              A Graph Manager looks after the project's code graph. A Project Admin does that too, and changes the
              project's skills and instructions. A LUMINA Admin does everything, in all projects.
            </p>
          </section>
        )}
        <p className="muted ppl-sub">You don't make a password: the person chooses it.</p>

        {error && <div className="error">{error}</div>}
        <div className="dlg-actions">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="btn pri" disabled={busy || !name.trim() || !loginId || !complete}>
            Add and get the link
          </button>
        </div>
      </form>
    </Dialog>
  );
}
