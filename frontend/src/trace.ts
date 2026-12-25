// Turns the flat trace (events) into what the conversation shows.
import type { TraceEvent } from "./api";

/** What the decision model said about a tool result. */
export interface Check {
  answer: "relevant" | "nothing" | "unsure" | "failed";
  reason: string;
  noticed: string;
  hidden: boolean;
  mode: string;
  model: string;
  ms: number;
}

export interface ToolStep {
  n: number;
  name: string;
  args: Record<string, unknown>;
  result?: TraceEvent["data"] & { check?: Check };
  /** The agent opened this result later (it matters when the result was hidden). */
  opened?: boolean;
  /** A sub-agent's call: its name (the main agent's calls have none). */
  agent?: string;
}

export interface Compaction {
  number: number;
  kind: string;
  before: number;
  after: number;
  soft: number;
  notes_added: string[];
  calls_used: number;
  grace: number;
  file: string;
}

export interface ActivityBlock {
  type: "activity";
  key: string;
  turnId: number | null;
  turnNumber: number;
  model: string;
  started: string;
  ended?: string;
  /** In order: tool steps, the model's own words between tool calls, status lines. */
  rows: (
    | { kind: "tool"; step: ToolStep }
    | { kind: "think"; text: string; id: number }
    | { kind: "status"; text: string; id: number }
    | { kind: "compaction"; data: Compaction; id: number }
  )[];
  modelCalls: number;
  done: boolean;
}

/** A file that came with a message or an answer; or how many more came than are listed. */
export interface CameWith {
  path?: string;
  size?: number;
  gap?: string;
  more?: number;
}

export type FeedItem =
  | { type: "user"; key: string; author: string; text: string; at: string; files: CameWith[] }
  | { type: "agent"; key: string; text: string; at: string; turn: number }
  | ActivityBlock
  | {
      type: "question";
      key: string;
      id: string;
      questions: { text: string; why?: string; options?: string[]; assumption?: string }[];
      at: string;
      answer?: TraceEvent["data"];
    }
  | { type: "end"; key: string; status: string; error: string; at: string; turn: number }
  | {
      type: "report";
      key: string;
      version: number;
      label: "confirmed" | "hypothesis";
      rootCause: string;
      summary: string;
      replaced: boolean;
      at: string;
    }
  | { type: "note"; key: string; text: string; at: string };

export interface Feed {
  items: FeedItem[];
  plan: { content: string; status: string }[];
  totals: { cost: number; cost_missing: boolean; input_tokens: number; output_tokens: number } | null;
}

/** Arguments of a tool call in a few words, for the activity list. */
export function argSummary(name: string, args: Record<string, unknown>): string {
  const a = args as Record<string, unknown>;
  const s = (v: unknown) => (typeof v === "string" ? v : JSON.stringify(v));
  const parts: string[] = [];
  if (name === "log_search") {
    parts.push(`/${s(a.pattern)}/`);
    if (a.files) parts.push(`in ${s(a.files)}`);
    if (a.start || a.end) parts.push(`${s(a.start ?? "…")}–${s(a.end ?? "…")}`);
    if (a.min_level) parts.push(`≥${s(a.min_level)}`);
  } else if (name === "log_slice") {
    parts.push(`${s(a.start)}–${s(a.end)}`);
    if (a.files) parts.push(`in ${s(a.files)}`);
  } else if (name === "log_lines") {
    parts.push(`${s(a.file)}:${s(a.first_line)}–${s(a.last_line)}`);
  } else if (["read_file", "write_file", "edit_file"].includes(name)) {
    parts.push(s(a.file_path ?? a.path));
  } else if (name === "write_todos") {
    parts.push(`${Array.isArray(a.todos) ? a.todos.length : 0} steps`);
  } else if (name === "ask_user") {
    parts.push(`${Array.isArray(a.questions) ? a.questions.length : 0} question(s)`);
  } else if (name === "task") {
    parts.push(`${s(a.subagent_type)}: ${s(a.description)}`);
  } else if (name === "run_python") {
    parts.push(s(a.script));
    if (Array.isArray(a.arguments) && a.arguments.length) parts.push(a.arguments.map(s).join(" "));
  } else if (name === "graph_explore") {
    const list = (v: unknown) => (Array.isArray(v) ? v.map(s).join(", ") : s(v));
    parts.push(list(a.find));
    if (Array.isArray(a.to) && a.to.length) parts.push(`to ${list(a.to)}`);
    if (a.follow) parts.push(`· ${s(a.follow)}${a.steps ? `, ${s(a.steps)} steps` : ""}`);
  } else if (name === "compact_context") {
    parts.push(s(a.handoff));
  } else {
    const txt = Object.entries(a)
      .filter(([k]) => k !== "looking_for") // shown when the row is open
      .map(([k, v]) => `${k}=${s(v)}`)
      .join(" ");
    parts.push(txt);
  }
  const out = parts.join(" ");
  return out.length > 140 ? out.slice(0, 140) + "…" : out;
}

export function buildFeed(events: TraceEvent[]): Feed {
  const items: FeedItem[] = [];
  const steps = new Map<number, ToolStep>();
  const questions = new Map<string, Extract<FeedItem, { type: "question" }>>();
  const turnNumbers = new Map<number, number>();
  const pending = new Map<number | null, FeedItem>();
  const flush = (turnId: number | null) => {
    const item = pending.get(turnId);
    if (item) {
      items.push(item);
      pending.delete(turnId);
    }
  };
  let plan: Feed["plan"] = [];
  let totals: Feed["totals"] = null;

  const block = (e: TraceEvent): ActivityBlock => {
    const last = items[items.length - 1];
    if (last && last.type === "activity" && last.turnId === e.turn_id && !last.done) return last;
    const b: ActivityBlock = {
      type: "activity",
      key: `a${e.id}`,
      turnId: e.turn_id,
      turnNumber: (e.turn_id && turnNumbers.get(e.turn_id)) || 0,
      model: "",
      started: e.created_at,
      rows: [],
      modelCalls: 0,
      done: false,
    };
    items.push(b);
    return b;
  };
  const closeBlocks = (turnId: number | null, at: string) => {
    for (const it of items) {
      if (it.type === "activity" && it.turnId === turnId && !it.done) {
        it.done = true;
        it.ended = at;
      }
    }
  };

  for (const e of events) {
    const d = e.data;
    switch (e.kind) {
      case "turn_queued":
        if (e.turn_id) turnNumbers.set(e.turn_id, d.number);
        break;
      case "message":
        if (d.role === "user") {
          items.push({
            type: "user",
            key: `m${e.id}`,
            author: d.author,
            text: d.text,
            at: e.created_at,
            files: d.files ?? [],
          });
        } else {
          closeBlocks(e.turn_id, e.created_at);
          items.push({ type: "agent", key: `m${e.id}`, text: d.text, at: e.created_at, turn: d.turn });
          flush(e.turn_id);
        }
        break;
      case "turn_started": {
        if (e.turn_id) turnNumbers.set(e.turn_id, d.number);
        const b = block(e);
        b.model = d.model;
        b.turnNumber = d.number;
        break;
      }
      case "status":
      case "files_added":
        block(e).rows.push({ kind: "status", text: d.text, id: e.id });
        break;
      case "skill": {
        const name = String(d.path ?? "").split("/").slice(-2, -1)[0] ?? "";
        const who = d.agent && d.agent !== "main" ? ` (${d.agent})` : "";
        block(e).rows.push({ kind: "status", text: `Opened the skill ${name}${who}`, id: e.id });
        break;
      }
      case "compaction_due":
        block(e).rows.push({
          kind: "status",
          text: `Context at ${kTokens(d.tokens)} tokens, over the soft limit of ${kTokens(d.soft)}: the agent saves its notes, then compacts.`,
          id: e.id,
        });
        break;
      case "compaction":
        block(e).rows.push({ kind: "compaction", data: d as Compaction, id: e.id });
        break;
      case "model_call_failed": {
        const who = d.agent && d.agent !== "main" ? ` (${d.agent})` : "";
        const code = d.status ? `, HTTP ${d.status}` : "";
        const after = `${(Number(d.ms ?? 0) / 1000).toFixed(1)} s`;
        block(e).rows.push({ kind: "status", text: `Model call failed after ${after}${code}${who}: ${d.error}`, id: e.id });
        break;
      }
      case "model_call": {
        const b = block(e);
        b.modelCalls += 1;
        b.model = b.model || d.model;
        if (d.text && d.tool_calls?.length) b.rows.push({ kind: "think", text: d.text, id: e.id });
        totals = d.totals ?? totals;
        break;
      }
      case "tool_call": {
        const step: ToolStep = { n: d.n, name: d.name, args: d.args ?? {} };
        const file = /^\/history\/tool-results\/(\d+)\./.exec(String(step.args.file_path ?? step.args.path ?? ""));
        const read = file && steps.get(Number(file[1]));
        if (read) read.opened = true;
        if (d.agent && d.agent !== "main") step.agent = d.agent;
        steps.set(d.n, step);
        block(e).rows.push({ kind: "tool", step });
        break;
      }
      case "tool_result": {
        const step = steps.get(d.n);
        if (step) step.result = d;
        break;
      }
      case "plan":
        plan = d.todos ?? [];
        break;
      case "question": {
        closeBlocks(e.turn_id, e.created_at);
        const q = {
          type: "question" as const,
          key: `q${e.id}`,
          id: d.id,
          questions: d.questions ?? [],
          at: e.created_at,
        };
        questions.set(d.id, q);
        items.push(q);
        break;
      }
      case "answer": {
        const q = questions.get(d.id);
        if (q) q.answer = d;
        break;
      }
      case "turn_finished":
        closeBlocks(e.turn_id, e.created_at);
        flush(e.turn_id);
        if (d.status === "failed" || d.status === "cancelled") {
          items.push({
            type: "end",
            key: `e${e.id}`,
            status: d.status,
            error: d.error,
            at: e.created_at,
            turn: d.number,
          });
        }
        break;
      case "report": {
        // A second submit in the same turn replaces that turn's version: show it once.
        const same = items.findIndex((x) => x.type === "report" && x.version === d.version);
        const item: FeedItem = {
          type: "report",
          key: `r${e.id}`,
          version: d.version,
          label: d.label,
          rootCause: d.root_cause,
          summary: d.summary,
          replaced: !!d.replaced,
          at: e.created_at,
        };
        if (same >= 0) items.splice(same, 1);
        block(e).rows.push({ kind: "status", text: `Report v${d.version} made.`, id: e.id });
        // Shown after the turn's reply, so the activity of the turn stays in one block.
        pending.set(e.turn_id, item);
        break;
      }
      case "cancel_requested":
        items.push({ type: "note", key: `c${e.id}`, text: `${d.by} pressed Cancel.`, at: e.created_at });
        break;
      case "agent_changed":
        items.push({
          type: "note",
          key: `a${e.id}`,
          text: `${d.by} added a fault tree (FTA): the investigation is RCA + FTA from now on.`,
          at: e.created_at,
        });
        break;
      case "files_deleted":
        items.push({
          type: "note",
          key: `x${e.id}`,
          text: `${d.by} deleted the log files of this investigation.`,
          at: e.created_at,
        });
        break;
    }
  }
  for (const item of pending.values()) items.push(item); // a turn still running
  return { items, plan, totals };
}

/** The chip of a result that the decision model hid or would hide; null for the others. */
export function checkChip(step: ToolStep): string | null {
  const c = step.result?.check;
  if (!c || c.answer !== "nothing") return null;
  if (!c.hidden) return "would be hidden";
  return step.opened ? "hidden, opened later" : "hidden";
}

/** What the decision model said, in one sentence for the open row. */
export function checkText(c: Check): string {
  const said = {
    relevant: "found something relevant",
    nothing: "found nothing relevant",
    unsure: "wasn't sure, so the agent got the result",
    failed: "failed, so the agent got the result",
  }[c.answer];
  const got =
    c.answer === "nothing" ? (c.hidden ? "; the agent got a short note instead" : "; the agent still got the result") : "";
  const noticed = c.noticed ? ` Also noticed: ${c.noticed}` : "";
  return `Decision model (${c.model}) ${said}${got}. ${c.reason}${noticed}`.trim();
}

/** 251,400 -> "251k". */
export function kTokens(n: number | undefined): string {
  const v = Number(n ?? 0);
  return v >= 10_000 ? `${Math.round(v / 1000)}k` : v.toLocaleString();
}

/** "Compacted #2 (hard) at 251k → 58k tokens; notes added: findings.md; 3 of 5 calls used". */
export function compactionText(c: Compaction): string {
  const kind = c.kind === "agent" ? "" : ` (${c.kind})`;
  const notes = c.notes_added?.length
    ? `; notes added: ${c.notes_added.map((p) => p.split("/").pop()).join(", ")}`
    : "";
  const calls = c.kind === "turn start" ? "" : `; ${c.calls_used} of ${c.grace} calls used`;
  return `Compacted #${c.number}${kind} at ${kTokens(c.before)} → ${kTokens(c.after)} tokens${notes}${calls}`;
}
