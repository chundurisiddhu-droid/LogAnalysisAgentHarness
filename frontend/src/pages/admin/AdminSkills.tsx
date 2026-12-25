import { adminApi, type SetupPage } from "../../api";
import { SetupView } from "../../components/setup/SetupView";
import { useSetupPage } from "../../components/setup/useSetupPage";
import { useAsync } from "../../useAsync";
import { useAdminHome } from "./AdminLayout";

/** /admin/skills: what the agent knows in every project. */
export function AdminSkills() {
  const { page, setPage, error, load } = useSetupPage("global");
  const projects = useAsync(() => adminApi.projects());
  const { reload } = useAdminHome();
  const changed = (next: SetupPage) => {
    setPage(next);
    reload();
  };
  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Skills and instructions for all projects</h1>
          <p>Every investigation gets these. What only one project needs is on that project's page.</p>
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      {page && <SetupView scope="global" page={page} setPage={changed} reload={load} projects={projects.data ?? []} />}
    </>
  );
}
