import { Navigate, useParams } from "react-router-dom";
import { ProjectFrame, ProjectGate } from "../components/ProjectAccess";
import { SetupView } from "../components/setup/SetupView";
import { useSetupPage } from "../components/setup/useSetupPage";

/** /manage/:key: a project's skills and instructions, for its Project Admins. A LUMINA Admin has the
 * same on the project's page. */
export function ManagePage() {
  const { key = "" } = useParams();
  const { page, setPage, error, load } = useSetupPage(key);

  if (page?.access?.role === "lumina_admin") return <Navigate to={`/admin/projects/${key}/skills`} replace />;
  if (page && !page.access) {
    return (
      <ProjectGate
        page={page}
        title={`Skills and instructions of ${page.project_name}`}
        about="What the agent knows about this project: skills, instructions, documents, sub-agents and scripts."
        go="Open the skills and instructions"
        roles="the project's Project Admins"
      />
    );
  }
  return (
    <ProjectFrame projectKey={key} name={page?.project_name ?? undefined} access={page?.access ?? null} error={error}>
      {page && <SetupView key={key} scope={key} page={page} setPage={setPage} reload={load} />}
    </ProjectFrame>
  );
}
