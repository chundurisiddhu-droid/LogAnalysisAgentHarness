// The words for what an agent setup has: its lists, its dialogs, and what is not live yet.

import type { ApprovalStatus, ItemKind, SetupArg, SetupItem, SetupPage, SetupScope } from "../../api";

export const APPROVAL: Record<ApprovalStatus, { cls: string; text: string }> = {
  approved: { cls: "ok", text: "Approved" },
  pending: { cls: "warn", text: "Waits for approval" },
  rejected: { cls: "fail", text: "Not allowed" },
};

/** The kinds that have a list. (The instructions are one text.) */
export type ListKind = Exclude<ItemKind, "instructions">;

export interface KindWords {
  one: string;
  many: string;
  about: string;
  /** What the line under a name says: the header of its column, and the label in the forms. */
  use: string;
  useHint: string;
  usePlace: string;
  body: string;
  bodyPlace: string;
  namePlace: string;
}

export const KIND: Record<ListKind, KindWords> = {
  skill: {
    one: "skill",
    many: "Skills",
    about: "Know-how for one kind of problem. The agent opens a skill when it fits the ticket.",
    use: "The agent uses it when",
    useHint: "The agent sees only this line at first, and decides by it. Name the errors or words that it should look for.",
    usePlace: "The logs show UPLINK errors, or a session ends without a reason.",
    body: "What the agent should do or know",
    bodyPlace: "1. Find the last answer from the server.\n2. Count the seconds until the next request.",
    namePlace: "uplink-sessions",
  },
  doc: {
    one: "document",
    many: "Documents",
    about: "Specs, tables and notes that the agent can look things up in.",
    use: "What it is about",
    useHint: "",
    usePlace: "",
    body: "Text",
    bodyPlace: "",
    namePlace: "uplink-codes.md",
  },
  subagent: {
    one: "sub-agent",
    many: "Sub-agents",
    about: "Helpers for one job. The agent gives them a part of the work, and they answer with what they found.",
    use: "The agent gives it work when",
    useHint: "The agent decides by this line.",
    usePlace: "One long log has to be read closely around the failure.",
    body: "What it should do",
    bodyPlace: "You read one file closely around the failure, and answer with the lines that matter.",
    namePlace: "log-deep-dive",
  },
  script: {
    one: "Python script",
    many: "Python scripts",
    about: "Tools that the agent runs on the logs. Each one runs only after a LUMINA Admin approved it.",
    use: "What it does",
    useHint: "The agent decides by this line.",
    usePlace: "Turns a DLT file into text, so that the agent can search it.",
    body: "Python",
    bodyPlace: "",
    namePlace: "decode_dlt",
  },
};
export const LISTS = Object.keys(KIND) as ListKind[];

export const SKILL_SAMPLE = `---
name: uplink-sessions
description: Use when the logs show UPLINK errors, or a session ends without a reason.
---
1. Find the session number in the first line with "uplink".
2. Compare the times of the keep-alive messages.
3. A gap of more than 30 seconds means that the session was lost.`;

/** The page with the list of a kind, for one project or for all of them. */
export function placeOf(scope: SetupScope, kind: ItemKind | "files"): string {
  const page = scope === "global" ? "/admin/skills" : `/admin/projects/${scope}/skills`;
  return kind === "files" || kind === "skill" ? page : `${page}?show=${kind}`;
}

export const itemName = (i: Pick<SetupItem, "kind" | "name">) => (i.kind === "instructions" ? "the instructions" : i.name);

/** What is not live yet, e.g. "Changed the skill uplink-sessions". */
export function changeText(i: SetupItem): string {
  const verb = i.state === "new" ? "Added" : i.state === "removed" ? "Deleted" : "Changed";
  return i.kind === "instructions" ? `${verb} the instructions` : `${verb} the ${KIND[i.kind].one} ${i.name}`;
}

/** Several of them in one sentence: "Added the skill a, changed the skill b and 3 more". */
export function changesText(items: SetupItem[], most: number): string {
  const said = items.slice(0, most).map((i, n) => {
    const text = changeText(i);
    return n ? text[0].toLowerCase() + text.slice(1) : text;
  });
  return said.join(", ") + (items.length > most ? ` and ${items.length - most} more` : "");
}

export const waiting = (page: SetupPage) => page.items.filter((i) => i.state !== "live");

export function stateTag(i: SetupItem): { cls: string; text: string } {
  if (i.problems) return { cls: "fail", text: i.problems === 1 ? "1 thing to fix" : `${i.problems} things to fix` };
  if (i.state === "removed") return { cls: "fail", text: "Deleted, not live yet" };
  if (i.approval && i.approval !== "approved") return APPROVAL[i.approval];
  if (i.state === "live") return i.off ? { cls: "old", text: "Turned off" } : { cls: "ok", text: "Live" };
  return { cls: "warn", text: i.state === "new" ? "Not live yet" : "Change not live yet" };
}

export const argText = (a: SetupArg) => `${a.name} (${a.type}${a.required ? ", needed" : ""})`;

/** The text of a file without the lines between --- at its top. */
export const bodyOf = (text: string) => text.replace(/^\uFEFF?---[ \t]*\r?\n[\s\S]*?\r?\n---[ \t]*(\r?\n|$)/, "").replace(/^\n+/, "");

/** A name that a skill, sub-agent, script or document can have, from what someone typed. */
export function cleanName(kind: ListKind, raw: string): string {
  if (kind === "script") return raw.toLowerCase().replace(/[^a-z0-9_]+/g, "_");
  if (kind === "doc") return raw.replace(/[^A-Za-z0-9 ._/-]+/g, "-").replace(/^[ ./-]+/, "");
  return raw.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+/, "");
}

/** The same, once they are done typing. */
export const finalName = (kind: ListKind, raw: string) => {
  const name = cleanName(kind, raw.trim()).replace(kind === "script" ? /_+$/ : /[- ]+$/, "");
  return kind === "doc" && name && !/\.\w+$/.test(name) ? `${name}.md` : name;
};
