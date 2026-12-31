import { useEffect, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { accessApi, type AccessRequest } from "../../api";
import { DeclineDialog, DoneNote, type Done } from "../../components/ProjectPeople";
import { Tabs } from "../../components/Tabs";
import { fmtWhen, inText } from "../../format";
import { useAsync } from "../../useAsync";
import { useAdminHome } from "./AdminLayout";

const AND = new Intl.ListFormat("en-GB");

/** The two parts of the page People, while project access is on. */
export function PeopleTabs() {
  const { home } = useAdminHome();
  return (
    <Tabs
      label="Parts of People"
      tabs={[
        { to: "/admin/people", name: "Everyone" },
        { to: "/admin/people/requests", name: "Access requests", count: home?.asking },
      ]}
    />
  );
}

/** /admin/people/requests: who asks for which project, in all projects, and the last answers (F-56). */
export function AdminAccessRequests() {
  const { data, error, reload } = useAsync(accessApi.admin);
  const { reload: reloadHome } = useAdminHome();
  const [done, setDone] = useState<Done | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [declining, setDeclining] = useState<AccessRequest | null>(null);

  // People ask while the page is open.
  useEffect(() => {
    const timer = window.setInterval(reload, 15_000);
    return () => window.clearInterval(timer);
  }, [reload]);

  if (data && !(data.on && data.sign_in_on)) return <Navigate to="/admin/people" replace />;

  const changed = () => {
    reload();
    reloadHome();
  };
  const undo = (r: AccessRequest) => async () => {
    await accessApi.undo(r.project_key, r.id).then(
      () => setProblem(null),
      (e: Error) => setProblem(e.message),
    );
    changed();
  };
  async function give(r: AccessRequest) {
    setBusy(true);
    setDone(null);
    setProblem(null);
    try {
      await accessApi.give(r.project_key, [r.id]);
      setDone({ text: `${r.person.name} can open ${r.project_name} now.`, undo: undo(r) });
    } catch (e) {
      setProblem((e as Error).message);
    } finally {
      setBusy(false);
      changed();
    }
  }
  async function decline(r: AccessRequest, reason: string) {
    try {
      await accessApi.decline(r.project_key, r.id, reason);
      setDone({ text: `You declined the request of ${r.person.name} for ${r.project_name}.`, undo: undo(r) });
      setProblem(null);
    } finally {
      changed();
    }
  }

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>People</h1>
          <p>Who may open which project, and who looks after them.</p>
        </div>
      </div>
      <PeopleTabs />
      <DoneNote done={done} onUndo={() => setDone(null)} />
      {(problem || error) && (
        <div className="error" role="alert">
          {problem ?? error}
        </div>
      )}
      {data && (
        <div className="adm-scroll">
          <section className="card scroll" aria-labelledby="aa-w">
            <div className="pa-ch pa-pad">
              <div>
                <h2 id="aa-w">Waiting</h2>
                <p>Project Admins decide for their own project. You can decide for every project.</p>
              </div>
            </div>
            {data.waiting.length ? (
              <table className="t pa-t pa-t-w">
                <thead>
                  <tr>
                    <th scope="col">Person</th>
                    <th scope="col">Project</th>
                    <th scope="col">What for</th>
                    <th scope="col">Who decides</th>
                    <th scope="col">
                      <span className="sr">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.waiting.map((r) => (
                    <tr key={r.id}>
                      <th scope="row">
                        <b>{r.person.name}</b>
                        <small>{r.person.email}</small>
                      </th>
                      <td>
                        {r.project_name}
                        <small>Asked {inText(r.asked_at)}</small>
                      </td>
                      <td>{r.text || <span className="muted">Nothing written</span>}</td>
                      <td>
                        {r.admins.length ? (
                          <>
                            {AND.format(r.admins)}
                            {r.late && <small className="pa-late">No answer for more than 3 days</small>}
                          </>
                        ) : (
                          <>
                            <span className="tag warn">Only you</span>
                            <small>
                              No Project Admin yet. <Link to={`/admin/projects/${r.project_key}/people`}>Choose one</Link>
                            </small>
                          </>
                        )}
                      </td>
                      <td>
                        <span className="pa-btns">
                          <button
                            className="btn pri"
                            disabled={busy}
                            aria-label={`Give ${r.person.name} access to ${r.project_name}`}
                            onClick={() => void give(r)}
                          >
                            Give access
                          </button>
                          <button
                            className="btn"
                            disabled={busy}
                            aria-label={`Decline the request of ${r.person.name} for ${r.project_name}`}
                            onClick={() => setDeclining(r)}
                          >
                            Decline…
                          </button>
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="none">Nobody is waiting.</p>
            )}
          </section>
          {data.decided.length > 0 && (
            <section className="card scroll" aria-labelledby="aa-d">
              <div className="pa-ch pa-pad">
                <h2 id="aa-d">Decided</h2>
              </div>
              <table className="t pa-t pa-t-d">
                <thead>
                  <tr>
                    <th scope="col">Person</th>
                    <th scope="col">Project</th>
                    <th scope="col">Answer</th>
                    <th scope="col">By</th>
                  </tr>
                </thead>
                <tbody>
                  {data.decided.map((r) => (
                    <tr key={r.id}>
                      <th scope="row">
                        <b>{r.person.name}</b>
                        <small>{r.person.email}</small>
                      </th>
                      <td>{r.project_name}</td>
                      <td>
                        {r.status === "given" ? (
                          <span className="tag ok">Access given</span>
                        ) : (
                          <span className="tag old">Declined</span>
                        )}{" "}
                        {r.reason}
                      </td>
                      <td>
                        {r.decided_by}
                        <small>{fmtWhen(r.decided_at)}</small>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
        </div>
      )}
      {declining && (
        <DeclineDialog
          request={declining}
          onClose={() => setDeclining(null)}
          onDecline={(reason) => decline(declining, reason)}
        />
      )}
    </>
  );
}
