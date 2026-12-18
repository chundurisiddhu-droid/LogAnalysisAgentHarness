// Turns the flat trace (events) into what the conversation shows.
import type { TraceEvent } from "./api";

export interface ToolStep {
  n: number;
  name: string;
  args: Record<string, unknown>;
  result?: TraceEvent["data"];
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
  )[];
  modelCalls: number;
  done: boolean;
}

export type FeedItem =
  | { type: "user"; key: string; author: string; text: string; at: string }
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
  } else {
    const txt = Object.entries(a)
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
          items.push({ type: "user", key: `m${e.id}`, author: d.author, text: d.text, at: e.created_at });
        } else {
          closeBlocks(e.turn_id, e.created_at);
          items.push({ type: "agent", key: `m${e.id}`, text: d.text, at: e.created_at, turn: d.turn });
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
        block(e).rows.push({ kind: "status", text: d.text, id: e.id });
        break;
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
      case "cancel_requested":
        items.push({ type: "note", key: `c${e.id}`, text: `${d.by} pressed Cancel.`, at: e.created_at });
        break;
    }
  }
  return { items, plan, totals };
}
