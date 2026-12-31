import { useEffect } from "react";
import { Navigate, useParams } from "react-router-dom";
import { GuideFor, ROLE_GUIDES } from "../../guides/roles";

/** /admin/guides: what Graph Managers and Project Admins read about their work, also for LUMINA Admins,
 * who can do all of it. */
export function AdminGuides() {
  const { which } = useParams();
  useEffect(() => {
    if (!window.location.hash) document.querySelector(".adm-main")?.scrollTo?.(0, 0);
  }, [which]);
  const guide = (["project", "graph"] as const).find((g) => ROLE_GUIDES[g].admin.endsWith(`/${which}`));
  if (!guide) return <Navigate to={ROLE_GUIDES.project.admin} replace />;
  return <GuideFor which={guide} to={(g) => ROLE_GUIDES[g].admin} />;
}
