import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  api,
  type CompareCell,
  type CompareSide,
  type Comparison,
  type Investigation,
  type InvestigationBrief,
  type InvestigationRun,
  type TraceEvent,
} from "./api";
import { AppShell } from "./components/AppShell";
import { InvestigationsTable } from "./components/InvestigationsTable";
import { setUserName } from "./identity";
import { ComparePage } from "./pages/ComparePage";
import { InvestigationPage } from "./pages/InvestigationPage";
import { comparePage, list, runName } from "./runs";
import { savedFile } from "./testing";
import { buildFeed } from "./trace";

beforeEach(() => {
  setUserName("Asha Rao");
  vi.stubGlobal("EventSource", class { close() {} });
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const run = (number: number, over: Partial<InvestigationRun> = {}): InvestigationRun => ({
  id: `i${number}`, number, model_name: number === 1 ? "Model A" : "Model B", started_by: "Asha Rao",
  created_at: "2026-09-01T10:00:00Z", status: "completed", report_version: 1, root_cause_label: "hypothesis",
  stands: number === 1, ...over,
});

const investigation = (over: Partial<Investigation> = {}) =>
  ({
    id: "i1", project_key: "BRK", project_name: "Brakes", ticket_key: "BRK-12", ticket_url: "",
    title: "Pedal feels soft", description: "It does", additional_request: "", comment_ids: ["c1", "c2"], status: "completed",
    status_detail: "", agent: "rca", model_id: "m1", model_name: "Model A", started_by: "Asha Rao", mine: true,
    created_at: "2026-09-01T10:00:00Z", updated_at: "2026-09-01T10:00:00Z", input_bytes: 2048, file_count: 1,
    cost: 1.5, cost_missing: false, input_tokens: 45_000, output_tokens: 2_500, report_version: 1,
    root_cause_label: "hypothesis", root_cause: "Air in the line", missing: [], question: null, reports: [],
    files: [{ input_path: "uploads/a.log", size: 2048, source: "upload", source_id: "u1", source_name: "a.log", member: "", why: "log", turn_number: null }],
    turns: [{ id: 1, number: 1, kind: "start", status: "done", channel: "ui" }],
    graph: { id: "g1" }, files_deleted_at: null, files_deleted_by: null, run_number: 1, run_group: null,
    runs: [run(1)], run_from: null, ...over,
  }) as unknown as Investigation;

const event = (id: number, kind: string, data: Record<string, unknown>, turn: number | null = 1) =>
  ({ id, turn_id: turn, kind, data, created_at: "2026-09-01T10:05:00Z" }) as unknown as TraceEvent;

function Address() {
  const { pathname, search } = useLocation();
  return <span data-testid="address">{pathname + search}</span>;
}

function show(address: string) {
  render(
    <MemoryRouter initialEntries={[address]}>
      <Address />
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/investigations/:id" element={<InvestigationPage />} />
        </Route>
        <Route path="/investigations/:id/compare" element={<ComparePage />} />
      </Routes>
    </MemoryRouter>,
  );
}

async function open(over: Partial<Investigation> = {}, events: TraceEvent[] = []) {
  const inv = investigation(over);
  vi.spyOn(api, "projects").mockResolvedValue([]);
  vi.spyOn(api, "investigations").mockResolvedValue([]);
  vi.spyOn(api, "models").mockResolvedValue([
    { id: "m1", name: "Model A" },
    { id: "m2", name: "Model B" },
  ] as Awaited<ReturnType<typeof api.models>>);
  vi.spyOn(api, "investigation").mockImplementation((id) => Promise.resolve({ ...inv, id }));
  vi.spyOn(api, "events").mockResolvedValue({ events, last_id: events.at(-1)?.id ?? 0 });
  vi.spyOn(api, "workspace").mockResolvedValue([]);
  vi.spyOn(api, "usage").mockReturnValue(new Promise(() => undefined));
  show(`/investigations/${inv.id}`);
  await screen.findByRole("heading", { name: "Pedal feels soft" });
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const address = () => screen.getByTestId("address").textContent;

describe("Run again", () => {
  it("says what the new run gets, and opens it once it is started", async () => {
    const said = { run: 1, author: "Ravi K", at: "2026-09-01T10:00:00Z", text: "Also when it is cold.", question: "" };
    vi.spyOn(api, "runPlan").mockResolvedValue({ number: 2, said: [said] });
    const start = vi.spyOn(api, "runAgain").mockResolvedValue(investigation({ id: "i2" }));
    vi.spyOn(api, "startStatus").mockReturnValue(new Promise(() => undefined));
    await open();
    fireEvent.click(button("Run again"));
    const dialog = within(screen.getByRole("dialog", { name: "Run again with another model" }));
    // A model that didn't look at it yet is picked already.
    await waitFor(() => expect((dialog.getByLabelText("Model") as HTMLSelectElement).value).toBe("m2"));
    expect(dialog.getByRole("option", { name: "Model A (used in run 1)" })).toBeTruthy();
    expect(dialog.getByText("The ticket with 2 comments, and the 1 file. Nothing is downloaded again.")).toBeTruthy();
    expect(dialog.getByText("One flow instead of RCA, and the same code graph.")).toBeTruthy();
    expect(dialog.getByText("“Also when it is cold.” Ravi K")).toBeTruthy();
    fireEvent.click(dialog.getByRole("checkbox"));
    fireEvent.click(dialog.getByRole("button", { name: "Start run 2" }));
    await waitFor(() => expect(start).toHaveBeenCalledWith("i1", "m2", false, undefined));
    await waitFor(() => expect(address()).toBe("/investigations/i2"));
  });

  it("shows why it didn't start", async () => {
    vi.spyOn(api, "runPlan").mockResolvedValue({ number: 2, said: [] });
    vi.spyOn(api, "runAgain").mockRejectedValue(new Error("Brakes is locked."));
    await open();
    fireEvent.click(button("Run again"));
    fireEvent.click(await screen.findByRole("button", { name: "Start run 2" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Brakes is locked.");
    expect(screen.queryByRole("checkbox")).toBeNull(); // nobody wrote anything
  });

  it("isn't there while the agent works, for a test run, and once the files are deleted", async () => {
    for (const over of [
      { status: "running" as const },
      { test_run: true },
      { files_deleted_at: "2026-09-02T10:00:00Z", files_deleted_by: "Asha Rao" },
    ]) {
      await open(over);
      expect(screen.queryByRole("button", { name: "Run again" })).toBeNull();
      cleanup();
    }
  });
});

describe("An investigation with several runs", () => {
  const two = (over: Partial<InvestigationRun> = {}) => [run(1), run(2, over)];

  it("lists them in a menu, with the one that counts", async () => {
    await open({ id: "i2", run_number: 2, model_name: "Model B", runs: two(), run_from: { id: "i1", number: 1, said: 1 } });
    fireEvent.click(button(/^Run 2 of 2, Model B/));
    const first = screen.getByRole("link", { name: /^Run 1 · Model A/ });
    expect(first.getAttribute("href")).toBe("/investigations/i1");
    expect(first.textContent).toContain("Used");
    expect(first.textContent).toContain("Root cause: Hypothesis");
    expect(screen.getByRole("link", { name: /^Run 2 · Model B/ }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: "Compare runs" }).getAttribute("href")).toBe("/investigations/i2/compare");
    expect(button("Run again…")).toBeTruthy();
    // The conversation says what this run is.
    expect(screen.getByText(/started run 2 with Model B/)).toBeTruthy();
    expect(
      screen.getByText("Same ticket, comments, files, chat messages and code graph as run 1. This run doesn't know what run 1 found."),
    ).toBeTruthy();
  });

  it("can't compare before both have a report", async () => {
    const runs = two({ status: "running", report_version: null, root_cause_label: null });
    const events = [event(1, "run_started", { id: "i2", number: 2, by: "Ravi K", model: "Model B" }, null)];
    await open({ runs }, events);
    expect(await screen.findByText("Ravi K started run 2 with Model B. It is working.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open run 2" }).getAttribute("href")).toBe("/investigations/i2");
    expect(screen.queryByRole("link", { name: "Compare runs" })).toBeNull();
    fireEvent.click(button(/^Run 1 of 2/));
    expect((button(/^Compare runs/) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("When run 2 has its report")).toBeTruthy();
  });

  it("downloads a run's report from its card, under a name that says which run", async () => {
    const report = event(2, "report", { version: 1, label: "confirmed", root_cause: "Air", summary: "Air in the line." });
    await open({ id: "i2", run_number: 2, runs: two() }, [report]);
    const get = vi.spyOn(api, "reportHtml").mockResolvedValue("<html>Air</html>");
    const file = savedFile();
    fireEvent.click(await screen.findByRole("button", { name: "Download" }));
    await waitFor(() => expect(file.names).toEqual(["lumina-BRK-12-run2-v1.html"]));
    expect(get).toHaveBeenCalledWith("i2", 1, true);
  });

  it("offers to compare from the report's card and from the note", async () => {
    const report = event(2, "report", { version: 1, label: "confirmed", root_cause: "Air", summary: "Air in the line." });
    await open({ id: "i2", run_number: 2, runs: two() }, [report]);
    expect((await screen.findByRole("link", { name: "Compare with run 1" })).getAttribute("href")).toBe(
      "/investigations/i2/compare?left=1&right=2.1",
    );
    cleanup();
    const started = event(3, "run_started", { id: "i2", number: 2, by: "Asha Rao", model: "Model B" }, null);
    await open({ runs: two() }, [report, started]);
    expect(await screen.findByText("Run 2 with Model B has its report.")).toBeTruthy();
    expect(screen.queryByRole("link", { name: /^Compare with run/ })).toBeNull();
    expect(screen.getByRole("link", { name: "Compare runs" }).getAttribute("href")).toBe(
      "/investigations/i1/compare?left=1&right=2",
    );
  });

  it("keeps the note of a run that was deleted, without a link", async () => {
    await open({}, [event(1, "run_started", { id: "i2", number: 2, by: "Ravi K", model: "Model B" }, null)]);
    expect(await screen.findByText("Ravi K started run 2 with Model B. It was deleted.")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Open run 2" })).toBeNull();
  });

  it("deletes one run or all of them", async () => {
    const plan = { investigations: 1, runs: 0, test_runs: 0, reports: 1, files_bytes: 10, all_bytes: 20, skipped: [] };
    const plans = vi.spyOn(api, "deletePlan").mockImplementation((_id, only) =>
      Promise.resolve(only ? plan : { ...plan, runs: 1, reports: 2 }),
    );
    const remove = vi.spyOn(api, "deleteInvestigation").mockResolvedValue({ investigations: 1, test_runs: 0, freed_bytes: 20, skipped: [] });
    const group = { count: 2, ids: ["i1", "i2"], started_by: "Asha Rao", started_at: "2026-09-01T10:00:00Z", active_id: null, active_status: null };
    await open({ id: "i2", run_number: 2, runs: two(), run_group: group });
    fireEvent.click(button("More actions"));
    fireEvent.click(button("Delete"));
    await waitFor(() => expect(plans).toHaveBeenCalledWith("i2", true));
    expect(button("Only run 2").getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(button("All 2 runs"));
    expect(await screen.findByText(/2 reports go too/)).toBeTruthy();
    expect(plans).toHaveBeenLastCalledWith("i2", false);
    fireEvent.click(button("Only run 2"));
    fireEvent.click(await screen.findByRole("radio", { name: /Delete everything/ }));
    fireEvent.click(button("Delete everything"));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("i2", "all", true));
    // The other run is still there.
    await waitFor(() => expect(address()).toBe("/investigations/i1"));
  });
});

describe("Lists", () => {
  const brief = (over: Partial<InvestigationBrief> = {}) => investigation(over) as InvestigationBrief;
  const group = {
    count: 2, ids: ["i1", "i2"], started_by: "Ravi K", started_at: "2026-09-01T10:00:00Z", active_id: "i2",
    active_status: "running" as const,
  };

  it("show one row for all runs, with the run at work", () => {
    render(
      <MemoryRouter>
        <InvestigationsTable items={[brief({ run_group: group }), brief({ id: "x1", ticket_key: "BRK-13" })]} empty="" />
      </MemoryRouter>,
    );
    const row = within(screen.getAllByRole("row")[1]);
    expect(row.getByText("2 runs")).toBeTruthy();
    expect(row.getByText("Running")).toBeTruthy();
    expect(row.getByText("Ravi K")).toBeTruthy();
    expect(row.getByRole("link", { name: /Pedal feels soft/ }).getAttribute("href")).toBe("/investigations/i2");
    const cause = row.getByRole("link", { name: /Air in the line/ });
    expect(cause.getAttribute("href")).toBe("/investigations/i1/report/1");
    expect(cause.textContent).toContain("run 1");
    expect(within(screen.getAllByRole("row")[2]).queryByText(/runs/)).toBeNull();
  });

  it("have fewer columns, but not on the page of a project", () => {
    const titles = () => screen.getAllByRole("columnheader").map((h) => h.textContent);
    const { rerender } = render(<MemoryRouter><InvestigationsTable items={[brief()]} empty="" /></MemoryRouter>);
    expect(titles()).toEqual(["Investigation", "Status", "Root cause", "Project", "Started by", "Started", "Agent", "Inputs"]);
    rerender(<MemoryRouter><InvestigationsTable items={[brief()]} short empty="" onDeleted={() => undefined} /></MemoryRouter>);
    expect(titles()).toEqual(["Investigation", "Status", "Project", "Started by", "Started"]);
    expect(within(screen.getAllByRole("row")[1]).getAllByRole("cell")).toHaveLength(4);
  });
});

const cell = (over: Partial<CompareCell>): CompareCell => ({
  label: "", id: "", title: "", where: "", text: "", refs: [], parts: [], ...over,
});
const side = (n: number, over: Partial<CompareSide> = {}): CompareSide => ({
  id: `i${n}`, run: n, version: 1, model_name: n === 1 ? "Model A" : "Model B", agent: "rca",
  label: n === 1 ? "hypothesis" : "confirmed", created_at: "2026-09-01T10:00:00Z", requested_by: "Asha Rao",
  seconds: 960, cost: 1.25, cost_missing: false, stands: n === 1, files_deleted: false, ...over,
});
const line = (n: number, both: boolean) => ({ ref: `/inputs/uploads/a.log:${n}`, text: `a.log:${n}`, kind: "line" as const, both });

const comparison = (over: Partial<Comparison> = {}): Comparison => ({
  choices: [
    { run: 1, version: 1, model_name: "Model A", label: "hypothesis" },
    { run: 2, version: 1, model_name: "Model B", label: "confirmed" },
    { run: 3, version: 1, model_name: "Model C", label: "confirmed" },
  ],
  left: side(1),
  right: side(2),
  same: ["ticket", "agent", "files", "code_graph", "agent_setup"],
  differs: ["model"],
  sections: [
    {
      id: "failure_point", title: "Failure point",
      rows: [{ left: cell({ text: "It drops", refs: [line(7, true)] }), right: cell({ text: "It falls", refs: [line(7, true)] }), tag: "Same log line", same: true }],
    },
    {
      id: "findings", title: "Findings",
      rows: [
        { left: cell({ label: "confirmed", id: "F1", title: "Pressure" }), right: cell({ label: "confirmed", id: "F2", title: "No pressure" }), tag: "In both", same: true },
        { left: cell({ label: "hypothesis", id: "F2", title: "Old pads", refs: [line(9, false)] }), right: null, tag: "left", same: false },
      ],
    },
  ],
  findings: { both: 1, left: 1, right: 0 },
  lines: { both: 1, left: 1, right: 0 },
  causes: null,
  ...over,
});

describe("Comparing two reports", () => {
  async function compared(c = comparison(), query = "") {
    vi.spyOn(api, "investigation").mockResolvedValue(investigation({ runs: [run(1), run(2), run(3)] }));
    const get = vi.spyOn(api, "compare").mockResolvedValue(c);
    show(`/investigations/i1/compare${query}`);
    await screen.findByText(/^Same ticket/);
    return get;
  }

  it("shows them point by point, or only where they differ", async () => {
    await compared();
    expect(screen.getByText(/^Same ticket/).textContent).toBe(
      "Same ticket, agent, files, code graph and agent setup. Only the model differs.",
    );
    const glance = within(screen.getByRole("region", { name: "At a glance" }));
    expect(glance.getByText("Run 1: Hypothesis. Run 2: Confirmed.")).toBeTruthy();
    expect(glance.getAllByText("1 in both, 1 only in run 1")).toHaveLength(2);
    expect(screen.getAllByText("16 min", { exact: false })).toHaveLength(2);
    const cited = screen.getAllByRole("link", { name: "a.log:7" });
    expect(cited.map((a) => a.getAttribute("href"))).toEqual([
      "/investigations/i1/log?at=/inputs/uploads/a.log:7",
      "/investigations/i2/log?at=/inputs/uploads/a.log:7",
    ]);
    expect(cited[0].title).toMatch(/^Cited by both reports/);
    expect(screen.getByRole("link", { name: "a.log:9" }).className).toBe("cr-ref");
    expect(screen.getByText("Only in run 1")).toBeTruthy();
    expect(screen.getByText("Not in the report of run 2")).toBeTruthy();

    fireEvent.click(screen.getByRole("checkbox", { name: "Only differences" }));
    expect(screen.queryByRole("region", { name: "Failure point" })).toBeNull();
    // The section keeps its title when its first row is left out.
    expect(within(screen.getByRole("region", { name: "Findings" })).getByRole("heading", { name: "Findings" })).toBeTruthy();
    expect(screen.queryByText("Pressure")).toBeNull();
    expect(address()).toContain("differences=1"); // a link shows the same
  });

  it("lets people pick the reports; the same one twice changes their places", async () => {
    const get = await compared();
    fireEvent.change(screen.getByLabelText("Report on the right"), { target: { value: "3.1" } });
    await waitFor(() => expect(get).toHaveBeenLastCalledWith("i1", "1.1", "3.1"));
    fireEvent.change(screen.getByLabelText("Report on the right"), { target: { value: "1.1" } });
    await waitFor(() => expect(get).toHaveBeenLastCalledWith("i1", "2.1", "1.1"));
  });

  it("makes a run the one that counts", async () => {
    const pick = vi.spyOn(api, "pickRun").mockResolvedValue(investigation());
    const get = await compared();
    expect(screen.getByText("Used for this ticket")).toBeTruthy();
    fireEvent.click(button("Use this report"));
    await waitFor(() => expect(pick).toHaveBeenCalledWith("i2"));
    expect((await screen.findByRole("status")).textContent).toContain("Run 2 now stands for this investigation");
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  });

  it("says what else differs, and names the versions of one run", async () => {
    await compared(
      comparison({ right: side(1, { version: 2, id: "i1" }), same: ["ticket", "model"], differs: ["files", "messages"] }),
    );
    expect(screen.getByText(/^Same ticket/).textContent).toBe("Same ticket and model. The files and chat messages differ.");
    expect(screen.getByRole("heading", { name: "Compare reports" })).toBeTruthy();
    expect(screen.getByText("Only in report v1")).toBeTruthy();
    expect(screen.getByText("Not in report v2")).toBeTruthy();
  });

  it("shows whole reports in LUMINA's own layout, without scripts of their own", async () => {
    const html = vi.spyOn(api, "reportOwnLayout").mockResolvedValue("<html><head></head><body>Report</body></html>");
    vi.spyOn(api, "investigation").mockResolvedValue(investigation({ runs: [run(1), run(2)] }));
    vi.spyOn(api, "compare").mockResolvedValue(comparison());
    show("/investigations/i1/compare?view=whole");
    const frame = (await screen.findByTitle("Run 2, report v1")) as HTMLIFrameElement;
    expect(html.mock.calls).toEqual([["i1", 1], ["i2", 1]]);
    expect(frame.getAttribute("sandbox")).not.toContain("allow-same-origin");
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("says why there is nothing to compare", async () => {
    vi.spyOn(api, "investigation").mockResolvedValue(investigation());
    vi.spyOn(api, "compare").mockRejectedValue(new Error("There is nothing to compare yet: it needs two reports."));
    show("/investigations/i1/compare");
    expect((await screen.findByRole("alert")).textContent).toMatch(/needs two reports/);
    expect(screen.queryByText("Loading…")).toBeNull();
  });
});

describe("Words", () => {
  it("names runs, lists and addresses", () => {
    expect(runName(run(2), [run(1), run(2)])).toBe("Run 2 of 2");
    expect(runName(run(3), [run(1), run(3)])).toBe("Run 3"); // run 2 was deleted
    expect([[], ["a"], ["a", "b"], ["a", "b", "c"]].map(list)).toEqual(["", "a", "a and b", "a, b and c"]);
    expect(comparePage("i1", 1, "2.3")).toBe("/investigations/i1/compare?left=1&right=2.3");
  });

  it("tells in the conversation who chose the report", () => {
    const { items } = buildFeed([event(1, "run_used", { number: 2, by: "Asha Rao" }, null)]);
    expect(items).toMatchObject([
      { type: "note", text: "Asha Rao chose the report of this run: the lists and the dashboard show its root cause." },
    ]);
  });
});
