import { useCallback, useEffect, useState } from "react";
import { Navigate, useParams } from "react-router-dom";
import { feedbackApi, type FeedbackPage as Page } from "../api";
import { FeedbackResults } from "../components/FeedbackResults";
import { ProjectFrame, ProjectGate } from "../components/ProjectAccess";
import { setLogin, useLogin } from "../identity";

/** /feedback/:key: what people said about the root causes in one project, for its Project Admins. A
 * LUMINA Admin has the same on the project's page. */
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

  if (page?.access?.role === "lumina_admin") return <Navigate to={`/admin/projects/${key}/feedback`} replace />;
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
    <ProjectFrame projectKey={key} name={page?.project_name ?? undefined} access={page?.access ?? null} error={error}>
      {page && <FeedbackResults key={key} project={key} />}
    </ProjectFrame>
  );
}
