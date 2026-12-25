// A project's agent setup page (phase 6): its Project Admin, or a LUMINA Admin, edits the
// project's instructions, skills, sub-agents, scripts and reference docs, publishes a
// version, rolls back, and tries a version on a past investigation.

import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { setupApi, type SetupPage } from "../api";
import { AgentSetup } from "../components/AgentSetup";
import { ProjectFrame, ProjectGate } from "../components/ProjectAccess";
import { setLogin, useLogin } from "../identity";

/** /manage/:key */
export function ManagePage() {
  const { key = "" } = useParams();
  const login = useLogin();
  const [page, setPage] = useState<SetupPage | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    setupApi.page(key).then(
      (p) => {
        // A sign-in the server no longer knows (it ended, or the password changed): forget it.
        if (!p.access && !p.signed_in_as) setLogin(null);
        setPage(p);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, [key]);

  useEffect(() => {
    load();
  }, [load, login]);

  if (page && !page.access) {
    return (
      <ProjectGate
        page={page}
        title={`Agent setup of ${page.project_name}`}
        about="What the agent knows about this project: instructions, skills, sub-agents, scripts and docs."
        go="Open the agent setup"
        roles="the project's Project Admins"
      />
    );
  }
  return (
    <ProjectFrame what="Agent setup" projectKey={key} access={page?.access ?? null}>
      <main className="ms-main">
        {page ? (
          <>
            <div className="as-page-h">
              <h1>Agent setup of {page.project_name}</h1>
              <p>
                Every investigation in {page.project_name} gets this on top of the global setup.
                {page.access?.role === "project_admin" &&
                  " Python scripts wait for a LUMINA Admin's approval before they run."}
              </p>
            </div>
            <AgentSetup scope={key} page={page} setPage={setPage} reload={load} />
          </>
        ) : error ? (
          <p className="error">{error}</p>
        ) : (
          <p className="muted">Loading…</p>
        )}
      </main>
    </ProjectFrame>
  );
}
