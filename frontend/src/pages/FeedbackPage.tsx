// What people said about the root causes in one project, for its Project Admins and LUMINA Admins.

import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { feedbackApi, type FeedbackPage as Page } from "../api";
import { FeedbackResults } from "../components/FeedbackResults";
import { ProjectFrame, ProjectGate } from "../components/ProjectAccess";
import { setLogin, useLogin } from "../identity";

/** /feedback/:key */
export function FeedbackPage() {
  const { key = "" } = useParams();
  const login = useLogin();
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    feedbackApi.results(key, null).then(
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
        title={`Root cause feedback for ${page.project_name}`}
        about="How often the agent's root cause was right, and what it really was."
        go="Open the feedback"
        roles="the project's Project Admins"
      />
    );
  }
  return (
    <ProjectFrame what="Root cause feedback" projectKey={key} access={page?.access ?? null}>
      <main className="ms-main">
        {page ? (
          <FeedbackResults
            project={key}
            title={`Root cause feedback for ${page.project_name}`}
            about={`What people say once they know the real cause. Only the Project Admins of ${page.project_name} and LUMINA Admins see this page.`}
          />
        ) : error ? (
          <p className="error">{error}</p>
        ) : (
          <p className="muted">Loading…</p>
        )}
      </main>
    </ProjectFrame>
  );
}
