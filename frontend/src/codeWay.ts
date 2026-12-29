// How the agent came from a log line to the source code that it read: for the tab Code of an
// investigation, and for the lines of code under a tool call (docs/21).

import type { ToolStep } from "./trace";

export interface CodePlace {
  /** "CallAudioController.onCallEnded()" */
  name: string;
  /** "CallAudioController.java:212" */
  place: string;
  id: string;
}

/** What the backend tells about a graph or code tool (harness/graph_tools.py, code_tools.py). */
export type CodeStep = { n: number } & (
  | { what: "located"; by?: "line" | "frame" | "name"; text: string; places: CodePlace[]; ids: string[] }
  | { what: "followed"; start: string; direction: string; places: CodePlace[]; ids: string[] }
  | { what: "read"; path: string; first: number; last: number; name: string; node: string }
  | { what: "searched"; pattern: string; inside: string; hits: number; files: number; searched: number }
);
type Of<W extends CodeStep["what"]> = Extract<CodeStep, { what: W }>;

/** The source code that an investigation has, or why it has none any more. */
export interface SourceGiven {
  graph?: number;
  commit?: string;
  software?: string;
  fits?: boolean;
  statements?: number;
  on_line?: number;
  what?: string;
  lines?: number;
  off?: string;
}

export interface WayStep {
  title: string;
  /** Names and places, each on a line. */
  lines: { text: string; title?: string; log?: string }[];
  text: string;
}

export interface CodeWay {
  /** Lines of source code, each counted once. */
  read: number;
  steps: WayStep[];
}

const SHOWN = 6;
const fileName = (path: string) => path.split("/").pop() ?? path;
const short = (name: string) => name.replace(/^.*\.(?=[^.]+$)/, "");
const nth = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;
const range = (first: number, last: number) => (last > first ? `${first}-${last}` : `${first}`);

function linesOf(reads: Of<"read">[]): number {
  const seen = new Map<string, Set<number>>();
  for (const r of reads) {
    const lines = seen.get(r.path) ?? new Set<number>();
    for (let n = r.first; n <= r.last; n++) lines.add(n);
    seen.set(r.path, lines);
  }
  return [...seen.values()].reduce((sum, s) => sum + s.size, 0);
}

/** The places that were read, without those that are part of another one. */
function places(reads: Of<"read">[]): Of<"read">[] {
  const inOther = (r: Of<"read">, o: Of<"read">) =>
    o !== r && o.path === r.path && o.first <= r.first && r.last <= o.last && (o.last - o.first > r.last - r.first || o.n < r.n);
  return reads.filter((r) => !reads.some((o) => inOther(r, o)));
}

const unique = <T,>(items: T[], key: (x: T) => string) => [...new Map(items.map((x) => [key(x), x])).values()];

function capped(lines: WayStep["lines"]): WayStep["lines"] {
  return lines.length > SHOWN + 1
    ? [...lines.slice(0, SHOWN), { text: `and ${lines.length - SHOWN} more` }]
    : lines;
}

/** Where a pasted log line stands, when a tool showed it before: "/inputs/main.log:18871". */
export function lineIn(steps: Iterable<ToolStep>, before: number, text: string): string {
  const wanted = text.replace(/\s+/g, " ").trim().slice(0, 160);
  if (wanted.length < 8) return "";
  let at = "";
  for (const s of steps) {
    if (s.n >= before || !s.name.startsWith("log_")) continue;
    let file = "";
    for (const line of String(s.result?.preview ?? "").split("\n")) {
      file = /^(\/inputs\/.+):$/.exec(line)?.[1] ?? file;
      const hit = /^ *(\d+)[:-] (.*)$/.exec(line);
      if (hit && file && hit[2].replace(/\s+/g, " ").includes(wanted)) at = `${file}:${hit[1]}`;
    }
  }
  return at;
}

const BY = {
  line: ["From the log", "Code graph: who prints this line?"],
  frame: ["From a stack trace", "Code graph: which function is it?"],
  name: ["From a name", "Code graph: where is it?"],
} as const;
const TO: Record<string, string> = {
  in: "Code graph: who calls it?",
  out: "Code graph: what does it call?",
  callers: "Code graph: who calls it?",
  calls: "Code graph: what does it call?",
};

/** From the log to the code, in a few steps: only what led to code that the agent read. */
export function codeWay(events: CodeStep[], steps: Iterable<ToolStep> = []): CodeWay {
  const of = <W extends CodeStep["what"]>(what: W) => events.filter((e): e is Of<W> => e.what === what);
  const reads = of("read");
  if (!reads.length) return { read: 0, steps: [] };
  const nodes = new Set(reads.map((r) => r.node).filter(Boolean));
  const out: WayStep[] = [];

  // The agent looks a place up, and reads it, or what is close to it.
  const followed = of("followed").filter((f) => f.ids.some((id) => nodes.has(id)));
  const located = of("located").filter(
    (l) =>
      l.ids.some((id) => nodes.has(id)) ||
      followed.some((f) => f.n > l.n && l.places.some((p) => p.name && f.start.includes(p.name))),
  );
  const first = located.find((l) => l.by !== "name") ?? located[0];
  if (first) {
    const same = located.filter((l) => (l.by ?? "line") === (first.by ?? "line"));
    const [from, who] = BY[first.by ?? "line"];
    const at = lineIn(steps, first.n, first.text);
    const others = unique(same, (l) => l.text).length - 1;
    out.push({
      title: from,
      lines: [at ? { text: at.replace(/^\/inputs\/(?:.*\/)?/, ""), title: at, log: at } : { text: first.text }],
      text: [at && `"${first.text}"`, others > 0 && `${nth(others, "more line")} led to code, too.`].filter(Boolean).join(" "),
    });
    const hit = first.places.filter((p) => nodes.has(p.id));
    const shown = hit.length ? hit : first.places.slice(0, 1);
    const all = first.ids.length;
    out.push({
      title: who,
      lines: shown.flatMap((p) => [{ text: short(p.name), title: p.name }, { text: p.place }]),
      text:
        all === 1
          ? "Only this place fits."
          : `${nth(all, "place")} ${all >= 100 ? "or more " : ""}fit. The agent went on with ${shown.length === 1 ? "this one" : `these ${shown.length}`}.`,
    });
  } else {
    const search = [...of("searched")].reverse().find((s) => s.hits > 0 && s.n < reads[reads.length - 1].n);
    if (search)
      out.push({
        title: search.inside ? `Search in ${search.inside}` : "Search in the whole source code",
        lines: [{ text: search.pattern }],
        text: `${nth(search.hits, "line")} in ${nth(search.files, "file")}.`,
      });
  }

  const close = new Set(followed.flatMap((f) => f.ids));
  const start = new Set(first ? first.ids.filter((id) => first.places.some((p) => p.id === id)) : []);
  const reached = unique(
    reads.filter((r) => r.node && close.has(r.node) && !start.has(r.node)),
    (r) => r.node,
  );
  if (reached.length) {
    const ways = new Set(followed.map((f) => TO[f.direction] ?? ""));
    out.push({
      title: (ways.size === 1 && [...ways][0]) || "Code graph: what is connected to it?",
      lines: capped(reached.map((r) => ({ text: short(r.name) || fileName(r.path), title: r.name || r.path }))),
      text: `${nth(close.size, "place")} ${close.size === 1 ? "is" : "are"} close to it. The agent read ${
        reached.length === close.size ? (close.size === 1 ? "it" : "them all") : reached.length === 1 ? "this one" : `these ${reached.length}`
      }.`,
    });
  }

  const opened = places(unique(reads, (r) => `${r.path}:${r.first}-${r.last}`));
  const functions = opened.every((r) => r.name);
  out.push({
    title: "Source code: only these places",
    lines: capped(
      opened.map((r) => ({
        text: `${fileName(r.path)}:${range(r.first, r.last)}`,
        title: `${r.path}:${range(r.first, r.last)}${r.name ? `, ${r.name}` : ""}`,
      })),
    ),
    text: `The agent opened ${nth(opened.length, functions ? "function" : "place")}, not the whole code.`,
  });
  return { read: linesOf(reads), steps: out };
}

export interface CodeBlock {
  /** Text around the code, when there is no path. */
  text: string;
  path: string;
  rows: { n: number; text: string }[];
}

/** What code_read and code_search show, as lines of code with their numbers. */
export function codeBlocks(result: string): CodeBlock[] {
  const out: CodeBlock[] = [];
  let code: CodeBlock | null = null;
  for (const line of result.replace(/^\[tool result #\d+\]\n/, "").split("\n")) {
    const file = /^code:(.+):$/.exec(line);
    const row = code && /^  (\d+): ?(.*)$/.exec(line);
    if (file) out.push((code = { text: "", path: file[1], rows: [] }));
    else if (code && row) code.rows.push({ n: Number(row[1]), text: row[2] });
    else {
      const last = out[out.length - 1];
      if (last && !last.path) last.text += `\n${line}`;
      else out.push({ text: line, path: "", rows: [] });
      code = null;
    }
  }
  return out.filter((b) => b.path || b.text.trim());
}

/** Is the line one of those that the report cites? `refs`: code:<path>:<first>-<last> */
export function cited(refs: string[], path: string, n: number): boolean {
  return refs.some((ref) => {
    const m = /^code:(.+):(\d+)(?:-(\d+))?$/.exec(ref);
    return !!m && m[1] === path && Number(m[2]) <= n && n <= Number(m[3] ?? m[2]);
  });
}
