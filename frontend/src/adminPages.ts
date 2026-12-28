// The menu of LUMINA Admin, and what its search box finds (F-42). A new page or setting belongs in
// both: with the words that someone would type who doesn't know what it's called here.

import type { AdminNeed, AdminProjectUse } from "./api";

export interface AdminPage {
  to: string;
  name: string;
  /** What "Needs you" has for this page is counted in the menu. */
  needs?: string[];
}

export const MENU: { head?: string; pages: AdminPage[] }[] = [
  {
    pages: [
      { to: "/admin", name: "Home" },
      { to: "/admin/projects", name: "Projects" },
      { to: "/admin/all-skills", name: "All skills", needs: ["skill_waiting"] },
      { to: "/admin/feedback", name: "Root cause feedback" },
    ],
  },
  {
    head: "For all projects",
    pages: [
      { to: "/admin/skills", name: "Skills and instructions" },
      { to: "/admin/scripts", name: "Python scripts", needs: ["scripts"] },
      { to: "/admin/report-template", name: "Report template" },
    ],
  },
  {
    head: "Connections",
    pages: [
      { to: "/admin/trackers", name: "Jira and RTC", needs: ["tracker"] },
      {
        to: "/admin/graph-updates",
        name: "New code graphs",
        needs: ["graph_waiting", "graph_stopped", "graph_problem", "graph_quiet"],
      },
      { to: "/admin/models", name: "Models", needs: ["no_model", "no_proxy", "no_proxy_key"] },
    ],
  },
  {
    head: "Access",
    pages: [
      { to: "/admin/people", name: "People" },
      { to: "/admin/mcp-keys", name: "MCP keys" },
      { to: "/admin/sign-in", name: "Company sign-in" },
    ],
  },
  {
    head: "Server",
    pages: [
      { to: "/admin/storage", name: "Storage", needs: ["disk"] },
      { to: "/admin/audit", name: "Audit log" },
    ],
  },
];

/** How much on a page needs someone now. Of scripts, each one counts. */
export function badge(page: AdminPage, needs: AdminNeed[]): number {
  return needs
    .filter((n) => page.needs?.includes(n.kind))
    .reduce((sum, n) => sum + (n.kind === "scripts" ? n.count : 1), 0);
}

export interface Findable {
  name: string;
  where: string;
  to: string;
  /** Other words for it, also the names that pages had before release 0.26. */
  words: string;
}

const PAGES: Findable[] = [
  { name: "Home", where: "What needs you, and the numbers", to: "/admin", words: "start dashboard analytics" },
  { name: "Projects", where: "All projects", to: "/admin/projects", words: "project list key" },
  { name: "Add a project", where: "Projects", to: "/admin/projects/new", words: "new create project" },
  { name: "All skills", where: "What each project has, turned on or off", to: "/admin/all-skills", words: "skill approve reject approval turn off on switch disable project" },
  { name: "Skill builder", where: "All skills", to: "/admin/all-skills", words: "chat build skills swad components turn off on" },
  { name: "Root cause feedback", where: "How often the root cause was right", to: "/admin/feedback", words: "answers wrong quality statistics numbers results" },
  { name: "Skills", where: "Skills and instructions, for all projects", to: "/admin/skills", words: "skill upload agent setup know-how SKILL.md" },
  { name: "Instructions (AGENTS.md)", where: "Skills and instructions, for all projects", to: "/admin/skills?show=instructions", words: "agents.md prompt agent setup rules" },
  { name: "Documents", where: "Skills and instructions, for all projects", to: "/admin/skills?show=doc", words: "reference docs spec agent setup" },
  { name: "Sub-agents", where: "Skills and instructions, for all projects", to: "/admin/skills?show=subagent", words: "subagent helper agent setup" },
  { name: "Versions of the skills", where: "Skills and instructions, for all projects", to: "/admin/skills?show=versions", words: "roll back publish draft agent setup" },
  { name: "Script approvals", where: "Python scripts", to: "/admin/scripts", words: "approve reject python script" },
  { name: "Python sandbox", where: "Python scripts, Where scripts run", to: "/admin/scripts/sandbox", words: "podman docker container memory python libraries" },
  { name: "Report template", where: "For all projects", to: "/admin/report-template", words: "html layout report look" },
  { name: "Jira and RTC logins", where: "Connections", to: "/admin/trackers", words: "tracker password login connection token server ticket" },
  { name: "Post summaries to tickets", where: "Jira and RTC, Edit", to: "/admin/trackers", words: "post report summary comment write ticket jira rtc" },
  { name: "New code graphs by themselves", where: "Connections", to: "/admin/graph-updates", words: "jenkins graphify folder automatic update" },
  { name: "Models", where: "Connections", to: "/admin/models", words: "llm model context window limits" },
  { name: "LLM proxy and its key", where: "Models", to: "/admin/models/proxy", words: "proxy api key address timeout certificate cost" },
  { name: "Long investigations", where: "Models", to: "/admin/models/limits", words: "limits compaction tokens tool results preview harness" },
  { name: "Decision model", where: "Models", to: "/admin/models/decision", words: "small model filter leave out watch only" },
  { name: "People", where: "Access", to: "/admin/people", words: "person id password role lumina admin project admin graph manager forgot block" },
  { name: "MCP keys", where: "Access", to: "/admin/mcp-keys", words: "claude code assistant key" },
  { name: "Company sign-in (SSO)", where: "Access", to: "/admin/sign-in", words: "sso openid oidc login entra" },
  { name: "My password", where: "At the bottom of the menu", to: "/admin/password", words: "change password own" },
  { name: "Storage", where: "Server", to: "/admin/storage", words: "disk space delete investigations files free" },
  { name: "Audit log", where: "Server", to: "/admin/audit", words: "history who changed log" },
];

function ofProject(p: AdminProjectUse): Findable[] {
  const at = `/admin/projects/${p.key}`;
  const where = `Project ${p.key}`;
  const words = p.key;
  return [
    { name: p.name, where, to: at, words },
    { name: `${p.name}: skills and instructions`, where, to: `${at}/skills`, words: `${words} skill upload agent setup documents scripts` },
    { name: `${p.name}: code graph`, where, to: `${at}/graph`, words: `${words} graphify upload` },
    { name: `${p.name}: tickets, tag and file rules`, where, to: `${at}/tickets`, words: `${words} jira rtc connection prefix files tag label analysed done automatic` },
    { name: `${p.name}: root cause feedback`, where, to: `${at}/feedback`, words: `${words} answers right wrong quality numbers` },
    { name: `${p.name}: people`, where, to: `${at}/people`, words: `${words} project admin graph manager role` },
    { name: `${p.name}: settings`, where, to: `${at}/settings`, words: `${words} lock delete rename default agent model` },
  ];
}

const SHOWN = 8;

/** The pages and settings that have every word of the search. Those with it in the name come first. */
export function find(search: string, projects: AdminProjectUse[]): Findable[] {
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const has = (text: string) => words.every((w) => text.toLowerCase().includes(w));
  const all = [...PAGES, ...projects.flatMap(ofProject)];
  const byName = all.filter((f) => has(f.name));
  const byWords = all.filter((f) => !has(f.name) && has(`${f.name} ${f.where} ${f.words}`));
  return [...byName, ...byWords].slice(0, SHOWN);
}
