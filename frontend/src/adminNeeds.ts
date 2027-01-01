// The words for what needs a LUMINA Admin: on Home, and on a project's page. What doesn't work is
// in health.ts.

import type { AdminNeed } from "./api";
import { count, inText } from "./format";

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
    case "no_model":
      return {
        title: "There is no model yet",
        text: "Without one, no investigation can start.",
        button: "Add a model",
        to: "/admin/models",
      };
    case "no_endpoint":
      return {
        title: `The model ${n.name} has no endpoint`,
        text: "LUMINA doesn't know where to call it.",
        button: "Choose one",
        to: "/admin/models",
      };
    case "no_endpoint_address":
    case "no_endpoint_key":
      return {
        title: `The endpoint ${n.name} has no ${n.kind === "no_endpoint_key" ? "key" : "address"}`,
        text: `${count(n.count, "model")} can't be called without it.`,
        button: "Enter it",
        to: "/admin/models/endpoints",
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
    case "access_alone":
      return {
        title: `${n.count === 1 ? `${n.by} asks` : `${n.count} people ask`} for access to ${here ? "this project" : project}`,
        text: "It has no Project Admin, so only you can answer.",
        button: "Answer",
        to: here ? `${at}/people` : "/admin/people/requests",
      };
    case "access_late":
      return {
        title: of(`${n.count === 1 ? `the request of ${n.by} for access has` : `${n.count} requests for access have`} no answer for days`),
        text: `Asked ${inText(n.at)}. ${n.message} can answer, and you.`,
        button: "Look",
        to: here ? `${at}/people` : "/admin/people/requests",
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
