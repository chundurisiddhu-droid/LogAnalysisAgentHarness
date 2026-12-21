import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { setupApi, type SetupPage } from "../../api";
import { AgentSetup } from "../../components/AgentSetup";

/** /admin/agent-setup: the global bundle every investigation gets, in every project. */
export function AdminAgentSetup() {
  const [page, setPage] = useState<SetupPage | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    setupApi.page("global").then(
      (p) => {
        setPage(p);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <>
      <div className="adm-head as-page-h">
        <div>
          <h1>Agent setup</h1>
          <p>
            Instructions, skills, sub-agents, Python scripts and reference docs that every
            investigation gets, in every project. A project's Project Admin adds its own on top,
            from <Link to="/admin">Projects</Link>, then the project.
          </p>
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      {page && <AgentSetup scope="global" page={page} setPage={setPage} reload={load} />}
    </>
  );
}
