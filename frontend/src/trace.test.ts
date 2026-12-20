import { describe, expect, it } from "vitest";
import type { TraceEvent } from "./api";
import { argSummary, buildFeed } from "./trace";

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
    expect(argSummary("write_file", { file_path: "/notes/x.md" })).toBe("/notes/x.md");
    expect(argSummary("other", { q: "x".repeat(200) }).length).toBe(141);
  });
});
