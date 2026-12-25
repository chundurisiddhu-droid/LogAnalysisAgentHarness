// What the page with both logs side by side shows (pages/ComparePage.tsx): the numbered differences, and
// one entry for each row on the screen.
import type { Compared, CompareLine, CompareRow, FoundDifference, GoodRunFound } from "./api";

/** One of the numbered differences: as the agent sees it, or as LUMINA found it. */
export interface Item {
  kind: string;
  title: string;
  why: string;
  /** What the agent says about it; "" when the logs are lined up somewhere else than it did. */
  group: "first" | "follows" | "aside" | "not_looked" | "";
  good: number[];
  problem: number[];
}

/** One row on the screen. All have the same height, so only those in view are drawn. */
export type View =
  | { what: "row"; row: CompareRow; item: number }
  /** Lines that were left out; `gap` is its number, to open it. */
  | { what: "gap"; row: CompareRow; gap: number }
  /** One line of each log in an opened gap. */
  | { what: "extra"; good: number | null; problem: number | null; gap: number }
  | { what: "zero" }
  | { what: "first" }
  | { what: "end" };

const same = (a: { path: string; line: number }, b: { path: string; line: number }) =>
  a.path === b.path && a.line === b.line;

/** What the agent said, if it lined the logs up at the same lines. */
export function foundFor(found: GoodRunFound[], good: string, problem: string): GoodRunFound | undefined {
  const at = (p: { path: string; line: number }) => `${p.path}:${p.line}`;
  return found.findLast((f) => at(f.good) === good && at(f.problem) === problem);
}

export function itemsOf(c: Compared, found: GoodRunFound | undefined): Item[] {
  if (!found || !same(found.good, c.good) || !same(found.problem, c.problem)) {
    return c.differences.map((d) => ({ ...d, why: d.note, group: "" }));
  }
  const item = (group: Item["group"]) => (d: FoundDifference): Item => ({
    kind: d.kind,
    title: d.title,
    why: d.why ?? "",
    group,
    good: d.good.map((l) => l.line),
    problem: d.problem.map((l) => l.line),
  });
  return [
    ...(found.first ? [item("first")(found.first)] : []),
    ...found.follows.map(item("follows")),
    ...found.set_aside.map(item("aside")),
    ...found.not_looked_at.map(item("not_looked")),
  ];
}

const size = (gap: [number, number] | null) => (gap ? gap[1] - gap[0] + 1 : 0);

/** All rows. `opened`: the gaps whose lines are shown, or "all". */
export function viewsOf(c: Compared, items: Item[], opened: "all" | Set<number>): View[] {
  const goodItem = new Map<number, number>();
  const problemItem = new Map<number, number>();
  items.forEach((it, i) => {
    for (const n of it.good) goodItem.set(n, i);
    for (const n of it.problem) problemItem.set(n, i);
  });
  const out: View[] = [];
  let first = items.findIndex((it) => it.group === "first");
  c.rows.forEach((row, gap) => {
    if (row.what === "gap") {
      out.push({ what: "gap", row, gap });
      if (opened !== "all" && !opened.has(gap)) return;
      for (let i = 0; i < Math.max(size(row.good_gap), size(row.problem_gap)); i++) {
        const line = (g: [number, number] | null) => (g && g[0] + i <= g[1] ? g[0] + i : null);
        out.push({ what: "extra", good: line(row.good_gap), problem: line(row.problem_gap), gap });
      }
      return;
    }
    const item = goodItem.get(row.good?.line ?? 0) ?? problemItem.get(row.problem?.line ?? 0) ?? -1;
    if (row.good?.line === c.good.line) out.push({ what: "zero" });
    if (first >= 0 && item === first) {
      out.push({ what: "first" });
      first = -1;
    }
    out.push({ what: "row", row, item });
  });
  out.push({ what: "end" });
  return out;
}

/** Where a difference stands: its first row, or the gap with its lines when they come all the time. */
export function rowOf(views: View[], items: Item[], n: number): number {
  const at = views.findIndex((v) => v.what === "row" && v.item === n);
  const item = items[n];
  if (at >= 0 || !item) return at;
  const has = (gap: [number, number] | null, lines: number[]) => !!gap && lines.some((l) => l >= gap[0] && l <= gap[1]);
  return views.findIndex((v) => v.what === "gap" && (has(v.row.good_gap, item.good) || has(v.row.problem_gap, item.problem)));
}

/** The difference to begin with: the first one, but not one from before the logs are lined up. */
export function beginAt(views: View[], items: Item[]): number {
  if (items[0]?.group) return 0;
  const zero = views.findIndex((v) => v.what === "zero");
  return Math.max(0, items.findIndex((_, i) => rowOf(views, items, i) > zero));
}

/** "16 lines that come all the time", "3 other lines". */
export function gapText(gap: [number, number] | null, often: boolean): string {
  const n = size(gap);
  if (!n) return "";
  const lines = `${n.toLocaleString("en-GB")} ${often ? "" : "other "}${n === 1 ? "line" : "lines"}`;
  return often ? `${lines} that ${n === 1 ? "comes" : "come"} all the time` : lines;
}

/** Seconds that a step came later (or sooner) than in the good run, when that is worth a look. */
export function laterBy(good: CompareLine | null, problem: CompareLine | null): number | null {
  if (good?.at == null || problem?.at == null) return null;
  const by = problem.at - good.at;
  return Math.abs(by) >= 0.1 ? by : null;
}
