// The words of the root cause feedback: the question, the answers and their counts.

import type { Verdict, VerdictCounts } from "./api";

export const VERDICTS: Verdict[] = ["right", "partly", "wrong"];
export const VERDICT_TEXT: Record<Verdict, string> = { right: "Right", partly: "Partly right", wrong: "Wrong" };

/** Without logs a report names the cause to check first ("Leading cause"), so it is right when the
 * real cause is in its fault tree. */
export const askText = (cause: string) =>
  cause === "Leading cause" ? "Was the real cause in the fault tree?" : "Was the root cause right?";

export const answered = (n: VerdictCounts) => n.right + n.partly + n.wrong;

export const countsText = (n: VerdictCounts) => `${n.right} right, ${n.partly} partly right, ${n.wrong} wrong`;

const LONG_DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long" });

/** "9 days ago, on 16 December" */
export function agoText(iso: string, now = new Date()): string {
  const then = new Date(iso);
  const days = Math.round(
    (new Date(now.toDateString()).getTime() - new Date(then.toDateString()).getTime()) / 86_400_000,
  );
  const year = then.getFullYear() === now.getFullYear() ? "" : ` ${then.getFullYear()}`;
  return `${days} days ago, on ${LONG_DAY.format(then)}${year}`;
}

const month = (value: string, format: "short" | "long") => {
  const [y, m] = value.split("-").map(Number);
  return new Intl.DateTimeFormat("en-GB", { month: format, ...(format === "long" && { year: "numeric" }) }).format(
    new Date(y, m - 1, 1),
  );
};
/** "2026-12" as "Dec", and as "December 2026". */
export const monthText = (value: string) => month(value, "short");
export const longMonthText = (value: string) => month(value, "long");
