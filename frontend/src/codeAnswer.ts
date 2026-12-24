// What the page of an answer about the code works out itself: which code is drawn, where the
// boxes stand, and which log statement is which.

import type { CodeAnswer, CodeEntry, CodeLink } from "./api";

export const FIRST_DRAWN = 12;
export const MOST_DRAWN = 30;

export const BOX = { width: 212, height: 48, gapX: 76, gapY: 16, pad: 14 };

export type DrawnLink = CodeLink<string>;

/** An answer's links, by reference: boxes that are opened later have no number. */
export function linksByRef(answer: CodeAnswer): DrawnLink[] {
  const ref = new Map(answer.code.map((c) => [c.n, c.ref]));
  return answer.links.flatMap((l) => {
    const from = ref.get(l.from);
    const to = ref.get(l.to);
    return from && to ? [{ ...l, from, to }] : [];
  });
}

/** How many boxes a drawing starts with: all code the answer names, and what is nearest to it. */
export function firstDrawn(answer: CodeAnswer): number {
  const cited = answer.code.filter((c) => c.cited).length;
  return Math.min(answer.code.length, MOST_DRAWN, Math.max(cited, FIRST_DRAWN));
}

export function mergeLinks(a: DrawnLink[], b: DrawnLink[]): DrawnLink[] {
  const seen = new Set(a.map((l) => `${l.from} ${l.to}`));
  return [...a, ...b.filter((l) => !seen.has(`${l.from} ${l.to}`))];
}

export interface Placed {
  entry: CodeEntry;
  x: number;
  y: number;
}

/** Callers on the left, what they call on the right. A call back to the left (a loop) doesn't
 *  move its box. */
export function layout(code: CodeEntry[], links: DrawnLink[]) {
  const refs = new Set(code.map((c) => c.ref));
  const out = new Map<string, string[]>(code.map((c) => [c.ref, []]));
  for (const l of links) if (refs.has(l.from) && refs.has(l.to) && l.from !== l.to) out.get(l.from)!.push(l.to);

  // Walk down from every box; a link to a box that is still on the way down closes a loop.
  const state = new Map<string, "open" | "done">();
  const forward: [string, string][] = [];
  const order: string[] = [];
  const visit = (start: string) => {
    const stack: { ref: string; next: number }[] = [{ ref: start, next: 0 }];
    state.set(start, "open");
    while (stack.length) {
      const top = stack[stack.length - 1];
      const to = out.get(top.ref)![top.next++];
      if (to === undefined) {
        state.set(top.ref, "done");
        order.push(top.ref);
        stack.pop();
      } else if (state.get(to) !== "open") {
        forward.push([top.ref, to]);
        if (!state.has(to)) {
          state.set(to, "open");
          stack.push({ ref: to, next: 0 });
        }
      }
    }
  };
  const called = new Set(links.filter((l) => l.from !== l.to).map((l) => l.to));
  for (const c of [...code.filter((x) => !called.has(x.ref)), ...code]) if (!state.has(c.ref)) visit(c.ref);

  const column = new Map(code.map((c) => [c.ref, 0]));
  const next = new Map<string, string[]>();
  for (const [a, b] of forward) next.set(a, [...(next.get(a) ?? []), b]);
  for (const ref of [...order].reverse()) {
    for (const to of next.get(ref) ?? []) column.set(to, Math.max(column.get(to)!, column.get(ref)! + 1));
  }
  // A box that nothing calls stands next to what it calls, not at the far left.
  const before = new Set(forward.map(([, b]) => b));
  for (const c of code) {
    const tos = next.get(c.ref);
    if (!before.has(c.ref) && tos) column.set(c.ref, Math.min(...tos.map((t) => column.get(t)!)) - 1);
  }

  const columns: string[][] = [];
  const least = Math.min(...column.values());
  for (const c of code) (columns[column.get(c.ref)! - least] ??= []).push(c.ref);
  const cols = columns.filter(Boolean);
  // Boxes without a link stand below the others, so that the links are seen first.
  const linked = new Set(forward.flat());
  for (const col of cols) col.sort((a, b) => Number(linked.has(b)) - Number(linked.has(a)));
  // Each column in the order of the boxes it hangs on in the column before.
  const row = new Map<string, number>();
  cols.forEach((col, i) => {
    if (i > 0) {
      const at = (ref: string) => {
        const from = forward.filter(([, b]) => b === ref).flatMap(([a]) => (row.has(a) ? [row.get(a)!] : []));
        return from.length ? from.reduce((x, y) => x + y, 0) / from.length : Number.MAX_SAFE_INTEGER;
      };
      const where = new Map(col.map((r) => [r, at(r)]));
      col.sort((a, b) => where.get(a)! - where.get(b)!);
    }
    col.forEach((r, j) => row.set(r, j - (col.length - 1) / 2));
  });

  const tallest = Math.max(1, ...cols.map((c) => c.length));
  const step = BOX.height + BOX.gapY;
  const height = tallest * step - BOX.gapY + 2 * BOX.pad;
  const entry = new Map(code.map((c) => [c.ref, c]));
  const placed: Placed[] = cols.flatMap((col, i) =>
    col.map((ref) => ({
      entry: entry.get(ref)!,
      x: BOX.pad + i * (BOX.width + BOX.gapX),
      y: height / 2 + row.get(ref)! * step - BOX.height / 2,
    })),
  );
  const width = Math.max(1, cols.length) * (BOX.width + BOX.gapX) - BOX.gapX + 2 * BOX.pad;
  return { placed, width, height };
}

export interface LogText {
  /** Its number in the answer's list of log statements. */
  i: number;
  code: CodeEntry;
  text: string;
  level: string;
  line: number | null;
}

/** Every log statement of the answer, numbered as the log search has them. */
export function logTexts(answer: CodeAnswer): LogText[] {
  let i = 0;
  return answer.code.flatMap((code) =>
    code.prints.map((p) => ({ i: i++, code, text: p.pieces.join(" … ") || p.text, level: p.level, line: p.line })),
  );
}

/** The log statements that are ticked at first: those of the code the answer names, or all when
 *  that code has no line. */
export function firstTicked(texts: LogText[], counts: (number | null)[]): Set<number> {
  const found = texts.filter((t) => (counts[t.i] ?? 0) > 0);
  const cited = found.filter((t) => t.code.cited);
  return new Set((cited.length ? cited : found).map((t) => t.i));
}

/** A sentence in pieces: text, and the numbers it points at. */
export function sentenceParts(text: string): (string | number)[] {
  return text
    .split(/(\[\d+\])/)
    .filter(Boolean)
    .map((p) => (/^\[\d+\]$/.test(p) ? Number(p.slice(1, -1)) : p));
}

/** "UplinkScheduler" and "onWake()" of "UplinkScheduler.onWake()". */
export function nameParts(name: string): [string, string] {
  const at = name.lastIndexOf(".", name.indexOf("(") < 0 ? undefined : name.indexOf("("));
  return at > 0 ? [name.slice(0, at), name.slice(at + 1)] : ["", name];
}

export const place = (c: { file: string; line: number | null }) =>
  `${c.file.split("/").pop()}${c.line ? `:${c.line}` : ""}`;
