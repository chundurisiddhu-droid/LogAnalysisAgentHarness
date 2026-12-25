import { Navigate, useParams } from "react-router-dom";
import { CodeGraph, useGraphPage } from "../components/CodeGraph";
import { ProjectFrame, ProjectGate } from "../components/ProjectAccess";

/** /graphs/:key: the code graph of a project, for its Graph Managers and Project Admins. A LUMINA
 * Admin has the same on the project's page. */
export function GraphPage() {
  const { key = "" } = useParams();
  const { page, error, load } = useGraphPage(key);

  if (page?.access?.role === "lumina_admin") return <Navigate to={`/admin/projects/${key}/graph`} replace />;
  if (page && !page.access) {
    return (
      <ProjectGate
        page={page}
        title={`Code graph of ${page.project_name}`}
        about="Upload this project's Graphify graph, check it and make it live."
        go="Open the code graph"
        roles="the project's Graph Managers and Project Admins"
      />
    );
  }
  return (
    <ProjectFrame projectKey={key} name={page?.project_name} access={page?.access ?? null} error={error}>
      {page && <CodeGraph page={page} reload={load} />}
    </ProjectFrame>
  );
}
