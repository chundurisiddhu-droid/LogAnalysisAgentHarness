import { Navigate, useParams } from "react-router-dom";
import { useGraphPage } from "../components/CodeGraph";
import { ProjectFrame, ProjectGate } from "../components/ProjectAccess";
import { useSetupPage } from "../components/setup/useSetupPage";
import { GuideFor, ROLE_GUIDES } from "../guides/roles";

/** /graphs/:key/guide: how to look after the code graph, for whoever may open that page. */
export function GraphGuidePage() {
  const { key = "" } = useParams();
  const { page, error } = useGraphPage(key);
  if (page?.access?.role === "lumina_admin") return <Navigate to={ROLE_GUIDES.graph.admin} replace />;
  if (page && !page.access)
    return (
      <ProjectGate
        page={page}
        title="Guide for Graph Managers"
        about={`For the persons who maintain the code graph of ${page.project_name}.`}
        go="Open the guide"
        roles="the project's Graph Managers and Project Admins"
      />
    );
  return (
    <ProjectFrame projectKey={key} name={page?.project_name} access={page?.access ?? null} error={error}>
      {page?.access && (
        <GuideFor which="graph" to={page.access.role === "project_admin" ? (g) => ROLE_GUIDES[g].at(key) : undefined} />
      )}
    </ProjectFrame>
  );
}

/** /manage/:key/guide: how to teach the agent what the team knows, for the Project Admins. */
export function ProjectGuidePage() {
  const { key = "" } = useParams();
  const { page, error } = useSetupPage(key);
  if (page?.access?.role === "lumina_admin") return <Navigate to={ROLE_GUIDES.project.admin} replace />;
  if (page && !page.access)
    return (
      <ProjectGate
        page={page}
        title="Guide for Project Admins"
        about={`For the persons who maintain ${page.project_name} in LUMINA.`}
        go="Open the guide"
        roles="the project's Project Admins"
      />
    );
  return (
    <ProjectFrame projectKey={key} name={page?.project_name ?? undefined} access={page?.access ?? null} error={error}>
      {page?.access && <GuideFor which="project" to={(g) => ROLE_GUIDES[g].at(key)} />}
    </ProjectFrame>
  );
}
