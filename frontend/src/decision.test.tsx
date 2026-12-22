import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  adminApi,
  decisionApi,
  type DecisionProject,
  type DecisionState,
  type LlmModel,
  type OutputCheck,
  type TraceEvent,
} from "./api";
import { AdminDecision } from "./pages/admin/AdminDecision";
import { argSummary, buildFeed, checkChip, checkText, type Check } from "./trace";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const project = (over: Partial<DecisionProject> = {}): DecisionProject => ({
  id: "p1",
  key: "SUZ",
  name: "Suzuki",
  setting: null,
  mode: "watch",
  paused: false,
  checked: 40,
  nothing: 12,
  unsure: 3,
  failed: 0,
  measured: 12,
  wrong: 0,
  hidden: 0,
  opened: 0,
  saved_tokens: 31_000,
  cost: 0.04,
  cost_missing: false,
  blocker: "12 of 300 “nothing relevant” answers measured so far.",
  ...over,
});

const state = (over: Partial<DecisionState> = {}): DecisionState => ({
  model_id: "m1",
  model_name: "Small",
  default_mode: "watch",
  min_tokens: 1000,
  max_tokens: 100_000,
  timeout_seconds: 20,
  tools: ["log_search", "scripts"],
  all_tools: ["log_search", "grep", "scripts"],
  needed: 300,
  projects: [project()],
  ...over,
});

const check: OutputCheck = {
  id: 9,
  investigation_id: "i1",
  project_key: "SUZ",
  ticket_key: "SUZ-42",
  title: "Upload stops",
  call_number: 41,
  tool: "log_search",
  args: { pattern: "heartbeat", looking_for: "Whether the token was refreshed" },
  agent: "main",
  model_name: "Small",
  mode: "watch",
  answer: "nothing",
  reason: "Only routine heartbeats.",
  noticed: "",
  hidden: false,
  opened: false,
  wrong: true,
  wrong_refs: ["/inputs/a.log:50"],
  saved_tokens: 2800,
  ms: 900,
  created_at: "2026-12-22T10:00:00Z",
};

function mocks(s: DecisionState) {
  vi.spyOn(decisionApi, "get").mockResolvedValue(s);
  vi.spyOn(adminApi, "models").mockResolvedValue([
    { id: "m1", name: "Small", enabled: false },
    { id: "m2", name: "Large", enabled: true },
  ] as LlmModel[]);
  return {
    checks: vi.spyOn(decisionApi, "checks").mockResolvedValue({ checks: [check], more: false }),
    save: vi.spyOn(decisionApi, "save").mockResolvedValue(s),
    setProject: vi.spyOn(decisionApi, "setProject").mockResolvedValue(project()),
  };
}

const page = () =>
  render(
    <MemoryRouter>
      <AdminDecision />
    </MemoryRouter>,
  );

describe("Decision model (LUMINA Admin)", () => {
  it("saves the settings and shows where the model was wrong", async () => {
    const m = mocks(state());
    page();
    expect(await screen.findByText("Only routine heartbeats.")).toBeTruthy();
    expect(screen.getByText("/inputs/a.log:50")).toBeTruthy();
    expect(screen.getByText("Looking for: Whether the token was refreshed")).toBeTruthy();
    expect(await screen.findByText("Small (not for engineers)")).toBeTruthy();

    const save = screen.getByRole("button", { name: "Save" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "m2" } });
    fireEvent.click(screen.getByLabelText("grep"));
    fireEvent.click(save);
    await waitFor(() =>
      expect(m.save).toHaveBeenCalledWith({
        model_id: "m2",
        default_mode: "watch",
        min_tokens: 1000,
        max_tokens: 100_000,
        timeout_seconds: 20,
        tools: ["log_search", "grep", "scripts"],
      }),
    );
    fireEvent.change(screen.getByLabelText("Answer"), { target: { value: "wrong" } });
    await waitFor(() => expect(m.checks).toHaveBeenLastCalledWith("wrong", null));
  });

  it("asks for a reason before hiding results in a project that isn't ready", async () => {
    const m = mocks(state());
    page();
    const select = await screen.findByLabelText("Decision model for Suzuki");
    fireEvent.change(select, { target: { value: "on" } });
    expect(m.setProject).not.toHaveBeenCalled();
    const go = screen.getByRole("button", { name: "Turn hiding on" }) as HTMLButtonElement;
    expect(go.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Why turn it on anyway/), { target: { value: "Bench project" } });
    fireEvent.click(go);
    await waitFor(() => expect(m.setProject).toHaveBeenCalledWith("p1", "on", "Bench project"));

    fireEvent.change(screen.getByLabelText("Decision model for Suzuki"), { target: { value: "off" } });
    await waitFor(() => expect(m.setProject).toHaveBeenLastCalledWith("p1", "off", ""));
  });

  it("needs no reason once the project is ready, and says when the model changed", async () => {
    const m = mocks(state({ projects: [project({ blocker: "", setting: "on", paused: true })] }));
    page();
    expect(await screen.findByText("Ready")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Turn on again" }));
    fireEvent.click(screen.getByRole("button", { name: "Turn hiding on" }));
    await waitFor(() => expect(m.setProject).toHaveBeenCalledWith("p1", "on", ""));
  });
});

describe("the decision model in the trace", () => {
  const c: Check = {
    answer: "nothing",
    reason: "Only routine heartbeats.",
    noticed: "A gap at 09:04.",
    hidden: true,
    mode: "on",
    model: "Small",
    ms: 900,
  };
  let id = 0;
  const ev = (kind: string, data: Record<string, unknown>): TraceEvent => ({
    id: ++id,
    turn_id: 1,
    kind,
    data,
    created_at: "2026-12-22T10:00:00Z",
  });
  const steps = (...events: TraceEvent[]) =>
    buildFeed(events)
      .items.flatMap((i) => (i.type === "activity" ? i.rows : []))
      .flatMap((r) => (r.kind === "tool" ? [r.step] : []));

  it("marks hidden results, and the ones the agent opened after all", () => {
    const hidden = [ev("tool_call", { n: 1, name: "grep", args: {} }), ev("tool_result", { n: 1, check: c })];
    expect(checkChip(steps(...hidden)[0])).toBe("hidden");
    const open = ev("tool_call", { n: 2, name: "read_file", args: { file_path: "/history/tool-results/1.txt" } });
    const [first, second] = steps(...hidden, open);
    expect(checkChip(first)).toBe("hidden, opened later");
    expect(checkChip(second)).toBeNull();
    const watched = ev("tool_result", { n: 1, check: { ...c, hidden: false, mode: "watch" } });
    expect(checkChip(steps(hidden[0], watched)[0])).toBe("would be hidden");
  });

  it("says what the model answered", () => {
    expect(checkText(c)).toBe(
      "Decision model (Small) found nothing relevant; the agent got a short note instead. " +
        "Only routine heartbeats. Also noticed: A gap at 09:04.",
    );
    expect(checkText({ ...c, answer: "failed", hidden: false, reason: "Timed out.", noticed: "" })).toBe(
      "Decision model (Small) failed, so the agent got the result. Timed out.",
    );
    expect(argSummary("graph_search", { query: "token", looking_for: "who renews it" })).toBe("query=token");
  });
});
