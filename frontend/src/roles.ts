// Where someone's role leads, and how the pages in between speak of it.

import { ROLE_LABELS } from "./api";
import type { Role } from "./identity";

export const LOGIN_PAGE = "/login";
export const START_PAGE = "/start";

/** The page of a project for whoever looks after it. */
export const pageOf = (key: string, role: Role["role"] | "lumina_admin") =>
  role === "lumina_admin" ? `/admin/projects/${key}` : `/${role === "graph_manager" ? "graphs" : "manage"}/${key}`;

/** Where someone goes after logging in: LUMINA Admin, or the first of their projects. */
export function firstPage({ admin, roles }: { admin: boolean; roles: Pick<Role, "project_key" | "role">[] }): string {
  if (admin) return "/admin";
  return roles[0] ? pageOf(roles[0].project_key, roles[0].role) : "/";
}

/** A page of LUMINA to go back to, or null: never another site, and never a page that only lets people in. */
export function ownPage(to: string | null): string | null {
  if (!to || !/^\/(?![/\\])\S*$/.test(to) || /^\/(login|start|signed-in|signed-out)([/?#]|$)/.test(to)) return null;
  return to;
}

/** The page Admin login. ``to`` is where to go afterwards; without it, the role decides. */
export const loginUrl = (to?: string) => (to && to !== "/" ? `${LOGIN_PAGE}?to=${encodeURIComponent(to)}` : LOGIN_PAGE);

const AND = new Intl.ListFormat("en-GB", { type: "conjunction" });
const OR = new Intl.ListFormat("en-GB", { type: "disjunction" });

/** "Suzuka, Cluster and 4 more" */
export function some(names: string[], most = 3): string {
  const shown = names.length > most ? [...names.slice(0, most - 1), `${names.length - most + 1} more`] : names;
  return AND.format(shown);
}

/** Whom to ask: "Kim Tanaka or Ravi Nair". Without names, "a LUMINA Admin". */
export const whomToAsk = (admins: string[]) =>
  admins.length ? OR.format(admins.length > 4 ? [...admins.slice(0, 3), "another LUMINA Admin"] : admins) : "a LUMINA Admin";

/** "you are Project Admin of Suzuka" */
export function whatTheyAre({ admin, roles }: { admin: boolean; roles: Pick<Role, "project_name" | "role">[] }): string {
  if (admin) return "LUMINA Admin";
  const by = (role: Role["role"]) => roles.filter((r) => r.role === role).map((r) => r.project_name);
  return AND.format(
    (["project_admin", "graph_manager"] as const)
      .filter((role) => by(role).length)
      .map((role) => `${ROLE_LABELS[role]} of ${some(by(role))}`),
  );
}
