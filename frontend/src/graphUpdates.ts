// The words for the code graphs that come in by themselves: on a project's graph page and in
// LUMINA Admin.

import type { GraphArrival, GraphUpdatesProject, GraphUpdateState } from "./api";
import { fmtWhen } from "./format";

/** The colour and the word of a state. `live` is the number of the live version. */
export function stateTag(state: GraphUpdateState, live?: number): { tag: string; text: string } {
  switch (state) {
    case "ok":
      return { tag: "ok", text: "Up to date" };
    case "coming":
      return { tag: "warn", text: "A new graph is coming" };
    case "waiting":
      return { tag: "warn", text: "Waits for you" };
    case "stopped":
      return { tag: "fail", text: "Stopped by a check" };
    case "problem":
      return { tag: "fail", text: "Can't take graphs" };
    case "quiet":
      return { tag: "warn", text: "Nothing new" };
    case "hold":
      return { tag: "old", text: live ? `Stays on v${live}` : "No graph goes live" };
    case "hand":
      return { tag: "old", text: "By hand so far" };
    case "first":
      return { tag: "old", text: "No graph yet" };
    case "locked":
      return { tag: "old", text: "Locked" };
  }
}

/** The states a person has to do something about. */
export const NEEDS_YOU: GraphUpdateState[] = ["waiting", "stopped", "problem", "quiet"];

export function needsYou(projects: GraphUpdatesProject[]): number {
  return projects.filter((p) => NEEDS_YOU.includes(p.state)).length;
}

/** What LUMINA did with a graph that came in. */
export function outcomeText(a: GraphArrival): string {
  switch (a.outcome) {
    case "live":
      return `Went live as v${a.number}`;
    case "same":
      return `The same code as v${a.number}, so nothing changed`;
    case "waiting":
      return `Kept as v${a.number}, with a warning. It didn't go live by itself`;
    case "stopped":
      return `Kept as v${a.number}, a check failed. It didn't go live`;
    case "kept":
      return `Kept as v${a.number}. New graphs were on hold, or a newer one was live`;
    default:
      return `Being checked as v${a.number}`;
  }
}

/** The same, as a sentence about that graph. */
export function outcomeSentence(a: GraphArrival): string {
  const start = { live: "It", same: "It has", waiting: "It was", stopped: "It was", kept: "It was", "": "It is" };
  const text = outcomeText(a);
  return `${start[a.outcome]} ${text[0].toLowerCase()}${text.slice(1)}.`;
}

/** A time in the middle of a sentence: "yesterday 09:30". */
export function when(iso: string | null | undefined): string {
  return fmtWhen(iso).replace(/^(Today|Yesterday)/, (w) => w.toLowerCase());
}

export function daysText(days: number): string {
  if (days % 7 === 0) return days === 7 ? "a week" : `${days / 7} weeks`;
  return days === 1 ? "a day" : `${days} days`;
}

export interface TeamFolder {
  name: string;
  folder: string;
}

/** What the team whose jobs build the graphs has to do, ready to send. */
export function teamText(folders: TeamFolder[], testedBuilds: string[]): string {
  const width = Math.max(0, ...folders.map((f) => f.folder.length));
  return `Hello,

LUMINA takes new code graphs from a folder on its server. Could the job of each project please do this at its end?

1. Write a small file graph-info.json into the project's folder (the list is below). It says from which commit the graph was built, the day of that commit, and the release the code belongs to (software_version, which you can leave out).

2. Copy graphify-out.zip next to it, first under the name graphify-out.zip.part, readable for everyone.

3. When the copy is complete, rename it to graphify-out.zip. LUMINA takes the graph only then, so it never reads half a file.

As shell commands:

D=${folders[0]?.folder ?? "<the project's folder>"}
echo '{ "commit": "4f1c9ab", "code_date": "2026-12-24", "software_version": "1.9.0" }' > "$D/graph-info.json"
install -m 644 graphify-out.zip "$D/graphify-out.zip.part"
mv "$D/graphify-out.zip.part" "$D/graphify-out.zip"

LUMINA removes both files once it has them. It checks the graph and uses it when every check passes. If the code hasn't changed, it keeps the graph it has.

The graph has to be built with ${testedBuilds.join(", or ") || "a Graphify version that LUMINA has tested"}. LUMINA stops graphs from other versions.

The folders:
${folders.map((f) => `${f.folder.padEnd(width)}   ${f.name}`).join("\n")}`;
}

/** What failed in one graph, for the team that built it. */
export function failedText(
  project: string,
  a: { arrived_at: string; filename: string } | undefined,
  failed: { name: string; detail: string }[],
  hasLive: boolean,
): string {
  const what = a ? `${a.filename}, which came ${when(a.arrived_at)},` : "The last code graph";
  return `Hello,

LUMINA didn't use the new code graph of ${project}. ${what} didn't pass these checks:

${failed.map((c) => `- ${c.name}: ${c.detail}`).join("\n")}

Could you please look at the job and put a new graph into the folder?${hasLive ? " The old graph is used until then." : ""}`;
}
