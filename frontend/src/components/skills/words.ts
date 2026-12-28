// The words of the skill builder: the same everywhere for the state of a skill.

import type { SkillChat, SkillChatItem, SkillRow, SkillStatus } from "../../api";
import { inText } from "../../format";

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

/** The state on the tab of the skill: of the change, when there is one. */
export function tabState(chat: SkillChat): [string, Look] | null {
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
  if (skill_status === "waiting") return "An admin checks it. The agent doesn't get it before that.";
  if (skill_status === "rejected") return "Change it and send it again.";
  return "Read it line by line. Click a source to see what it says.";
}

export interface StateText {
  title: string;
  text: string;
  look: "wait" | "in" | "bk" | "off";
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
      return { title: `${by} took it back from the admin`, text: "", look: "off" };
    case "approved":
      return {
        title: `${by} approved ${it}`,
        text: change ? `Version ${version} replaces the one before.` : "It is one of the skills of the project now.",
        look: "in",
      };
    case "rejected":
      return { title: `${by} rejected ${it}`, text, look: "bk" };
    case "edited":
      return { title: `${by} changed the text by hand`, text: "", look: "off" };
    case "thrown_away":
      return { title: `${by} threw the change away`, text: `Version ${version} stays in use.`, look: "off" };
    case "back_to":
      return { title: `${by} went back to version ${version}`, text: "", look: "off" };
    case "on":
      return { title: `${by} turned the skill on`, text: "", look: "in" };
    case "off":
      return { title: `${by} turned the skill off`, text: "The agent doesn't get it now.", look: "off" };
    case "stopped":
      return { title: "Stopped", text: "Write what LUMINA should do instead.", look: "off" };
    default:
      return null;
  }
}

/** The kinds of files that LUMINA can read. */
export const ACCEPT = ".docx,.pdf,.html,.htm,.md,.markdown,.txt,.png,.jpg,.jpeg";
