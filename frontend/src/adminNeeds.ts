// The words for what needs a LUMINA Admin: on Home, and on a project's page.

import type { AdminNeed } from "./api";
import { count, fmtBytes, inText } from "./format";

export interface NeedText {
  title: string;
  text: string;
  button: string;
  to: string;
}

const by = (n: AdminNeed) => [n.by && `by ${n.by}`, n.at && inText(n.at)].filter(Boolean).join(", ");

/** ``here``: on the project's own page, where its name doesn't have to be said again. */
export function needText(n: AdminNeed, here = false): NeedText {
  const project = n.project_name ?? "";
  const of = (text: string) => (here ? text[0].toUpperCase() + text.slice(1) : `${project}: ${text}`);
  const at = `/admin/projects/${n.project_key}`;
  switch (n.kind) {
    case "tracker":
      return {
        title: `${n.name} doesn't work`,
        text: `${n.count ? `${count(n.count, "project")} can't fetch tickets. ` : ""}Since ${inText(n.at)}: ${n.message}`,
        button: "Fix it",
        to: "/admin/trackers",
      };
    case "no_model":
      return {
        title: "There is no model yet",
        text: "Without one, no investigation can start.",
        button: "Add a model",
        to: "/admin/models",
      };
    case "no_proxy":
      return {
        title: "The address of the LLM proxy is missing",
        text: "LUMINA reaches the models through your company's proxy.",
        button: "Enter it",
        to: "/admin/models/proxy",
      };
    case "no_proxy_key":
      return {
        title: "There is no key for the LLM proxy",
        text: "The proxy most likely refuses LUMINA without one.",
        button: "Enter it",
        to: "/admin/models/proxy",
      };
    case "disk":
      return {
        title: "The disk is nearly full",
        text: `${fmtBytes(n.count)} are free. When it is full, no investigation can start.`,
        button: "Free space",
        to: "/admin/storage",
      };
    case "scripts":
      return {
        title: `${count(n.count, "Python script waits", "Python scripts wait")} for your approval`,
        text: `${here ? "Added" : project ? `For ${project}, added` : "For all projects, added"} ${by(n)}`,
        button: "Read",
        to: "/admin/scripts",
      };
    case "skill_waiting":
      return {
        title: of(`${n.count ? "a change of " : ""}the skill ${n.name} waits for your approval`),
        text: `Sent ${by(n)}`,
        button: "Check it",
        to: `/admin/all-skills/${n.project_key}/${n.name}`,
      };
    case "graph_waiting":
      return {
        title: of("a new code graph waits for you"),
        text: `Version ${n.count} came with a warning, so it didn't go live by itself.`,
        button: "Look at it",
        to: `${at}/graph`,
      };
    case "graph_stopped":
      return {
        title: of("a check stopped the new code graph"),
        text: `Version ${n.count} is not live. The one before is still used.`,
        button: "Look at it",
        to: `${at}/graph`,
      };
    case "graph_problem":
      return {
        title: of("new code graphs can't come in"),
        text: n.message,
        button: "Look at it",
        to: `${at}/graph`,
      };
    case "graph_quiet":
      return {
        title: of(`no new code graph for ${count(n.count, "day")}`),
        text: n.at ? `The last one came ${inText(n.at)}.` : "Is the job that builds it still running?",
        button: "Look at it",
        to: `${at}/graph`,
      };
    case "graph_checked":
      return {
        title: of("the code graph is not live yet"),
        text: `Version ${n.count} is checked. Investigations use it once you make it live.`,
        button: "Look at it",
        to: `${at}/graph`,
      };
    case "no_graph":
      return {
        title: here ? "No code graph yet" : `${project} has no code graph`,
        text: "Investigations there see only the logs, not the code.",
        button: "Upload graph",
        to: `${at}/graph?upload=1`,
      };
    case "no_tracker":
      return {
        title: here ? "No Jira or RTC connection" : `${project} has no Jira or RTC connection`,
        text: "People there can start only with files of their own.",
        button: "Choose one",
        to: `${at}/tickets`,
      };
    case "not_live":
      return {
        title: project ? of("changes of the skills are not live yet") : "Changes of the skills for all projects are not live yet",
        text: `Made ${by(n)}`,
        button: "Look at them",
        to: project ? `${at}/skills` : "/admin/skills",
      };
    default:
      return { title: n.kind, text: n.message, button: "Open", to: "/admin" };
  }
}
