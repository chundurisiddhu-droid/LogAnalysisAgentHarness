// The words of the skill builder: the same everywhere for the state of a skill, its files and its
// numbers.

import type { SkillChat, SkillChatItem, SkillDocument, SkillRow, SkillStatus, SkillUsage } from "../../api";
import { count, inText } from "../../format";

type Look = "ok" | "warn" | "fail" | "old";

export const STATUS: Record<SkillStatus, [string, Look]> = {
  draft: ["Not sent yet", "old"],
  waiting: ["Waits for admin approval", "warn"],
  rejected: ["Rejected", "fail"],
  approved: ["Approved", "ok"],
  off: ["Turned off", "old"],
  gone: ["Taken out by an admin", "old"],
};

const CHANGE = {
  draft: "A change is not sent yet",
  waiting: "A change waits for admin approval",
  rejected: "A change was rejected",
};

/** What the list says below the status. */
export function moreOf(row: SkillRow): string {
  if (row.change) return CHANGE[row.change];
  if (row.status === "waiting") return `Sent ${inText(row.sent_at)}`;
  if (row.status === "rejected") return `By ${row.decided_by}, ${inText(row.decided_at)}`;
  if (row.status === "approved" && row.decided_by) return `By ${row.decided_by}, ${inText(row.decided_at)}`;
  return "";
}

/** The status beside the name of the skill: of the change, when there is one. */
export function statusOf(chat: SkillChat): [string, Look] | null {
  if (chat.change) return STATUS[chat.change];
  return chat.skill_status ? STATUS[chat.skill_status] : null;
}

/** What the line below the name of the skill says. */
export function skillText(chat: SkillChat): string {
  const { skill, in_use, skill_status, change } = chat;
  if (!skill) return "";
  if (change)
    return `Version ${skill.number}. Marked: what is different from version ${in_use}, which the agent gets until an admin approves this one.`;
  if (skill_status === "approved") return `The agent uses version ${skill.number} in investigations of ${chat.project_name}.`;
  if (skill_status === "off") return "An admin turned it off, so the agent doesn't get it now.";
  if (skill_status === "gone") return "An admin took it out of the project, so the agent doesn't get it.";
  if (skill_status === "waiting") return "An admin checks it. Click a line to see where it comes from.";
  return "Click a line to see where it comes from, or to change it.";
}

export interface StateText {
  title: string;
  text: string;
  /** "": one quiet line. */
  look: "wait" | "in" | "bk" | "";
}

/** Something that happened to the skill, in the chat. null: nothing to show. */
export function stateText(item: Extract<SkillChatItem, { kind: "state" }>): StateText | null {
  const { what, text, version, change } = item.data;
  const by = item.by || "Someone";
  const it = change ? "the change" : "the skill";
  switch (what) {
    case "sent":
      return {
        title: `${by} sent ${it} to the admin`,
        text: text ? `“${text}”` : "You see here what the admin decides.",
        look: "wait",
      };
    case "taken_back":
      return { title: `${by} took it back from the admin`, text: "", look: "" };
    case "approved":
      return {
        title: `${by} approved ${it}`,
        text: `The agent uses it from now on.${change ? ` Version ${version} replaces the one before.` : ""} If something is wrong later, write it here: your change goes to the admin again.`,
        look: "in",
      };
    case "rejected":
      return { title: `${by} rejected ${it}`, text: text && `“${text}”`, look: "bk" };
    case "edited":
      return { title: `${by} changed the text by hand`, text: "", look: "" };
    case "thrown_away":
      return { title: `${by} threw the change away`, text: `Version ${version} stays in use.`, look: "" };
    case "back_to":
      return { title: `${by} went back to version ${version}`, text: "", look: "" };
    case "on":
      return { title: `${by} turned the skill on`, text: "", look: "" };
    case "off":
      return { title: `${by} turned the skill off`, text: "The agent doesn't get it now.", look: "" };
    case "skipped":
      return { title: `${by} doesn't know the answers`, text: "These things stay open in the skill. The admin sees that too.", look: "" };
    case "unread":
      return { title: "LUMINA can't read a file", text, look: "bk" };
    case "model":
      return { title: `From now on LUMINA works with ${text}`, text: "", look: "" };
    case "stopped":
      return { title: "Stopped", text: "Write what LUMINA should do instead.", look: "" };
    default:
      return null;
  }
}

// -- files ------------------------------------------------------------------------------------
/** The kinds of files that LUMINA can read. */
export const KINDS = [".docx", ".pdf", ".html", ".htm", ".md", ".markdown", ".txt", ".png", ".jpg", ".jpeg"];

/** Why there is no point in sending this file, or "". */
export function cantRead(filename: string): string {
  const ending = /\.[^.]+$/.exec(filename.toLowerCase())?.[0] ?? "";
  if (KINDS.includes(ending)) return "";
  if (ending === ".doc") return "Old Word format. Save it as .docx and add it again.";
  return "LUMINA can't read this kind of file.";
}

/** Such as "DOCX", for the small square before its name. */
export const kindOf = (filename: string) => (/\.([^.]+)$/.exec(filename)?.[1] ?? "file").slice(0, 4).toUpperCase();

/** What is in it: "148 pages, 62 chapters, 12 pictures". */
export function factsOf({ facts: f }: SkillDocument): string {
  if (!f) return "";
  return [
    f.pages ? count(f.pages, "page") : "",
    f.chapters ? count(f.chapters, "chapter") : "",
    f.pictures ? count(f.pictures, "picture") : "",
  ]
    .filter(Boolean)
    .join(", ");
}

/** What of it LUMINA doesn't have, or "". */
export function missingOf(d: SkillDocument): string {
  if (d.status === "failed") return d.error;
  return [
    d.facts?.unread ? `${count(d.facts.unread, "page")} from a scanner ${d.facts.unread === 1 ? "was" : "were"} not read.` : "",
    d.facts?.lost ? `${count(d.facts.lost, "picture")} can't be opened here (an old Windows format).` : "",
  ]
    .filter(Boolean)
    .join(" ");
}

// -- numbers ----------------------------------------------------------------------------------
/** "950", "397k" or "1.2M". */
export function shortCount(n: number): string {
  if (n < 1000) return String(n);
  return n < 999_500 ? `${Math.round(n / 1000)}k` : `${(n / 1e6).toFixed(1)}M`;
}

export function stepName(s: SkillUsage["steps"][number]): string {
  switch (s.step) {
    case "build":
      return "First version";
    case "answers":
      return "Your answers";
    case "files":
      return "More files";
    case "earlier":
      return "Before LUMINA counted each step";
    default:
      return s.said ? `“${s.said}”` : "A message";
  }
}
