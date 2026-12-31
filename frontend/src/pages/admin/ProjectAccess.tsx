import { useState } from "react";
import { Link } from "react-router-dom";
import { accessApi, type AccessAdminPage } from "../../api";
import { Dialog } from "../../components/Dialog";
import { count } from "../../format";
import { useAsync } from "../../useAsync";
import { useAdminHome } from "./AdminLayout";

const AND = new Intl.ListFormat("en-GB");

/** On the page Company sign-in, its second switch (F-56): whether people open every project, or only
 * those they were given access to. It counts only while company sign-in is on. ``signInOn``: asked
 * again when that changes. */
export function ProjectAccess({ signInOn }: { signInOn: boolean }) {
  const loaded = useAsync(accessApi.admin, [signInOn]);
  const { reload: reloadHome } = useAdminHome();
  const [asking, setAsking] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const page = loaded.data;
  if (!page) return loaded.error ? <div className="error">{loaded.error}</div> : null;

  async function set(on: boolean) {
    setBusy(true);
    setError(null);
    try {
      await accessApi.switch(on);
      setAsking(null);
      loaded.reload();
      reloadHome();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const first = !page.sign_in_on;
  const choice = (on: boolean, name: string, text: string) => (
    <label className={page.on === on ? "choice on" : "choice"}>
      <input
        type="radio"
        name="project-access"
        checked={page.on === on}
        disabled={busy || (on && !page.on && first)}
        // While company sign-in is off nobody notices, so nothing is asked.
        onChange={() => (first ? void set(on) : setAsking(on))}
      />
      <span>
        <strong>{name}</strong>
        <small>{text}</small>
        {on && first && (
          <small className="csi-todo">
            {page.on ? "It counts again once company sign-in is on." : "First: switch company sign-in on."}
          </small>
        )}
      </span>
    </label>
  );

  return (
    <>
      <section className="card" aria-labelledby="pa-s">
        <div>
          <h2 id="pa-s" className="pa-h">
            Project access
          </h2>
          <p className="muted csi-p">
            A switch of its own: you can turn it on days after company sign-in, when the Project Admins are ready.
          </p>
        </div>
        <div className="csi-pos pa-sw" role="radiogroup" aria-labelledby="pa-s">
          {choice(false, "Off", "Everyone who signs in can open every project.")}
          {choice(
            true,
            "On",
            "People open only the projects they were given access to. They ask for a project, and its Project Admins decide.",
          )}
        </div>
        {error && asking === null && <div className="error">{error}</div>}
      </section>
      {/* Roles are for people who signed in once, so before that the list has nobody. */}
      {page.sign_in_on && <Deciders page={page} />}
      {asking !== null && (
        <Dialog title={asking ? "Switch project access on?" : "Switch project access off?"} onClose={() => setAsking(null)}>
          {asking ? <Before page={page} /> : (
            <p className="csi-p">
              Everyone who signs in can open every project again. Who has access to what, and the requests, stay for
              the day you switch it on again.
            </p>
          )}
          {error && <div className="error">{error}</div>}
          <div className="dlg-actions">
            <button className="btn" onClick={() => setAsking(null)}>
              Cancel
            </button>
            <button className="btn pri" disabled={busy} onClick={() => void set(asking)}>
              {asking ? "Switch on" : "Switch off"}
            </button>
          </div>
        </Dialog>
      )}
    </>
  );
}

/** What happens on the day it is switched on. */
function Before({ page }: { page: AccessAdminPage }) {
  const alone = page.projects.filter((p) => !p.admins.length);
  return (
    <ul className="pa-ul">
      <li>People open only the projects where they have a role. LUMINA Admins still open every project.</li>
      <li>
        {page.without
          ? `${count(page.without, "person who signed in has", "people who signed in have")} no project yet. From their next click on they see a page where they ask for one.`
          : "Everyone who signed in has a project already."}
      </li>
      {alone.length > 0 && (
        <li>
          {alone.length > 3 ? `${count(alone.length, "project")} have` : `${AND.format(alone.map((p) => p.name))} ${alone.length === 1 ? "has" : "have"}`}{" "}
          no Project Admin. You answer the requests for {alone.length === 1 ? "it" : "them"}.
        </li>
      )}
      <li>Running investigations go on. MCP keys open what their person can open.</li>
      <li>
        MCP keys that belong to a typed name stop, until you say on the page{" "}
        <Link to="/admin/people">People</Link> whose name it is.
      </li>
    </ul>
  );
}

function Deciders({ page }: { page: AccessAdminPage }) {
  if (!page.projects.length) return null;
  return (
    <section className="card scroll" aria-labelledby="pa-d">
      <div className="pa-ch pa-pad">
        <div>
          <h2 id="pa-d">Who lets people in</h2>
          <p>
            {page.on && page.sign_in_on
              ? "People ask for a project, and these decide."
              : "With project access on, people ask for a project, and these decide. Check the list before you switch it on."}
          </p>
        </div>
      </div>
      <table className="t pa-t pa-t-l">
        <thead>
          <tr>
            <th scope="col">Project</th>
            <th scope="col">Who decides</th>
            <th scope="col">
              <span className="sr">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {page.projects.map((p) => (
            <tr key={p.key}>
              <th scope="row">
                <b>{p.name}</b>
                <small className="mono">{p.key}</small>
              </th>
              <td>
                {p.admins.length ? (
                  AND.format(p.admins)
                ) : (
                  <>
                    <span className="tag warn">Only LUMINA Admins</span>
                    <small>This project has no Project Admin with a company account.</small>
                  </>
                )}
              </td>
              <td>
                <Link className="lk" to={`/admin/projects/${p.key}/people`}>
                  {p.admins.length ? "Change" : "Choose a Project Admin"}
                  <span className="sr"> of {p.name}</span>
                </Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
