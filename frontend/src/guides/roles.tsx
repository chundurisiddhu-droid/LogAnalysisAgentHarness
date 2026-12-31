// The guides of the people who look after a project, and where each of them is.

import { NavLink } from "react-router-dom";
import { Guide } from "./Guide";
import graphText from "./graph-managers.md?raw";
import projectText from "./project-admins.md?raw";
import { readGuide, type GuideText } from "./read";

export type RoleGuide = "project" | "graph";

export const ROLE_GUIDES: Record<RoleGuide, { name: string; guide: GuideText; at: (key: string) => string; admin: string }> = {
  project: {
    name: "For Project Admins",
    guide: readGuide(projectText),
    at: (key) => `/manage/${key}/guide`,
    admin: "/admin/guides/project-admins",
  },
  graph: {
    name: "For Graph Managers",
    guide: readGuide(graphText),
    at: (key) => `/graphs/${key}/guide`,
    admin: "/admin/guides/graph-managers",
  },
};

/** One of the two guides. ``to``: for whoever may read both, where each of them is. */
export function GuideFor({ which, to }: { which: RoleGuide; to?: (guide: RoleGuide) => string }) {
  return (
    <Guide
      key={which}
      guide={ROLE_GUIDES[which].guide}
      before={
        to && (
          <nav className="gd-which" aria-label="Guides">
            {(["project", "graph"] as const).map((g) => (
              <NavLink key={g} to={to(g)}>
                {ROLE_GUIDES[g].name}
              </NavLink>
            ))}
          </nav>
        )
      }
    />
  );
}
