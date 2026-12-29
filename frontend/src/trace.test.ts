import { describe, expect, it } from "vitest";
import type { TraceEvent } from "./api";
import { argSummary, buildFeed, compactionText, type Compaction } from "./trace";

let id = 0;
const ev = (kind: string, data: Record<string, unknown>, turn_id: number | null = 1): TraceEvent => ({
  id: ++id,
  turn_id,
  kind,
  data,
  created_at: `2026-12-18T10:00:${String(id).padStart(2, "0")}Z`,
});

describe("buildFeed", () => {
  it("groups a turn's tool calls into one activity block and closes it at the reply", () => {
    const totals = { cost: 0.01, cost_missing: false, input_tokens: 1200, output_tokens: 80 };
    const feed = buildFeed([
      ev("turn_queued", { number: 1, kind: "start", by: "Bench tester", model: "gpt-a" }),
      ev("turn_started", { number: 1, model: "gpt-a", kind: "start" }),
      ev("status", { text: "Indexing the logs…" }),
      ev("model_call", { model: "gpt-a", text: "Looking at the errors first.", tool_calls: ["error_groups"], totals }),
      ev("tool_call", { n: 1, name: "error_groups", args: { min_level: "E" } }),
      ev("tool_result", { n: 1, name: "error_groups", ms: 12, tokens: 300, preview: "3 groups" }),
      ev("plan", { n: 2, todos: [{ content: "Read logs", status: "completed" }] }),
      ev("message", { role: "agent", author: "LUMINA", text: "Found it.", turn: 1 }),
      ev("turn_finished", { number: 1, status: "done", error: "" }),
      ev("message", { role: "user", author: "Integrator", text: "Why?", turn: 2 }, 2),
      ev("turn_finished", { number: 2, status: "failed", error: "Proxy timed out" }, 2),
    ]);
    const kinds = feed.items.map((x) => x.type);
    expect(kinds).toEqual(["activity", "agent", "user", "end"]);
    const block = feed.items[0];
    if (block.type !== "activity") throw new Error("expected activity");
    expect(block.done).toBe(true);
    expect(block.turnNumber).toBe(1);
    expect(block.modelCalls).toBe(1);
    expect(block.rows.map((r) => r.kind)).toEqual(["status", "think", "tool"]);
    const tool = block.rows[2];
    expect(tool.kind === "tool" && tool.step.result?.preview).toBe("3 groups");
    expect(feed.plan).toEqual([{ content: "Read logs", status: "completed" }]);
    expect(feed.totals).toEqual(totals);
    const end = feed.items[3];
    expect(end.type === "end" && end.error).toBe("Proxy timed out");
  });

  it("attaches the answer to its question", () => {
    const feed = buildFeed([
      ev("question", { id: "q1", questions: [{ text: "Which build?" }] }),
      ev("answer", { id: "q1", by: "Bench tester", skipped: false, answers: [{ choices: ["B12"], text: "" }] }),
    ]);
    const q = feed.items[0];
    expect(q.type).toBe("question");
    expect(q.type === "question" && q.answer?.by).toBe("Bench tester");
  });
});

describe("report events", () => {
  it("shows the report card after the turn's reply, once per version", () => {
    const feed = buildFeed([
      ev("turn_started", { number: 1, model: "m", kind: "start" }, 7),
      ev("tool_call", { n: 1, name: "submit_report", args: {} }, 7),
      ev("report", { version: 1, label: "hypothesis", root_cause: "a", summary: "s", replaced: false }, 7),
      ev("tool_call", { n: 2, name: "submit_report", args: {} }, 7),
      ev("report", { version: 1, label: "confirmed", root_cause: "b", summary: "s", replaced: true }, 7),
      ev("message", { role: "agent", author: "LUMINA", text: "Done.", turn: 1 }, 7),
      ev("turn_finished", { number: 1, status: "done", error: "" }, 7),
    ]);
    expect(feed.items.map((x) => x.type)).toEqual(["activity", "agent", "report"]);
    const r = feed.items[2];
    expect(r.type === "report" && r.label).toBe("confirmed");
  });
});

describe("argSummary", () => {
  it("says what a log tool looked at", () => {
    expect(argSummary("log_search", { pattern: "FATAL", files: "a.log", min_level: "E" })).toBe(
      "/FATAL/ in a.log ≥E",
    );
    expect(argSummary("log_lines", { file: "a.log", first_line: 10, last_line: 20 })).toBe("a.log:10–20");
    expect(argSummary("graph_explore", { find: ["wake", "on wake"], follow: "calls", steps: 2 })).toBe(
      "wake, on wake · calls, 2 steps",
    );
    expect(argSummary("graph_explore", { find: ["rx"], to: ["onWake"] })).toBe("rx to onWake");
    expect(argSummary("write_file", { file_path: "/notes/x.md" })).toBe("/notes/x.md");
    expect(argSummary("other", { q: "x".repeat(200) }).length).toBe(141);
  });
});

describe("phase 6: sub-agents, skills and compaction", () => {
  it("names a sub-agent's calls, the skills opened and each compaction", () => {
    const c: Compaction = {
      number: 1,
      kind: "hard",
      before: 251_400,
      after: 58_200,
      soft: 250_000,
      notes_added: ["/notes/findings.md"],
      calls_used: 3,
      grace: 5,
      file: "/history/compaction-1.md",
    };
    const feed = buildFeed([
      ev("turn_started", { number: 1, model: "m", kind: "start" }, 9),
      ev("tool_call", { n: 1, name: "task", args: { subagent_type: "log-deep-dive", description: "Read the uplink log" } }, 9),
      ev("tool_call", { n: 2, name: "log_search", args: { pattern: "FATAL" }, agent: "log-deep-dive" }, 9),
      ev("skill", { path: "/skills/project/uplink-sessions/SKILL.md", agent: "log-deep-dive" }, 9),
      ev("compaction_due", { tokens: 252_000, soft: 250_000 }, 9),
      ev("compaction", c as unknown as Record<string, unknown>, 9),
    ]);
    const block = feed.items[0];
    expect(block.type).toBe("activity");
    if (block.type !== "activity") return;
    const steps = block.rows.filter((r) => r.kind === "tool");
    expect(steps.map((r) => r.kind === "tool" && r.step.agent)).toEqual([undefined, "log-deep-dive"]);
    const texts = block.rows.filter((r) => r.kind === "status").map((r) => r.kind === "status" && r.text);
    expect(texts[0]).toBe("Opened the skill uplink-sessions (log-deep-dive)");
    expect(texts[1]).toContain("over the soft limit of 250k");
    expect(block.rows.at(-1)?.kind).toBe("compaction");
    expect(compactionText(c)).toBe(
      "Compacted #1 (hard) at 251k → 58k tokens; notes added: findings.md; 3 of 5 calls used",
    );
    expect(compactionText({ ...c, kind: "turn start", notes_added: [] })).toBe(
      "Compacted #1 (turn start) at 251k → 58k tokens",
    );
  });

  it("says what a sub-agent, a script and a compaction were asked", () => {
    expect(argSummary("task", { subagent_type: "reviewer", description: "Check the findings" })).toBe(
      "reviewer: Check the findings",
    );
    expect(argSummary("run_python", { script: "/scripts/session/count.py", arguments: ["a.log", "--top", 5] })).toBe(
      "/scripts/session/count.py a.log --top 5",
    );
    expect(argSummary("compact_context", { handoff: "Next: read the CAN trace" })).toBe(
      "Next: read the CAN trace",
    );
  });
});

describe("a model call that failed", () => {
  it("shows in the activity, with the time, the HTTP status and the sub-agent", () => {
    const feed = buildFeed([
      ev("turn_started", { number: 1, model: "m", kind: "start" }, 11),
      ev("model_call_failed", { agent: "main", model: "m", ms: 1630, status: null, error: "OpenAIConnectionError: Connection error." }, 11),
      ev("model_call_failed", { agent: "reviewer", model: "m", ms: 200, status: 429, error: "RateLimitError: slow down" }, 11),
      ev("turn_finished", { number: 1, status: "failed", error: "OpenAIConnectionError: Connection error." }, 11),
    ]);
    const block = feed.items[0];
    if (block.type !== "activity") throw new Error("expected activity");
    expect(block.rows.map((r) => r.kind === "status" && r.text)).toEqual([
      "Model call failed after 1.6 s: OpenAIConnectionError: Connection error.",
      "Model call failed after 0.2 s, HTTP 429 (reviewer): RateLimitError: slow down",
    ]);
    expect(block.modelCalls).toBe(0);
  });
});

describe("redirecting the agent while it works", () => {
  const start = () => [
    ev("turn_queued", { number: 1, kind: "start", by: "Ana", model: "m" }, 5),
    ev("turn_started", { number: 1, model: "m", kind: "start" }, 5),
    ev("plan", { n: 1, todos: [
      { content: "List the inputs", status: "completed" },
      { content: "Search the Bluetooth logs", status: "in_progress" },
      { content: "Write the report", status: "pending" },
    ] }, 5),
    ev("tool_call", { n: 2, name: "log_search", args: { pattern: "sco" } }, 5),
  ];
  const says = (over: object = {}) =>
    ev("redirect", { id: "r1", kind: "message", author: "Ana", text: "Look at audio", turn: 1, ...over }, 5);
  const state = (what: string, over: object = {}) =>
    ev("redirect_state", { id: "r1", kind: "message", state: what, ...over }, 5);
  const types = (events: TraceEvent[]) => buildFeed(events).items.map((x) => x.type);

  it("keeps a message at the end until the agent has read it, and goes on in a new block", () => {
    const events = [...start(), says(), ev("tool_call", { n: 3, name: "log_lines", args: {} }, 5)];
    let feed = buildFeed(events);
    expect(feed.items.map((x) => x.type)).toEqual(["activity", "redirect"]);
    expect(feed.items[1]).toMatchObject({ state: "waiting", author: "Ana", text: "Look at audio" });
    expect(feed.run).toMatchObject({ turnId: 5, step: { n: 2, name: "log_search" }, since: events[3].created_at, stop: "" });
    events.push(
      ev("tool_result", { n: 2, name: "log_search" }, 5),
      ev("tool_result", { n: 3, name: "log_lines" }, 5),
      state("read", { after: 3 }),
      ev("model_call", { model: "m", agent: "main", text: "I look at audio now.", tool_calls: ["log_search"] }, 5),
      ev("tool_call", { n: 4, name: "log_search", args: {} }, 5),
      ev("model_call", { model: "m", agent: "main", text: "Next.", tool_calls: ["log_search"] }, 5),
    );
    feed = buildFeed(events);
    expect(feed.items.map((x) => x.type)).toEqual(["activity", "redirect", "agent", "activity"]);
    expect(feed.items[1]).toMatchObject({ state: "read", after: 3 });
    expect(feed.items[2]).toMatchObject({ text: "I look at audio now.", turn: 1 });
    const [before, , , now] = feed.items;
    expect(before.type === "activity" && [before.done, before.continued, before.rows.length]).toEqual([true, false, 2]);
    // Only the first words after the message are the answer to it.
    expect(now.type === "activity" && [now.done, now.continued, now.rows.map((r) => r.kind)]).toEqual([
      false, true, ["tool", "think"],
    ]);
  });

  it("shows what was dropped from the plan and what is new, and nothing while it is the same", () => {
    const events = [...start(), says(), state("read", { after: 2 })];
    expect(buildFeed(events).planRows).toHaveLength(3);
    const plan = (...todos: [string, string][]) =>
      ev("plan", { n: 5, todos: todos.map(([content, status]) => ({ content, status })) }, 5);
    events.push(plan(["List the inputs", "completed"], ["Search the audio logs", "in_progress"], ["Write the report", "pending"]));
    const flat = (e: TraceEvent[]) =>
      buildFeed(e).planRows.map((r) => ("note" in r ? r.note : `${r.status} ${r.content}`));
    expect(flat(events)).toEqual([
      "completed List the inputs",
      "dropped Search the Bluetooth logs",
      "Changed after Ana's message",
      "in_progress Search the audio logs",
      "pending Write the report",
    ]);
    // What the agent ticks off with its first plan after the message was done before it.
    const late = [...events.slice(0, -1), plan(["List the inputs", "completed"], ["Search the Bluetooth logs", "completed"], ["Search the audio logs", "pending"])];
    expect(flat(late)).toEqual([
      "completed List the inputs",
      "completed Search the Bluetooth logs",
      "dropped Write the report",
      "Changed after Ana's message",
      "pending Search the audio logs",
    ]);
    // Later ones stay where they are.
    late.push(plan(["List the inputs", "completed"], ["Search the Bluetooth logs", "completed"], ["Search the audio logs", "completed"]));
    expect(flat(late).slice(-2)).toEqual(["Changed after Ana's message", "completed Search the audio logs"]);
    events.push(
      ev("redirect", { id: "r2", kind: "stop", author: "Ana", text: "", turn: 1 }, 5),
      ev("redirect_state", { id: "r2", kind: "stop", state: "read", after: 6 }, 5),
    );
    // Stop alone changes nothing yet; then the agent writes its new plan.
    expect(flat(events)).toContain("Changed after Ana's message");
    events.push(plan(["Write the report with what is there", "in_progress"]));
    expect(flat(events)).toEqual([
      "completed List the inputs",
      "dropped Search the Bluetooth logs",
      "dropped Search the audio logs",
      "dropped Write the report",
      "Changed when Ana pressed Stop",
      "in_progress Write the report with what is there",
    ]);
    // The next turn begins with the plan as it is.
    events.push(ev("turn_finished", { number: 1, status: "done" }, 5), ev("turn_started", { number: 2, model: "m" }, 6));
    expect(flat(events)).toEqual(["in_progress Write the report with what is there"]);
  });

  describe("a request with the start", () => {
    const call = (text: string, ...tools: string[]) =>
      ev("model_call", { model: "m", agent: "main", text, tool_calls: tools }, 5);
    const begin = () => [
      ev("turn_started", { number: 1, model: "m", kind: "start" }, 5),
      ev("status", { text: "Indexed 300 lines." }, 5),
      ev("request", { by: "Ana" }, 5),
    ];

    it("gets the agent's first words as an answer, before its work", () => {
      const feed = buildFeed([...begin(), call("I leave the graph alone.", "log_search"), call("Next.", "log_search")]);
      expect(feed.items.map((x) => x.type)).toEqual(["agent", "activity"]);
      expect(feed.items[0]).toMatchObject({ text: "I leave the graph alone.", turn: 1 });
      const work = feed.items[1];
      expect(work.type === "activity" && [work.continued, work.modelCalls, work.rows.map((r) => r.kind)]).toEqual([
        false, 2, ["status", "think"],
      ]);
    });

    it("waits for a model that calls a tool first, but not for long", () => {
      const late = buildFeed([...begin(), call("", "log_search"), call("I leave the graph alone.", "log_search")]);
      expect(late.items.map((x) => x.type)).toEqual(["activity", "agent", "activity"]);
      expect(late.items[2]).toMatchObject({ continued: true });
      const never = buildFeed([...begin(), call("", "a"), call("", "b"), call("", "c"), call("Now the audio logs.", "d")]);
      expect(never.items.map((x) => x.type)).toEqual(["activity"]);
    });

    it("can be for no report: that stands after the reply, until there is one", () => {
      const events = [
        ...begin(),
        call("I give no report.", "log_search"),
        ev("no_report", { by: "Ana", words: "just analyse it" }, 5),
        ev("message", { role: "agent", author: "LUMINA", text: "The analysis.", turn: 1 }, 5),
        ev("turn_finished", { number: 1, status: "done" }, 5),
      ];
      const feed = buildFeed(events);
      expect(feed.items.map((x) => x.type)).toEqual(["agent", "activity", "agent", "no_report"]);
      expect(feed.items[3]).toMatchObject({ by: "Ana", words: "just analyse it" });
      // Someone pressed Stop and write report after that: the report counts.
      const report = ev("report", { version: 1, label: "hypothesis", root_cause: "a", summary: "s", left_out: ["The graph"] }, 5);
      const both = buildFeed([...events.slice(0, 5), report, ...events.slice(5)]);
      expect(both.items.map((x) => x.type)).toEqual(["agent", "activity", "agent", "report"]);
      expect(both.items[3]).toMatchObject({ leftOut: ["The graph"], notChecked: [] });
    });
  });

  it("follows a Stop from waiting to the report, with what was not checked", () => {
    const events = [...start(), says({ kind: "stop", text: "" })];
    expect(buildFeed(events).run.stop).toBe("waiting");
    events.push(ev("tool_result", { n: 2, name: "log_search" }, 5), state("read", { kind: "stop", after: 2 }));
    expect(buildFeed(events).run).toMatchObject({ stop: "read", step: null });
    events.push(
      ev("model_call", { model: "m", agent: "main", text: "I write it.", tool_calls: ["submit_report"] }, 5),
      ev("report", { version: 1, label: "hypothesis", root_cause: "a", summary: "s", stopped_by: "Ana", not_checked: ["The audio logs"] }, 5),
      ev("message", { role: "agent", author: "LUMINA", text: "Report v1 is ready.", turn: 1 }, 5),
      ev("turn_finished", { number: 1, status: "done" }, 5),
    );
    const feed = buildFeed(events);
    expect(feed.items.map((x) => x.type)).toEqual(["activity", "redirect", "activity", "agent", "report"]);
    expect(feed.items.at(-1)).toMatchObject({ stoppedBy: "Ana", notChecked: ["The audio logs"] });
    expect(feed.run).toMatchObject({ turnId: null, stop: "" });
  });

  it("takes away what was taken back or became the next turn, and keeps what nobody read", () => {
    expect(types([...start(), says(), state("taken_back", { by: "Ana" })])).toEqual(["activity"]);
    const next = [
      ...start(),
      says(),
      ev("message", { role: "user", author: "Ana", text: "Look at audio", turn: 2 }, 6),
      ev("turn_queued", { number: 2, kind: "message", by: "Ana", model: "m" }, 6),
      state("next_turn", { turn: 2 }),
      ev("message", { role: "agent", author: "LUMINA", text: "Done.", turn: 1 }, 5),
      ev("turn_finished", { number: 1, status: "done" }, 5),
    ];
    expect(types(next)).toEqual(["activity", "agent", "user"]);
    const failed = buildFeed([...start(), says(), ev("turn_finished", { number: 1, status: "failed", error: "x" }, 5)]);
    expect(failed.items.map((x) => x.type)).toEqual(["activity", "end", "redirect"]);
    expect(failed.items[2]).toMatchObject({ state: "waiting" });
    expect(failed.run.turnId).toBeNull();
    // The next turn reads it before it does anything: nothing stands before it, and nothing is "continued".
    const again = buildFeed([
      ...start(),
      says(),
      ev("turn_finished", { number: 1, status: "failed", error: "x" }, 5),
      ev("turn_started", { number: 2, model: "m", kind: "retry" }, 6),
      ev("redirect_state", { id: "r1", kind: "message", state: "read", after: 2 }, 6),
      ev("tool_call", { n: 3, name: "log_search", args: {} }, 6),
    ]);
    expect(again.items.map((x) => x.type)).toEqual(["activity", "end", "redirect", "activity"]);
    expect(again.items[3]).toMatchObject({ turnNumber: 2, continued: false });
    const late = buildFeed([...start(), says({ kind: "stop" }), state("not_needed", { kind: "stop" }), ev("turn_finished", { number: 1, status: "done" }, 5)]);
    expect(late.items[1]).toMatchObject({ type: "redirect", state: "not_needed" });
  });

  it("says that a message of someone else waits for the end of the turn, and shows it after the answer", () => {
    const events = [
      ...start(),
      ev("message", { role: "user", author: "Ben", text: "Also after a missed call", turn: 2 }, 6),
      ev("turn_queued", { number: 2, kind: "message", by: "Ben", model: "m" }, 6),
      ev("tool_call", { n: 3, name: "log_lines", args: {} }, 5),
    ];
    let feed = buildFeed(events);
    expect(feed.items.map((x) => x.type)).toEqual(["activity", "user"]);
    expect(feed.items[1]).toMatchObject({ waits: true });
    events.push(
      ev("message", { role: "agent", author: "LUMINA", text: "Done.", turn: 1 }, 5),
      ev("turn_finished", { number: 1, status: "done" }, 5),
      ev("turn_started", { number: 2, model: "m", kind: "message" }, 6),
    );
    feed = buildFeed(events);
    expect(feed.items.map((x) => x.type)).toEqual(["activity", "agent", "user", "activity"]);
    expect(feed.items[2]).toMatchObject({ waits: false });
  });

  it("knows that a sub-agent is at work, that nobody waits for it, and that the turn is being cancelled", () => {
    const events = [
      ...start().slice(0, 3),
      ev("tool_call", { n: 2, name: "task", args: { subagent_type: "log-reader" } }, 5),
      ev("tool_call", { n: 3, name: "log_search", args: {}, agent: "log-reader" }, 5),
      says(),
      state("dont_wait", { by: "Ana" }),
    ];
    const feed = buildFeed(events);
    expect(feed.run.subSince).toBe(events[3].created_at);
    expect(feed.items[1]).toMatchObject({ dontWait: true, state: "waiting" });
    events.push(ev("cancel_requested", { by: "Ana" }, null));
    expect(buildFeed(events).run.cancelling).toBe(true);
    events.push(ev("turn_finished", { number: 1, status: "cancelled", error: "Cancelled by Ana." }, 5));
    expect(buildFeed(events).run).toMatchObject({ turnId: null, cancelling: false, subSince: null });
  });
});
