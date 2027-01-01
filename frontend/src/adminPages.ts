// The menu of LUMINA Admin, and what its search box finds (F-42). A new page or setting belongs in
// both: with the words that someone would type who doesn't know what it's called here.

import type { AdminHome, AdminProjectUse } from "./api";

export interface AdminPage {
  to: string;
  name: string;
  /** What "Needs you" has for this page is counted in the menu. Of "health", each part counts, and of
   * "asking" each request for access, also those that a Project Admin can answer. */
  needs?: string[];
}

export const MENU: { head?: string; pages: AdminPage[] }[] = [
  {
    pages: [
      { to: "/admin", name: "Home" },
      { to: "/admin/health", name: "Health", needs: ["health"] },
      { to: "/admin/projects", name: "Projects" },
      { to: "/admin/all-skills", name: "All skills", needs: ["skill_waiting"] },
      { to: "/admin/feedback", name: "Root cause feedback" },
      { to: "/admin/guides", name: "Guides" },
      { to: "/admin/contact", name: "Contact" },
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
      { to: "/admin/trackers", name: "Jira and RTC" },
      {
        to: "/admin/graph-updates",
        name: "New code graphs",
        needs: ["graph_waiting", "graph_stopped", "graph_problem", "graph_quiet"],
      },
      { to: "/admin/models", name: "Models", needs: ["no_model", "no_endpoint", "no_endpoint_address", "no_endpoint_key"] },
    ],
  },
  {
    head: "Access",
    pages: [
      { to: "/admin/people", name: "People", needs: ["asking"] },
      { to: "/admin/mcp-keys", name: "MCP keys" },
      { to: "/admin/sign-in", name: "Company sign-in" },
    ],
  },
  {
    head: "Server",
    pages: [
      { to: "/admin/storage", name: "Storage" },
      { to: "/admin/audit", name: "Audit log" },
    ],
  },
];

/** How much on a page needs someone now. Of scripts, each one counts. */
export function badge(page: AdminPage, home: Pick<AdminHome, "health" | "needs" | "asking">): number {
  if (page.needs?.includes("health")) return home.health.length;
  if (page.needs?.includes("asking")) return home.asking ?? 0;
  return home.needs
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
  { name: "Health", where: "What works and what doesn't", to: "/admin/health", words: "status monitoring down broken slow check opentelemetry cpu memory" },
  { name: "What failed", where: "Health", to: "/admin/health/failed", words: "errors failures reasons try again investigations" },
  { name: "How long it takes", where: "Health", to: "/admin/health/times", words: "slow speed time duration p50 p95 p99 performance" },
  { name: "All numbers", where: "Health", to: "/admin/health/numbers", words: "p50 p95 p99 percentile latency metrics tokens cpu memory database api 429" },
  { name: "Projects", where: "All projects", to: "/admin/projects", words: "project list key" },
  { name: "Source code for the agent", where: "Projects, a project, Source code", to: "/admin/projects", words: "codebase repository git folder reads code turn on off" },
  { name: "Add a project", where: "Projects", to: "/admin/projects/new", words: "new create project" },
  { name: "All skills", where: "What each project has, turned on or off", to: "/admin/all-skills", words: "skill approve reject approval turn off on switch disable project" },
  { name: "Skill builder", where: "All skills", to: "/admin/all-skills", words: "chat build skills swad components turn off on" },
  { name: "Skill builder: models and cost", where: "All skills", to: "/admin/all-skills/cost", words: "calls tokens cost money price model for new skills usage" },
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
  { name: "Several versions of a code graph", where: "New code graphs", to: "/admin/graph-updates", words: "software version choose dropdown list release live at the same time turn on off" },
  { name: "Models", where: "Connections", to: "/admin/models", words: "llm model context window limits" },
  { name: "LLM endpoints and their keys", where: "Models", to: "/admin/models/endpoints", words: "llm proxy gateway azure openai anthropic claude api key address url timeout certificate cost" },
  { name: "Long investigations", where: "Models", to: "/admin/models/limits", words: "limits compaction tokens tool results preview harness" },
  { name: "Decision model", where: "Models", to: "/admin/models/decision", words: "small model filter leave out watch only" },
  { name: "People", where: "Access", to: "/admin/people", words: "person id password role lumina admin project admin graph manager forgot block" },
  { name: "Access requests", where: "People, while project access is on", to: "/admin/people/requests", words: "permission grant approve decline allow user who may open" },
  { name: "MCP keys", where: "Access", to: "/admin/mcp-keys", words: "claude code assistant key" },
  { name: "Company sign-in (SSO)", where: "Access", to: "/admin/sign-in", words: "sso openid oidc login entra" },
  { name: "Project access", where: "Company sign-in", to: "/admin/sign-in", words: "permission restrict limit who may open see projects ask request grant user" },
  { name: "My password", where: "At the bottom of the menu", to: "/admin/password", words: "change password own" },
  { name: "Storage", where: "Server", to: "/admin/storage", words: "disk space delete investigations files free" },
  { name: "Guides", where: "With pictures, step by step", to: "/admin/guides", words: "help documentation manual how to" },
  { name: "Guide for Project Admins", where: "Guides", to: "/admin/guides/project-admins", words: "help documentation manual how to" },
  { name: "Guide for Graph Managers", where: "Guides", to: "/admin/guides/graph-managers", words: "help documentation manual how to" },
  { name: "User guide", where: "In LUMINA, at the top of every page", to: "/guide", words: "help documentation manual how to" },
  { name: "Contact", where: "The names that people see at the bottom left", to: "/admin/contact", words: "help support info information button person e-mail phone team" },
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
    { name: `${p.name}: source code`, where, to: `${at}/source`, words: `${words} codebase repository git folder agent reads code turn on off left out` },
    { name: `${p.name}: tickets, tag and file rules`, where, to: `${at}/tickets`, words: `${words} jira rtc connection prefix files tag label analysed done automatic` },
    { name: `${p.name}: root cause feedback`, where, to: `${at}/feedback`, words: `${words} answers right wrong quality numbers` },
    { name: `${p.name}: people`, where, to: `${at}/people`, words: `${words} project admin graph manager role user access request permission` },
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
