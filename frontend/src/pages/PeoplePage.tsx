import { Navigate, useParams } from "react-router-dom";
import { useAccess } from "../access";
import { ProjectFrame, ProjectGate } from "../components/ProjectAccess";
import { ProjectPeople, useProjectPeople } from "../components/ProjectPeople";
import { useLogin } from "../identity";

/** /people/:key: who may open a project, and who asks to, for its Project Admins (F-56). A LUMINA
 * Admin has the same on the project's page. */
export function PeoplePage() {
  const { key = "" } = useParams();
  return <OfProject key={key} projectKey={key} />;
}

function OfProject({ projectKey }: { projectKey: string }) {
  const { page, setPage, error, refused, load } = useProjectPeople(projectKey);
  const { state, reload } = useAccess();
  const login = useLogin();
  if (refused) {
    const name = state?.projects.find((p) => p.key === projectKey)?.name ?? null;
    return <ProjectGate page={{ project_key: projectKey, project_name: name, signed_in_as: login?.name ?? null }} />;
  }
  if (page?.access.role === "lumina_admin") return <Navigate to={`/admin/projects/${projectKey}/people`} replace />;
  return (
    <ProjectFrame projectKey={projectKey} name={page?.project_name} access={page?.access ?? null} error={error} people>
      {page?.on && <ProjectPeople page={page} setPage={setPage} load={load} onChanged={() => void reload()} />}
      {page && !page.on && (
        <p className="none">Project access is off: everyone can open every project, and nobody has to ask.</p>
      )}
    </ProjectFrame>
  );
}
