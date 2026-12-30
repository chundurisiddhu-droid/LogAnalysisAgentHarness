// Which software a code graph is of, when people can choose between several (backend: graphs/choice.py).
import type { GraphBrief, GraphVersion, Investigation } from "./api";
import { fmtDay } from "./format";

/** "1.2.2"; a graph that doesn't say its software version goes by the date of its code. */
export const softwareOf = (g: GraphBrief): string => g.software_version || fmtDay(g.code_date);

/** In a list to choose from: "1.2.2 · code of 12 Dec 2026". */
export const named = (g: GraphBrief): string =>
  g.software_version ? `${g.software_version} · code of ${fmtDay(g.code_date)}` : `Code of ${fmtDay(g.code_date)}`;

/** In a sentence: "1.2.2", or "the code of 12 Dec 2026". */
export const spoken = (g: GraphBrief): string => g.software_version || `the code of ${fmtDay(g.code_date)}`;

const key = (s: string) => s.trim().replace(/\s+/g, " ").toLowerCase();
const number = (s: string) => {
  const text = key(s).replace(/^\D+(?=\d)/, "");
  return /^\d/.test(text) ? text : "";
};

/** One of these names stands for this software version, as "IVI 1.2.2" does for 1.2.2. */
export function standsFor(names: string[], software: string): boolean {
  const n = number(software);
  return names.some((x) => key(x) === key(software) || (n !== "" && number(x) === n));
}

/** For the code graph page: people can choose this version now. */
export const isLive = (v: GraphVersion): boolean => v.status === "live" || !!v.offered;

/** The version that people can choose for the same software now, if it isn't this one. */
export const liveFor = (v: GraphVersion, all: GraphVersion[]): GraphVersion | undefined =>
  all.find((x) => x.id !== v.id && isLive(x) && key(x.software_version) === key(v.software_version));

/** People could choose a graph of this software before. */
export const wasLive = (v: GraphVersion, all: GraphVersion[]): boolean =>
  all.some((x) => !!x.live_at && key(x.software_version) === key(v.software_version));

/** "Software 1.2.2", for an investigation that started when people could choose. Else empty. */
export function softwareText(inv: Pick<Investigation, "graph" | "logs_versions">): string {
  if (!inv.graph || !inv.logs_versions?.length) return "";
  return inv.graph.software_version ? `Software ${inv.graph.software_version}` : `Code of ${fmtDay(inv.graph.code_date)}`;
}
