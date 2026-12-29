// Turns the flat trace (events) into what the conversation shows.
import type { GoodRunFound, TraceEvent } from "./api";
import type { CodeStep, SourceGiven } from "./codeWay";
import { count } from "./format";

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
  /** What a graph or code tool found or read, when the agent has the source code. */
  code?: CodeStep;
  /** When it began. */
  at: string;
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
  /** The turn went on here after someone redirected it. */
  continued: boolean;
}

/** A file that came with a message or an answer; or how many more came than are listed. */
export interface CameWith {
  path?: string;
  size?: number;
  gap?: string;
  more?: number;
  good_run?: boolean;
}

/** A message for the working agent, or Stop: the agent gets it between two of its steps. */
export interface RedirectItem {
  type: "redirect";
  key: string;
  id: string;
  kind: "message" | "stop";
  author: string;
  text: string;
  at: string;
  /** not_needed: a Stop that came when the agent was finished anyway. */
  state: "waiting" | "read" | "not_needed";
  /** The last tool call before the agent read it; 0 when there was none. */
  after: number;
  /** Someone doesn't want to wait for the sub-agents that are at work. */
  dontWait: boolean;
}

export type FeedItem =
  | {
      type: "user";
      key: string;
      author: string;
      text: string;
      at: string;
      files: CameWith[];
      /** The agent works on an earlier turn and reads this after it. */
      waits: boolean;
    }
  | RedirectItem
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
      /** Who stopped the search before this report; "" when nobody did. */
      stoppedBy: string;
      /** What the agent hadn't checked by then. */
      notChecked: string[];
      /** What it left alone because someone asked for that. */
      leftOut: string[];
      at: string;
    }
  /** The turn ended without a report, because someone asked for none in these words. */
  | { type: "no_report"; key: string; by: string; words: string; at: string }
  | { type: "compared"; key: string; found: GoodRunFound; turnId: number | null; at: string }
  | { type: "not_compared"; key: string; path: string; reason: string; at: string }
  | { type: "note"; key: string; text: string; at: string }
  /** Someone ran the investigation again: another run, on a page of its own. */
  | { type: "run"; key: string; id: string; number: number; by: string; model: string; at: string };

export interface PlanItem {
  content: string;
  /** completed, in_progress, pending; or dropped, after someone redirected the agent */
  status: string;
}

/** What the agent does at this moment. */
export interface Run {
  /** The turn at work; null when nothing runs, and while a question is open. */
  turnId: number | null;
  /** The tool call that runs; null while the model thinks. */
  step: { n: number; name: string } | null;
  /** When that step, or the thinking, began. */
  since: string;
  /** When the sub-agent began that the agent waits for. */
  subSince: string | null;
  /** Stop was pressed (waiting), and the agent writes the report now (read). */
  stop: "" | "waiting" | "read";
  cancelling: boolean;
  /** It compared a log with the good run, and hasn't said yet what that shows. */
  comparing: boolean;
}

export interface Feed {
  items: FeedItem[];
  /** The agent's plan as it wrote it last. */
  plan: PlanItem[];
  /** The same for the screen: with what was dropped after someone redirected the agent, and a line
   * between that and what is new. */
  planRows: (PlanItem | { note: string })[];
  run: Run;
  /** What the agent said about the good run last, one for each pair of logs. */
  compared: GoodRunFound[];
  /** How the agent came to the source code it read, in the order of its steps (docs/21). */
  code: CodeStep[];
  /** The source code the agent has now, or why it has none any more. Null: it never had any. */
  source: SourceGiven | null;
  /** It had the source code from its first turn on. Null: that turn hasn't begun. */
  sourceAtStart: boolean | null;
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
  } else if (name === "compare_runs") {
    const place = (v: unknown) => s(v).split("/").pop();
    parts.push(`${place(a.good)} with ${place(a.problem)}`);
    if (a.seconds) parts.push(`· ${s(a.seconds)} s`);
    if (a.only) parts.push(`· only /${s(a.only)}/`);
  } else if (name === "code_read") {
    const where = s(a.where ?? "");
    parts.push(where.startsWith("graph:") ? (where.split(/[./]/).pop() ?? where) : shortPath(where.replace(/^code:/, "")));
  } else if (name === "code_search") {
    parts.push(`"${s(a.pattern)}"`);
    if (a.folder) parts.push(`in ${shortPath(s(a.folder))}`);
  } else if (name === "compare_findings") {
    parts.push(s(a.summary));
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

/** A long path in a row of the feed: its last folder and the file. The open step has all of it. */
export function shortPath(path: string): string {
  const parts = path.split("/");
  const keep = path.endsWith("/") ? 3 : 2;
  return path.length > 48 && parts.length > keep ? `…/${parts.slice(-keep).join("/")}` : path;
}

/** The same for a step: of source code, which function it was. */
export function stepArgs(s: ToolStep): string {
  if (s.code?.what !== "read") return argSummary(s.name, s.args);
  const { path, first, last, name } = s.code;
  return name ? `${shortPath(path)}, ${name}` : `${shortPath(path)}:${first}-${last}`;
}

/** These say nothing about how long the agent has been at its step. */
const BY_PEOPLE = new Set(["redirect", "redirect_state"]);

/** Someone redirected the agent: the plan that it had until then. */
interface Turned {
  old: PlanItem[];
  /** The agent has written its plan since. */
  answered: boolean;
  note: string;
  before: Turned | null;
}

/** The plan with what was done, what the agent dropped, and then what it does now. */
function planRows(plan: PlanItem[], turned: Turned | null): Feed["planRows"] {
  if (!turned) return plan;
  const has = (list: PlanItem[], p: PlanItem) => list.some((x) => x.content === p.content);
  const same = turned.old.every((p) => p.status === "completed" || has(plan, p));
  if (same && plan.every((p) => has(turned.old, p))) return planRows(plan, turned.before); // no change
  const shown = planRows(turned.old, turned.before).filter((r): r is PlanItem => "status" in r);
  const done = shown
    .filter((p) => p.status === "completed")
    .map((p) => plan.find((x) => x.content === p.content) ?? p);
  const dropped = shown
    .filter((p) => p.status !== "completed" && !has(plan, p))
    .map((p) => ({ content: p.content, status: "dropped" }));
  return [...done, ...dropped, { note: turned.note }, ...plan.filter((p) => !has(done, p))];
}

export function buildFeed(events: TraceEvent[]): Feed {
  const items: FeedItem[] = [];
  // What the agent hasn't read yet stands at the end until it has, so the conversation is in the
  // order in which the agent got it.
  let unread: (Extract<FeedItem, { type: "user" }> | RedirectItem)[] = [];
  const unreadOf = new Map<FeedItem, number | null>(); // the turn that such a message is for
  const settle = (which: (item: FeedItem) => boolean) => {
    const read = unread.filter(which);
    unread = unread.filter((x) => !which(x));
    items.push(...read);
  };
  const running = new Map<number, ToolStep>();
  let run: Run = { turnId: null, step: null, since: "", subSince: null, stop: "", cancelling: false, comparing: false };
  const idle = (turnId: number | null) => {
    if (run.turnId === turnId) run = { ...run, turnId: null, stop: "", cancelling: false, comparing: false };
    running.clear();
  };
  let turned: Turned | null = null;
  let turnedIn: number | null = null;
  // The agent's next words are its answer: to a redirect, or to the request that it started with.
  let says: "" | "redirect" | "request" = "";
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
  const compared = new Map<string, GoodRunFound>();
  const code: CodeStep[] = [];
  let source: SourceGiven | null = null;
  let sourceAtStart: boolean | null = null;

  const continued = new Set<number | null>();
  const block = (e: TraceEvent): ActivityBlock => {
    for (let i = items.length - 1; i >= 0; i--) {
      const x = items[i];
      if (x.type === "activity" && x.turnId === e.turn_id && !x.done) return x;
    }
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
      continued: continued.has(e.turn_id),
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
    if (e.turn_id === run.turnId && !BY_PEOPLE.has(e.kind)) run.since = e.created_at;
    switch (e.kind) {
      case "turn_queued":
        if (e.turn_id) turnNumbers.set(e.turn_id, d.number);
        break;
      case "message":
        if (d.role === "user") {
          const said = {
            type: "user" as const,
            key: `m${e.id}`,
            author: d.author,
            text: d.text,
            at: e.created_at,
            files: d.files ?? [],
            waits: false,
          };
          unread.push(said);
          unreadOf.set(said, e.turn_id);
        } else {
          closeBlocks(e.turn_id, e.created_at);
          items.push({ type: "agent", key: `m${e.id}`, text: d.text, at: e.created_at, turn: d.turn });
          flush(e.turn_id);
        }
        break;
      case "redirect":
        unread.push({
          type: "redirect",
          key: `d${e.id}`,
          id: d.id,
          kind: d.kind === "stop" ? "stop" : "message",
          author: d.author,
          text: d.text,
          at: e.created_at,
          state: "waiting",
          after: 0,
          dontWait: false,
        });
        break;
      case "redirect_state": {
        const it = unread.find((x): x is RedirectItem => x.type === "redirect" && x.id === d.id);
        if (!it) break;
        if (d.state === "dont_wait") {
          it.dontWait = true;
        } else if (d.state === "read") {
          it.state = "read";
          it.after = Number(d.after ?? 0);
          // A turn that begins with it has done nothing yet: its block comes after the message.
          const now = items.findIndex((x) => x.type === "activity" && x.turnId === e.turn_id && !x.done);
          const b = items[now];
          if (b?.type === "activity" && !b.rows.length && !b.modelCalls) {
            items.splice(now, 1);
          } else if (b) {
            closeBlocks(e.turn_id, e.created_at);
            continued.add(e.turn_id);
          }
          settle((x) => x === it);
          if (it.kind === "stop") run = { ...run, stop: "read" };
          says = run.stop !== "read" ? "redirect" : ""; // after a Stop it has nothing to tell but the report
          turnedIn = e.turn_id;
          turned = {
            old: plan,
            answered: false,
            before: turned,
            note: it.kind === "stop" ? `Changed when ${it.author} pressed Stop` : `Changed after ${it.author}'s message`,
          };
        } else if (d.state === "not_needed") {
          it.state = "not_needed";
          settle((x) => x === it);
        } else {
          unread = unread.filter((x) => x !== it); // taken back, or a message of the next turn now
        }
        break;
      }
      case "turn_started": {
        settle((x) => unreadOf.get(x) === e.turn_id && x.type === "user");
        if (turnedIn !== e.turn_id) turned = null; // a new turn begins with the plan as it is
        says = "";
        if (run.turnId !== e.turn_id) run = { ...run, turnId: e.turn_id, stop: "", cancelling: false, comparing: false };
        running.clear();
        if (e.turn_id) turnNumbers.set(e.turn_id, d.number);
        const b = block(e);
        b.model = d.model;
        b.turnNumber = d.number;
        break;
      }
      case "request":
        says = "request";
        break;
      case "source": {
        const given = d as SourceGiven;
        if (e.turn_id && turnNumbers.get(e.turn_id) === 1) sourceAtStart = !given.off;
        else {
          const text = given.off
            ? `The agent has no source code any more. ${given.off}.`
            : source && !source.off
              ? `The agent has other source code now: that of code graph v${given.graph}.`
              : `The agent has the source code from now on, that of code graph v${given.graph}.`;
          block(e).rows.push({ kind: "status", text, id: e.id });
        }
        source = given;
        break;
      }
      case "code": {
        const step = steps.get(d.n);
        if (step) step.code = d as CodeStep;
        code.push(d as CodeStep);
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
        const main = !d.agent || d.agent === "main";
        sourceAtStart ??= false;
        const answers = says && main && !!d.text && !!d.tool_calls?.length;
        const toRequest = says === "request";
        // Some models call a tool or two before they say something: a request still gets its answer.
        if (main && (d.text || !toRequest)) says = "";
        if (answers) {
          const answer = {
            type: "agent" as const,
            key: `m${e.id}`,
            text: d.text,
            at: e.created_at,
            turn: (e.turn_id && turnNumbers.get(e.turn_id)) || 0,
          };
          const now = items.findIndex((x) => x.type === "activity" && x.turnId === e.turn_id && !x.done);
          const open = items[now];
          if (toRequest && open?.type === "activity" && !open.modelCalls) {
            items.splice(now, 0, answer); // it has done nothing yet: the turn stays in one block
          } else {
            closeBlocks(e.turn_id, e.created_at);
            if (toRequest) continued.add(e.turn_id);
            items.push(answer);
          }
        }
        const b = block(e);
        b.modelCalls += 1;
        if (toRequest && b.modelCalls >= 3) says = ""; // what it says now is about its work
        b.model = b.model || d.model;
        if (d.text && d.tool_calls?.length && !answers) b.rows.push({ kind: "think", text: d.text, id: e.id });
        totals = d.totals ?? totals;
        break;
      }
      case "tool_call": {
        const step: ToolStep = { n: d.n, name: d.name, args: d.args ?? {}, at: e.created_at };
        const file = /^\/history\/tool-results\/(\d+)\./.exec(String(step.args.file_path ?? step.args.path ?? ""));
        const read = file && steps.get(Number(file[1]));
        if (read) read.opened = true;
        if (d.agent && d.agent !== "main") step.agent = d.agent;
        steps.set(d.n, step);
        running.set(d.n, step);
        block(e).rows.push({ kind: "tool", step });
        break;
      }
      case "tool_result": {
        const step = steps.get(d.n);
        if (step) step.result = d;
        running.delete(d.n);
        if (step?.name === "compare_runs" && !step.agent && !d.error) run = { ...run, comparing: true };
        break;
      }
      case "plan":
        plan = d.todos ?? [];
        if (turned && !turned.answered) {
          // What it ticks off now was done before the message.
          const done = new Set(plan.filter((p) => p.status === "completed").map((p) => p.content));
          const before: Turned = turned;
          const old = before.old.map((p) => (done.has(p.content) ? { ...p, status: "completed" } : p));
          turned = { ...before, old, answered: true };
        }
        break;
      case "question": {
        closeBlocks(e.turn_id, e.created_at);
        idle(e.turn_id);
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
        idle(e.turn_id);
        flush(e.turn_id);
        settle((x) => unreadOf.get(x) === e.turn_id && x.type === "user"); // cancelled before it began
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
          stoppedBy: d.stopped_by ?? "",
          notChecked: d.not_checked ?? [],
          leftOut: d.left_out ?? [],
          at: e.created_at,
        };
        if (same >= 0) items.splice(same, 1);
        block(e).rows.push({ kind: "status", text: `Report v${d.version} made.`, id: e.id });
        // Shown after the turn's reply, so the activity of the turn stays in one block.
        pending.set(e.turn_id, item);
        break;
      }
      case "no_report":
        // Shown after the reply, like a report.
        pending.set(e.turn_id, { type: "no_report", key: `n${e.id}`, by: d.by, words: d.words, at: e.created_at });
        break;
      case "cancel_requested":
        items.push({ type: "note", key: `c${e.id}`, text: `${d.by} pressed Cancel.`, at: e.created_at });
        if (run.turnId !== null) run = { ...run, cancelling: true };
        break;
      case "good_run": {
        run = { ...run, comparing: false };
        closeBlocks(e.turn_id, e.created_at);
        continued.add(e.turn_id);
        if (d.skipped) {
          const { path, reason } = d.skipped as { path: string; reason: string };
          for (const [key, c] of compared) if (c.good.path === path) compared.delete(key);
          items.push({ type: "not_compared", key: `g${e.id}`, path, reason, at: e.created_at });
          break;
        }
        const found = d as unknown as GoodRunFound;
        const pair = `${found.good.path} ${found.problem.path}`;
        // The agent corrected itself: the turn shows only what it said last.
        const same = items.findIndex((x) => x.type === "compared" && x.turnId === e.turn_id && x.found === compared.get(pair));
        if (same >= 0) items.splice(same, 1);
        compared.delete(pair);
        compared.set(pair, found);
        items.push({ type: "compared", key: `g${e.id}`, found, turnId: e.turn_id, at: e.created_at });
        break;
      }
      case "good_run_marked": {
        const names = (d.files as string[]).slice(0, 3).map((p) => p.split("/").pop()).join(", ");
        const which = d.count > 3 ? count(d.count, "file") : names;
        const text = d.good_run
          ? `${d.by} marked ${which} as a good run. LUMINA uses ${d.count === 1 ? "it" : "them"} from the next message on.`
          : `${d.by} took the good run mark away from ${which}.`;
        items.push({ type: "note", key: `g${e.id}`, text, at: e.created_at });
        break;
      }
      case "agent_changed":
        items.push({
          type: "note",
          key: `a${e.id}`,
          text: `${d.by} added a fault tree (FTA): the investigation is RCA + FTA from now on.`,
          at: e.created_at,
        });
        break;
      case "run_started":
        items.push({
          type: "run",
          key: `n${e.id}`,
          id: d.id,
          number: d.number,
          by: d.by,
          model: d.model,
          at: e.created_at,
        });
        break;
      case "run_used":
        items.push({
          type: "note",
          key: `n${e.id}`,
          text: `${d.by} chose the report of this run: the lists and the dashboard show its root cause.`,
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
  for (const x of unread) if (x.type === "user") x.waits = run.turnId !== null;
  items.push(...unread);
  if (run.turnId !== null) {
    // The step that began first, and the sub-agent that the main agent waits for.
    const now = [...running.values()];
    const own = now.filter((s) => s.name !== "task" || s.agent);
    const step = own[0] ?? null;
    if (!run.stop && unread.some((x) => x.type === "redirect" && x.kind === "stop")) run = { ...run, stop: "waiting" };
    run = {
      ...run,
      step: step && { n: step.n, name: step.name },
      since: step?.at ?? run.since,
      subSince: now.find((s) => s.name === "task" && !s.agent)?.at ?? null,
    };
  }
  return { items, plan, planRows: planRows(plan, turned), run, compared: [...compared.values()], code, source, sourceAtStart, totals };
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
