// Runs: the same problem investigated again, usually with another model.
import { CAUSE_LABELS, LABEL_TEXT, type Investigation, type InvestigationBrief, type InvestigationRun, type InvestigationStatus } from "./api";
import { count } from "./format";

const AT_WORK = new Set<InvestigationStatus>(["preparing", "queued", "running", "waiting"]);
export const isAtWork = (status: InvestigationStatus) => AT_WORK.has(status);

/** What a list says about an investigation: with several runs, the run at work comes first. */
export const statusOf = (i: InvestigationBrief): InvestigationStatus => i.run_group?.active_status ?? i.status;
/** The run that a list opens. */
export const openId = (i: InvestigationBrief): string => i.run_group?.active_id ?? i.id;
export const runsText = (i: InvestigationBrief): string => (i.run_group ? count(i.run_group.count, "run") : "");
/** Who started the investigation, and when: its first run. */
export const startOf = (i: InvestigationBrief) => ({
  by: i.run_group?.started_by ?? i.started_by,
  at: i.run_group?.started_at ?? i.created_at,
});

/** "Run 2 of 3"; "Run 3" when one before it was deleted. */
export function runName(run: InvestigationRun, runs: InvestigationRun[]): string {
  return runs[runs.length - 1].number === runs.length ? `Run ${run.number} of ${runs.length}` : `Run ${run.number}`;
}

/** The runs with a report. */
export const reported = (runs: InvestigationRun[]) => runs.filter((r) => r.report_version);

export function runState(run: InvestigationRun, inv: Investigation, status: Record<InvestigationStatus, string>): string {
  if (isAtWork(run.status) || !run.root_cause_label) return status[run.status];
  return `${CAUSE_LABELS[inv.agent]}: ${LABEL_TEXT[run.root_cause_label]}`;
}

/** The page that compares two reports. Each is named by its run, and by its version if it isn't the
 * latest one: "2" or "2.1". */
export function comparePage(id: string, left?: string | number, right?: string | number): string {
  const q = new URLSearchParams();
  if (left) q.set("left", String(left));
  if (right) q.set("right", String(right));
  return `/investigations/${id}/compare${q.size ? `?${q}` : ""}`;
}

/** "ticket, files and code graph" */
export function list(words: string[]): string {
  return words.length < 2 ? (words[0] ?? "") : `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
}
