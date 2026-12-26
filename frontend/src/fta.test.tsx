import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, type FaultTreeOut, type TraceEvent } from "./api";
import { RunPanels } from "./components/RunPanels";
import { buildFeed } from "./trace";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const ev = (event: Partial<FaultTreeOut["tree"]> = {}): FaultTreeOut => ({
  agent: "rca_fta",
  tree: {
    top: "E1",
    platform: "android",
    events: {
      E1: {
        id: "E1", title: "Uplink stays down", description: "", kind: "top", gate: "or", children: ["E2", "E3"],
        category: null, stage: null, label: "hypothesis", source: "derived", refs: [], reasoning: "", would_decide: "", review_prompt: "",
      },
      E2: {
        id: "E2", title: "Token not refreshed", description: "", kind: "basic", gate: null, children: [],
        category: "omission", stage: "S2", label: "confirmed", source: "log", refs: ["/inputs/a.log:4"], reasoning: "The 401 line.", would_decide: "", review_prompt: "",
      },
      E3: {
        id: "E3", title: "Hardware", description: "", kind: "undeveloped", gate: null, children: [],
        category: "external", stage: null, label: "no_data", source: "log", refs: [], reasoning: "-", would_decide: "Bench diagnostics", review_prompt: "",
      },
    },
    stages: [
      { id: "S1", component: "Ignition", function: "on", graph_ref: "", ipc: "", status: "healthy", refs: ["#1"], note: "" },
      { id: "S2", component: "ConnMgr", function: "up", graph_ref: "", ipc: "", status: "diverged", refs: ["#2"], note: "" },
    ],
    fence: { last_healthy: "S1", first_divergent: "S2", window_start: "", window_end: "", summary: "" },
    conflicts: [{ event: "E2", kept: "Confirmed (log)", other: "also said: Ruled out", note: "", open: true }],
    reviews: {},
    ...event,
  },
  analysis: {
    cut_sets: [
      { events: ["E2"], via: [], ordered: false, status: "confirmed" },
      { events: ["E3"], via: [], ordered: false, status: "suspect" },
    ],
    truncated: false,
    suspect_path: ["E1", "E2"],
    derived: { E1: "confirmed" },
    errors: [],
    warnings: ["Conflict on E2: kept Confirmed (log); also said: Ruled out."],
  },
});

const feed = { items: [], plan: [], planRows: [], compared: [], totals: null } as unknown as Parameters<typeof RunPanels>[0]["feed"];

describe("the fault tree panel (RCA + FTA)", () => {
  it("shows the tree, its labels, the cut sets and what is left", async () => {
    vi.spyOn(api, "faultTree").mockResolvedValue(ev());
    render(
      <RunPanels id="i1" feed={feed} tab="tree" setTab={() => {}} notesVersion={0} usageVersion={0}
        openFile={null} setOpenFile={() => {}} fta treeVersion={1} />,
    );
    await waitFor(() => expect(screen.getByText("Token not refreshed")).toBeTruthy());
    expect(screen.getByRole("tab", { name: "Fault tree" })).toBeTruthy();
    expect(document.querySelector(".ftp-sum")?.textContent).toContain("3 events");
    expect(screen.getByText("1 open conflicts")).toBeTruthy();
    expect(screen.getByText("MCS1")).toBeTruthy();
    expect(screen.getAllByText("Confirmed").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByText("Token not refreshed"));
    expect(screen.getByText("The 401 line.")).toBeTruthy();
    fireEvent.click(screen.getByText("Uplink stays down"));
    expect(document.querySelector(".ftp-detail")?.textContent).toContain("its causes say Confirmed");
  });

  it("has no fault tree tab for RCA", () => {
    render(
      <RunPanels id="i1" feed={feed} tab="plan" setTab={() => {}} notesVersion={0} usageVersion={0}
        openFile={null} setOpenFile={() => {}} />,
    );
    expect(screen.queryByRole("tab", { name: "Fault tree" })).toBeNull();
  });
});

describe("Add FTA in the conversation", () => {
  it("shows who added the fault tree", () => {
    const e: TraceEvent = {
      id: 1, turn_id: null, kind: "agent_changed", data: { from: "rca", to: "rca_fta", by: "Ana" },
      created_at: "2026-12-21T10:00:00Z",
    };
    const items = buildFeed([e]).items;
    expect(items[0]).toMatchObject({ type: "note" });
    expect(JSON.stringify(items[0])).toContain("Ana added a fault tree (FTA)");
  });
});
