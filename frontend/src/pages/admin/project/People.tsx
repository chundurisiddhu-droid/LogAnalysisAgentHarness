import { useState } from "react";
import { Link } from "react-router-dom";
import { ROLE_LABELS, peopleApi, type AdminProject, type ProjectRoleName } from "../../../api";
import { ProjectPeople, useProjectPeople } from "../../../components/ProjectPeople";
import { RoleOptions } from "../../../components/AddPerson";
import { PersonSelect } from "../../../components/PersonSelect";
import { useAsync } from "../../../useAsync";
import { useAdminHome } from "../AdminLayout";

/** The people of a project. While project access is on, everyone who may open it and who asks to
 * (F-56), else only who looks after it. */
export function People({ project }: { project: AdminProject }) {
  const { page, setPage, error, load } = useProjectPeople(project.key);
  const { reload } = useAdminHome();
  if (!page) return error ? <div className="error">{error}</div> : null;
  if (!page.on) return <LooksAfter project={project} />;
  return <ProjectPeople page={page} setPage={setPage} load={load} onChanged={reload} projectId={project.id} />;
}

/** Who looks after a project: several people can have the same role (F-40). */
function LooksAfter({ project }: { project: AdminProject }) {
  const people = useAsync(() => peopleApi.list({ limit: 1000 }));
  const [personId, setPersonId] = useState("");
  const [role, setRole] = useState<ProjectRoleName | "">("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // While company sign-in is on, roles count for company accounts, else for IDs with a password.
  const on = people.data?.sign_in_on ?? false;
  const all = (people.data?.people ?? []).filter((p) => (on ? p.company : p.login));
  const here = all.flatMap((p) => p.roles.filter((r) => r.project_id === project.id && r.role !== "user").map((r) => ({ p, r })));

  async function set(id: string, to: ProjectRoleName | null) {
    setBusy(true);
    setError(null);
    try {
      await peopleApi.setRole(id, project.id, to);
      setPersonId("");
      setRole("");
      people.reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card roles" aria-labelledby="roles-h">
      <div>
        <h2 id="roles-h">Who looks after it</h2>
        <p className="muted">
          A Graph Manager looks after the code graph. A Project Admin does that too, and changes the skills and
          instructions. A LUMINA Admin can do both in every project.
        </p>
        {people.data && here.length === 0 && <p>Nobody has a role in this project yet.</p>}
        <div className="roles-list">
          {here.map(({ p, r }) => (
            <div className="ppl-line" key={p.id}>
              <span className="ppl-what">
                {p.name}
                <span className="muted">, {ROLE_LABELS[r.role]}</span>{" "}
                {p.blocked_at && <span className="tag fail">Blocked</span>}
                {p.login?.shared && <span className="tag warn">Shared</span>}
              </span>
              <button
                className="lk"
                disabled={busy}
                aria-label={`Take the role of ${p.name} away`}
                onClick={() => void set(p.id, null)}
              >
                Take away
              </button>
            </div>
          ))}
        </div>
      </div>
      <form
        className="roles-add"
        onSubmit={(e) => {
          e.preventDefault();
          if (role) void set(personId, role);
        }}
      >
        <label className="field">
          Person
          <PersonSelect
            people={all.filter((p) => !here.some((h) => h.p.id === p.id))}
            value={personId}
            onChange={setPersonId}
          />
        </label>
        <label className="field">
          Role
          <select value={role} onChange={(e) => setRole(e.target.value as ProjectRoleName | "")}>
            <RoleOptions ask />
          </select>
        </label>
        <button type="submit" className="btn pri" disabled={busy || !personId || !role}>
          Give the role
        </button>
        <p className="muted">
          {on ? (
            <>
              People are listed after they signed in once. More on the page <Link to="/admin/people">People</Link>.
            </>
          ) : (
            <>
              Not in the list? <Link to={`/admin/people?add=1&project=${project.id}`}>Add a person</Link>. They get
              an ID.
            </>
          )}
        </p>
      </form>
      {(error || people.error) && <div className="error">{error || people.error}</div>}
    </section>
  );
}
