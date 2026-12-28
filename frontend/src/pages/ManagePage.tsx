import { Link, Navigate, useLocation, useNavigate, useParams } from "react-router-dom";
import { skillsApi } from "../api";
import { ProjectFrame, ProjectGate } from "../components/ProjectAccess";
import { SetupView } from "../components/setup/SetupView";
import { useSetupPage } from "../components/setup/useSetupPage";
import { AllSkills } from "../components/skills/AllSkills";
import { SkillCheck } from "../components/skills/SkillCheck";
import { useAsync } from "../useAsync";

/** /manage/:key: a project's skills and instructions, for its Project Admins. A LUMINA Admin has the
 * same on the project's page. */
export function ManagePage() {
  const { key = "" } = useParams();
  const { page, setPage, error, load } = useSetupPage(key);

  const { pathname } = useLocation();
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
      {page?.access && <ToApprove key={pathname} projectKey={key} />}
      {page && <SetupView key={key} scope={key} page={page} setPage={setPage} reload={load} />}
    </ProjectFrame>
  );
}

/** What people sent from the skill builder, and the way to the switches. */
function ToApprove({ projectKey }: { projectKey: string }) {
  const { data } = useAsync(() => skillsApi.all(projectKey), [projectKey]);
  const waiting = (data?.skills ?? []).filter((s) => s.status === "waiting" || s.change === "waiting");
  if (!data) return null;
  return (
    <div className={waiting.length ? "kb-toapprove warn" : "kb-toapprove"}>
      <span>
        {waiting.length === 0
          ? "Turn skills on and off, and approve what people build in the skill builder."
          : waiting.length === 1
            ? `The skill ${waiting[0].name}, sent by ${waiting[0].sent_by}, waits for your approval.`
            : `${waiting.length} skills wait for your approval.`}
      </span>
      <Link className="btn" to={`/manage/${projectKey}/all-skills`}>
        {waiting.length ? "Check" : "All skills"}
      </Link>
    </div>
  );
}

/** /manage/:key/all-skills: what a Project Admin approves, rejects and turns off. */
export function ManageSkillsPage() {
  const { key = "", name } = useParams();
  const { page, error } = useSetupPage(key);
  const { state } = useLocation();
  const navigate = useNavigate();
  const here = `/manage/${key}/all-skills`;
  if (page?.access?.role === "lumina_admin")
    return <Navigate to={`/admin/all-skills${name ? `/${key}/${name}` : ""}`} replace />;
  if (page && !page.access) return <Navigate to={`/manage/${key}`} replace />;
  return (
    <ProjectFrame projectKey={key} name={page?.project_name ?? undefined} access={page?.access ?? null} error={error}>
      {page && name && (
        <SkillCheck
          key={name}
          projectKey={key}
          name={name}
          back={here}
          onDecided={(said) => navigate(here, { state: { said } })}
        />
      )}
      {page && !name && (
        <AllSkills
          projectKey={key}
          said={(state as { said?: string } | null)?.said}
          checkPath={(s) => `${here}/${s.name}`}
          setupPath={() => `/manage/${key}`}
          head={
            <div>
              <h2>All skills</h2>
              <p>Only investigations of this project use them.</p>
            </div>
          }
        />
      )}
    </ProjectFrame>
  );
}
