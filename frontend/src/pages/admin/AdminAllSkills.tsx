import { useLocation, useNavigate, useParams } from "react-router-dom";
import { AllSkills } from "../../components/skills/AllSkills";
import { SkillCheck } from "../../components/skills/SkillCheck";
import { SkillCost } from "../../components/skills/SkillCost";
import { Tabs } from "../../components/Tabs";
import { useAdminHome } from "./AdminLayout";

const HERE = "/admin/all-skills";

const HEAD = (
  <div>
    <h1>All skills</h1>
    <p>Each skill belongs to one project. Only investigations of that project use it.</p>
  </div>
);
const TABS = (
  <Tabs
    label="Parts of All skills"
    tabs={[
      { to: HERE, name: "Skills" },
      { to: `${HERE}/cost`, name: "Models and cost" },
    ]}
  />
);

/** /admin/all-skills/cost: what building skills costs. */
export function AdminSkillCost() {
  return (
    <>
      <div className="adm-head">{HEAD}</div>
      {TABS}
      <SkillCost />
    </>
  );
}

/** /admin/all-skills: the skills of every project, and /admin/all-skills/:key/:name: one of them. */
export function AdminAllSkills() {
  const { key, name } = useParams();
  const { state } = useLocation();
  const navigate = useNavigate();
  const { reload } = useAdminHome();
  if (key && name)
    return (
      <SkillCheck
        key={`${key}/${name}`}
        projectKey={key}
        name={name}
        back={HERE}
        onDecided={(said) => {
          reload(); // the number in the menu
          navigate(HERE, { state: { said } });
        }}
      />
    );
  return (
    <AllSkills
      said={(state as { said?: string } | null)?.said}
      checkPath={(s) => `${HERE}/${s.project_key}/${s.name}`}
      setupPath={(k) => `/admin/projects/${k}/skills`}
      head={HEAD}
      tabs={TABS}
    />
  );
}
