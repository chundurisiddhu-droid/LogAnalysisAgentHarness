import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  api,
  goodRunApi,
  type TwoLogs,
  type TwoLogsLine,
  type FileTree,
  type GoodRunFound,
  type Investigation,
  type InvestigationFile,
  type Project,
  type TraceEvent,
  type Upload,
} from "./api";
import { beginAt, foundFor, gapText, itemsOf, rowOf, viewsOf } from "./goodRunRows";
import { AppShell, type ShellContext } from "./components/AppShell";
import { clock } from "./components/GoodRun";
import { setUserName } from "./identity";
import { goodRunPage } from "./logPlace";
import { GoodRunPage } from "./pages/GoodRunPage";
import { InvestigationPage } from "./pages/InvestigationPage";
import { NewInvestigation } from "./pages/NewInvestigation";
import { inFrame } from "./reportLinks";
import { argSummary, buildFeed } from "./trace";
import * as uploader from "./uploader";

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

const GOOD = "/inputs/good.log";
const BAD = "/inputs/bad.log";
const at = (path: string, line: number, seconds: number) => ({ line, at: seconds, ref: `${path}:${line}` });

/** The pump starts before the valve is open; in the good run it is the other way round. */
const FOUND: GoodRunFound = {
  good: { path: GOOD, line: 10 },
  problem: { path: BAD, line: 20 },
  before: 1,
  after: 60,
  only: "",
  lined_up_at: "the brake pedal is pressed",
  summary: "The pump starts before the valve is open.",
  steps: [
    { step: "The valve is open", good: at(GOOD, 11, 0.1), problem: at(BAD, 23, 0.4), first: false },
    { step: "The pump starts", good: at(GOOD, 12, 0.2), problem: { ...at(BAD, 22, 0.15), note: "too early" }, first: true },
    { step: "Pressure is there", good: at(GOOD, 14, 0.5), problem: null, first: false },
  ],
  first: { title: "The pump starts too early.", why: "It doesn't wait.", kind: "order", good: [at(GOOD, 12, 0.2)], problem: [at(BAD, 22, 0.15)] },
  follows: [{ title: "No pressure.", why: "The pump ran dry.", kind: "good", good: [at(GOOD, 14, 0.5)], problem: [] }],
  set_aside: [{ title: "The radio changes its station.", why: "Another service.", kind: "problem", good: [], problem: [at(BAD, 24, 0.6)] }],
  not_looked: 3,
  not_looked_at: [{ title: "Fan: speed 3", kind: "often", good: [at(GOOD, 13, 0.3)], problem: [] }],
};

const line = (n: number, seconds: number, text: string, level = "I"): TwoLogsLine => ({ line: n, at: seconds, level, text });
const row = (over: Partial<TwoLogs["rows"][number]>): TwoLogs["rows"][number] => ({
  what: "same", good: null, problem: null, other: null, good_gap: null, problem_gap: null, often: false, difference: "", ...over,
});
const COMPARED: TwoLogs = {
  good: { path: GOOD, line: 10, lines: 500, first: 8, last: 14, starts: "12-01 08:00:10.000" },
  problem: { path: BAD, line: 20, lines: 900, first: 20, last: 24, starts: "12-02 09:00:20.000" },
  until: 60,
  often: 1,
  notes: ["bad.log: the clock was set to another time at line 700."],
  rows: [
    row({ good: line(10, 0, "Pedal: pressed"), problem: line(20, 0, "Pedal: pressed") }),
    row({ what: "problem", problem: line(22, 0.15, "Pump: start"), other: line(12, 0.2, "Pump: start"), difference: "D1" }),
    row({ what: "gap", problem_gap: [21, 21], often: true }),
    row({ good: line(11, 0.1, "Valve: open"), problem: line(23, 0.4, "Valve: open") }),
    row({ what: "good", good: line(12, 0.2, "Pump: start"), other: line(22, 0.15, "Pump: start"), difference: "D1" }),
    row({ what: "gap", good_gap: [13, 13], often: true }),
    row({ what: "good", good: line(14, 0.5, "Pressure: 90 bar"), difference: "D2" }),
    row({ what: "problem", problem: line(24, 0.6, "Radio: station changed", "W"), difference: "D3" }),
  ],
  differences: [
    { id: "D1", kind: "order", note: "", good: [12], problem: [22], title: "Pump: start" },
    { id: "D2", kind: "good", note: "", good: [14], problem: [], title: "Pressure: 90 bar" },
    { id: "D3", kind: "problem", note: "", good: [], problem: [24], title: "Radio: station changed" },
  ],
};

let n = 0;
const ev = (kind: string, data: object, turn_id: number | null = 1): TraceEvent => ({
  id: ++n, turn_id, kind, data: data as TraceEvent["data"], created_at: "2026-09-01T10:05:00Z",
});
const step = (nr: number, name: string) => [
  ev("tool_call", { n: nr, name, args: {} }),
  ev("tool_result", { n: nr, name, ms: 3, tokens: 9, preview: "ok" }),
];
const START = [ev("turn_queued", { number: 1 }), ev("turn_started", { number: 1, model: "Demo" })];

describe("the good run in the conversation", () => {
  it("shows what the agent found between its steps, and only what it said last in a turn", () => {
    const again = { ...FOUND, summary: "Now better." };
    const feed = buildFeed([
      ...START, ...step(1, "compare_runs"), ev("good_run", FOUND), ev("good_run", again), ...step(2, "log_lines"),
    ]);
    expect(feed.items.map((i) => i.type)).toEqual(["activity", "compared", "activity"]);
    expect(feed.items[2].type === "activity" && feed.items[2].continued).toBe(true);
    expect(feed.compared).toEqual([again]);
    // A later turn compares again: both stay in the conversation.
    const later = buildFeed([...START, ev("good_run", FOUND), ev("turn_started", { number: 2 }, 2), ev("good_run", again, 2)]);
    expect(later.items.filter((i) => i.type === "compared")).toHaveLength(2);
    expect(later.compared).toEqual([again]);
  });

  it("knows when the agent looks at the differences, and says why logs don't fit", () => {
    const events = [...START, ...step(1, "compare_runs")];
    expect(buildFeed(events).run.comparing).toBe(true);
    expect(buildFeed([...events, ev("good_run", FOUND)]).run.comparing).toBe(false);
    const feed = buildFeed([...events, ev("good_run", FOUND), ev("good_run", { skipped: { path: GOOD, reason: "No stop in it.", turn: 1 } })]);
    expect(feed.compared).toEqual([]);
    expect(feed.items.at(-1)).toMatchObject({ type: "not_compared", path: GOOD, reason: "No stop in it." });
  });

  it("says who marked which file, and names the logs of a comparison", () => {
    const text = (data: object) => {
      const last = buildFeed([ev("good_run_marked", { by: "Ravi K", ...data }, null)]).items[0];
      return last.type === "note" && last.text;
    };
    expect(text({ good_run: true, files: [GOOD], count: 1 })).toBe(
      "Ravi K marked good.log as a good run. LUMINA uses it from the next message on.",
    );
    expect(text({ good_run: false, files: [GOOD], count: 7 })).toBe("Ravi K took the good run mark away from 7 files.");
    expect(argSummary("compare_runs", { good: `${GOOD}:10`, problem: `${BAD}:20`, seconds: 30 })).toBe(
      "good.log:10 with bad.log:20 · 30 s",
    );
  });
});

const file = (name: string, over: Partial<InvestigationFile> = {}): InvestigationFile => ({
  input_path: name, size: 2048, source: "upload", source_id: "u0", source_name: name, member: "", why: "",
  turn_number: null, added_by: null, added_at: null, gap: null, waiting: false, good_run: false, ...over,
});
const investigation = (over: Partial<Investigation> = {}) =>
  ({
    id: "i1", project_key: "BRK", project_name: "Brakes", ticket_key: null, ticket_url: null, title: "Pedal feels soft",
    description: "It does", additional_request: "", comment_ids: [], status: "completed", status_detail: "", agent: "rca",
    model_id: "m1", model_name: "Demo", started_by: "Asha Rao", mine: true, created_at: "2026-09-01T10:00:00Z",
    updated_at: "2026-09-01T10:00:00Z", input_bytes: 4096, file_count: 2, cost: 1.5, cost_missing: false,
    input_tokens: 45_000, output_tokens: 2_500, report_version: null, root_cause_label: null, root_cause: null,
    files: [file("bad.log"), file("good.log", { good_run: true })], missing: [], turns: [{ id: 1, number: 1, channel: "ui" }],
    question: null, reports: [], graph: null, files_deleted_at: null, files_deleted_by: null, ...over,
  }) as unknown as Investigation;

function uploads() {
  vi.spyOn(uploader, "uploadFile").mockImplementation(async (_, f) => ({ id: `u-${f.name}`, filename: f.name }) as Upload);
  vi.spyOn(api, "upload").mockImplementation(
    async (id) => ({ id, status: "ready", inventory_status: "ready", inventory_error: "" }) as Upload,
  );
  vi.spyOn(api, "uploadTree").mockImplementation(async (id) => {
    const tree = {
      id: "", name: id.slice(2), type: "file", size: 1024, why: "log", why_text: "", ticked: true, locked: false, error: "",
      files: 1, children: [],
    };
    return { source: "upload", id, name: tree.name, state: "ready", error: "", tree } as unknown as FileTree;
  });
}
const button = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;
const mark = (name: string) => button(`Good run: ${name}`);

async function open(over: Partial<Investigation> = {}, events: TraceEvent[] = []) {
  vi.spyOn(api, "projects").mockResolvedValue([
    { key: "BRK", name: "Brakes", status: "active", tracker_type: "jira" },
  ] as unknown as Project[]);
  vi.spyOn(api, "investigations").mockResolvedValue([]);
  vi.spyOn(api, "models").mockResolvedValue([{ id: "m1", name: "Demo" }] as Awaited<ReturnType<typeof api.models>>);
  vi.spyOn(api, "investigation").mockResolvedValue(investigation(over));
  vi.spyOn(api, "events").mockResolvedValue({ events, last_id: 99 });
  vi.spyOn(api, "workspace").mockResolvedValue([]);
  render(
    <MemoryRouter initialEntries={["/investigations/i1"]}>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/investigations/:id" element={<InvestigationPage />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  await screen.findByRole("heading", { name: "Pedal feels soft" });
}

describe("the page of an investigation", () => {
  it("shows the first difference, and all of them in the side panel", async () => {
    await open({}, [...START, ev("good_run", FOUND)]);
    const card = within(await screen.findByRole("region", { name: "Compared with the good run" }));
    const [good, bad] = card.getAllByRole("list").map((l) => within(l).getAllByRole("listitem").map((li) => li.textContent));
    expect(good).toEqual(["+0.100The valve is open", "+0.200The pump starts", "+0.500Pressure is there"]);
    expect(bad).toEqual(["+0.150The pump starts too early First difference", "+0.400The valve is open"]);
    expect(card.getByText("5 more differences: 1 follows from it, 1 set aside, 3 not looked at")).toBeTruthy();
    const link = goodRunPage("i1", `${GOOD}:10`, `${BAD}:20`, `${BAD}:22`);
    expect(link).toBe("/investigations/i1/good-run?good=/inputs/good.log:10&problem=/inputs/bad.log:20&at=/inputs/bad.log:22");
    expect(card.getByRole("link").getAttribute("href")).toBe(link);
    expect(screen.getByText(/^1 input file/).textContent).toBe("1 input file (2.0 KB) · Good run good.log");
    expect(button("1 file + 1 good run")).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: "Good run3" }));
    const panel = within(screen.getByRole("tabpanel"));
    expect(panel.getAllByRole("region").map((r) => r.getAttribute("aria-label"))).toEqual([
      "First difference", "Follows from it", "Set aside", "Not looked at",
    ]);
    expect(panel.getByRole("link", { name: /^Missing/ }).getAttribute("href")).toMatch(/&at=\/inputs\/good\.log:14$/);
    expect(panel.getByText(/^And 2 more\./)).toBeTruthy();
  });

  it("has no such tab without a comparison, and offers another good run when the logs don't fit", async () => {
    await open({}, [...START, ev("good_run", { skipped: { path: GOOD, reason: "The pedal is never pressed in it." } })]);
    expect(await screen.findByText("The pedal is never pressed in it.")).toBeTruthy();
    expect(screen.queryByRole("tab", { name: /^Good run/ })).toBeNull();
    const picker = vi.spyOn(screen.getByLabelText("Files to add") as HTMLInputElement, "click").mockReturnValue();
    fireEvent.click(await screen.findByRole("button", { name: "Add another good run" }));
    expect(picker).toHaveBeenCalled();
  });

  it("marks a file that is there already", async () => {
    const put = vi.spyOn(goodRunApi, "mark").mockResolvedValueOnce().mockRejectedValueOnce(new Error("Every file is marked."));
    await open({ files: [file("bad.log"), file("other.log")] });
    fireEvent.click(button("2 files"));
    expect(mark("other.log").getAttribute("aria-pressed")).toBe("false");
    vi.mocked(api.investigation).mockResolvedValue(investigation({ files: [file("bad.log"), file("other.log", { good_run: true })] }));
    fireEvent.click(mark("other.log"));
    expect(put).toHaveBeenCalledWith("i1", ["/inputs/other.log"], true);
    await waitFor(() => expect(mark("other.log").getAttribute("aria-pressed")).toBe("true"));
    fireEvent.click(mark("bad.log"));
    expect((await screen.findByRole("alert")).textContent).toBe("Every file is marked.");
  });

  it("adds a good run with a message, also for what the report says is missing", async () => {
    uploads();
    const send = vi.spyOn(api, "sendMessage").mockResolvedValue({} as Awaited<ReturnType<typeof api.sendMessage>>);
    const GAP = "A log of a stop where the pedal is firm.";
    await open({ files: [file("bad.log")], missing: [{ missing: GAP, would_decide: "", files: [], good_run: true }], report_version: 1 });
    const input = screen.getByLabelText("Files to add") as HTMLInputElement;
    vi.spyOn(input, "click").mockReturnValue();
    const choose = (name: string) =>
      fireEvent.change(input, { target: { files: [new File(["x"], name)] } });
    fireEvent.click(button("1 missing"));
    fireEvent.click(button("Add good run"));
    choose("firm.log");
    fireEvent.click(button("Add files to the message"));
    fireEvent.click(button(/^A good run/));
    choose("second.log");
    choose("plain.log"); // dropped or picked without saying so
    await waitFor(() => expect(button("Send").disabled).toBe(false), { timeout: 4000 });
    expect(mark("firm.log").getAttribute("aria-pressed")).toBe("true");
    expect(mark("plain.log").getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(mark("second.log")); // not a good run after all
    fireEvent.click(button("Send"));
    await waitFor(() =>
      expect(send.mock.calls[0][3]).toEqual([
        { source: "upload", id: "u-firm.log", member: "", gap: GAP, good_run: true },
        { source: "upload", id: "u-second.log", member: "", gap: "" },
        { source: "upload", id: "u-plain.log", member: "", gap: "" },
      ]),
    );
  });
});

it("starts an investigation with a good run, and says what is missing with good runs alone", async () => {
  uploads();
  const model = { id: "m1", name: "Demo" };
  vi.spyOn(api, "models").mockResolvedValue([model] as Awaited<ReturnType<typeof api.models>>);
  vi.spyOn(api, "limits").mockReturnValue(new Promise(() => undefined));
  const start = vi.spyOn(api, "startInvestigation").mockResolvedValue({ id: "i1" } as Investigation);
  const project = {
    id: "p1", key: "BRK", name: "Brakes", tracker_type: "jira", status: "active", agent_choice: false, default_model: model, graph: null,
  } as unknown as Project;
  const none = { error: null, loading: false, reload: () => {} };
  const shell = { projects: { data: [project], ...none }, investigations: { data: [], ...none }, reloadInvestigations: () => {} };
  const { container } = render(
    <MemoryRouter initialEntries={["/new"]}>
      <Routes>
        <Route element={<Outlet context={shell as unknown as ShellContext} />}>
          <Route path="/new" element={<NewInvestigation />} />
          <Route path="/investigations/:id" element={<p>Started</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  await waitFor(() => expect(screen.getByText("project default")).toBeTruthy());
  fireEvent.change(screen.getByLabelText(/Bug description/), { target: { value: "The pedal feels soft" } });
  const input = container.querySelector<HTMLInputElement>("input[type=file]")!;
  vi.spyOn(input, "click").mockReturnValue();
  const choose = (name: string) => fireEvent.change(input, { target: { files: [new File(["x"], name)] } });
  fireEvent.click(button("Add good run"));
  choose("good.log");
  const tip = await screen.findByText(/Every file is marked as a good run. If you have a log with the problem/, undefined, { timeout: 3000 });
  expect(tip).toBeTruthy();
  expect(button("Start investigation").disabled).toBe(false); // the stages without the logs
  fireEvent.click(button("Add files"));
  choose("bad.log");
  expect(await screen.findByText("compared with bad.log", undefined, { timeout: 3000 })).toBeTruthy();
  expect(screen.getByText(/1 input \+ 1 good run · 2\.0 KB/)).toBeTruthy();
  fireEvent.click(button("Start investigation"));
  await screen.findByText("Started");
  expect(start.mock.calls[0][0].files).toEqual([
    { source: "upload", id: "u-good.log", member: "", good_run: true },
    { source: "upload", id: "u-bad.log", member: "" },
  ]);
});

describe("both logs side by side", () => {
  const show = async (search: string, comparisons = [FOUND]) => {
    vi.spyOn(goodRunApi, "found").mockResolvedValue({ comparisons });
    vi.spyOn(api, "investigation").mockResolvedValue(investigation());
    const compare = vi.spyOn(goodRunApi, "compare").mockResolvedValue(COMPARED);
    render(
      <MemoryRouter initialEntries={[`/investigations/i1/good-run${search}`]}>
        <Routes>
          <Route path="/investigations/:id/good-run" element={<GoodRunPage />} />
        </Routes>
      </MemoryRouter>,
    );
    return compare;
  };
  const texts = () => [...document.querySelectorAll(".gr-at")].map((r) => r.textContent);

  it("puts the agent's numbers on the rows, or its own when the logs are lined up somewhere else", () => {
    const items = itemsOf(COMPARED, FOUND);
    expect(items.map((i) => i.group)).toEqual(["first", "follows", "aside", "not_looked"]);
    const views = viewsOf(COMPARED, items, new Set());
    expect(views.map((v) => v.what)).toEqual(["zero", "row", "first", "row", "gap", "row", "row", "gap", "row", "row", "end"]);
    expect(rowOf(views, items, 0)).toBe(3);
    expect(rowOf(views, items, 3)).toBe(7); // it comes all the time: the gap it is in
    expect(viewsOf(COMPARED, items, "all").filter((v) => v.what === "extra")).toHaveLength(2);
    expect(foundFor([FOUND], `${GOOD}:10`, `${BAD}:21`)).toBeUndefined();
    const own = itemsOf({ ...COMPARED, problem: { ...COMPARED.problem, line: 21 } }, FOUND);
    expect(own.map((i) => i.title)).toEqual(["Pump: start", "Pressure: 90 bar", "Radio: station changed"]);
    const plain = viewsOf(COMPARED, own, new Set());
    expect(plain.some((v) => v.what === "first")).toBe(false);
    // Not with one from before the logs are lined up.
    const early = { ...own[2], good: [], problem: [19] };
    const before = { ...COMPARED, rows: [row({ what: "problem", problem: line(19, -0.5, "Radio: on") }), ...COMPARED.rows] };
    expect(beginAt(viewsOf(before, [early, ...own], new Set()), [early, ...own])).toBe(1);
    expect(beginAt(views, items)).toBe(0);
    expect([gapText([3, 3], true), gapText([3, 9], false), gapText(null, true)]).toEqual([
      "1 line that comes all the time", "7 other lines", "",
    ]);
    expect([clock(0), clock(-0.0001), clock(-0.2584), clock(null)]).toEqual(["+0.000", "+0.000", "−0.258", ""]);
  });

  it("opens at what the agent compared last, and goes through the differences", async () => {
    const compare = await show("");
    expect(await screen.findByText("Difference 1 of 4")).toBeTruthy();
    expect(compare).toHaveBeenCalledWith("i1", `${GOOD}:10`, `${BAD}:20`, { before: 1, after: 60, only: "" });
    expect(texts().slice(0, 4)).toEqual([
      "Lined up here: the brake pedal is pressedChange",
      "10+0.000Pedal: pressedsame20+0.000Pedal: pressed",
      "First difference",
      "↓ here at +0.200, line 1222+0.150Pump: start",
    ]);
    expect(texts()).toContain("11+0.100Valve: open+0.300 s23+0.400Valve: open");
    expect(texts()).toContain("14+0.500Pressure: 90 barno such line");
    expect(screen.getByText(/the clock was set to another time/)).toBeTruthy();
    const ask = screen.getByRole("link", { name: "Ask about this" });
    expect(ask.getAttribute("href")).toBe("/investigations/i1?ask=/inputs/bad.log:22&ask=/inputs/good.log:12");
    fireEvent.click(button("Next difference"));
    fireEvent.click(button("Next difference"));
    expect(screen.getByText("Difference 3 of 4")).toBeTruthy();
    expect(screen.getByText("The radio changes its station.").parentElement?.textContent).toMatch(/Set aside: Another service\./);
    fireEvent.click(button("Next difference"));
    fireEvent.click(button("Next difference"));
    expect(screen.getByText("Difference 1 of 4")).toBeTruthy();
    expect(compare).toHaveBeenCalledTimes(1);
  });

  it("starts at the difference of the link, and compares for longer", async () => {
    const compare = await show(`?good=${GOOD}:10&problem=${BAD}:20&at=${GOOD}:14`);
    expect(await screen.findByText("Difference 2 of 4")).toBeTruthy();
    fireEvent.click(button("Compare until +300 s"));
    await waitFor(() => expect(compare).toHaveBeenLastCalledWith("i1", `${GOOD}:10`, `${BAD}:20`, { before: 1, after: 300, only: "" }));
  });

  it("shows the lines that were left out, of one place or everywhere", async () => {
    await show("");
    const lines = vi.spyOn(goodRunApi, "lines").mockImplementation(async (_, zero, first) =>
      Array.from({ length: 30 }, (_x, i) => line(first + i, i / 10, `${zero.startsWith(GOOD) ? "good" : "bad"} ${first + i}`)),
    );
    fireEvent.click((await screen.findAllByRole("button", { name: /1 line that comes all the time/ }))[1]);
    expect(await screen.findByText("good 13")).toBeTruthy();
    expect(lines).toHaveBeenCalledTimes(1);
    expect(lines).toHaveBeenCalledWith("i1", `${GOOD}:10`, 1, 400);
    fireEvent.click(screen.getByLabelText("Show lines that come all the time"));
    expect(await screen.findByText("bad 21")).toBeTruthy();
  });

  it("says when there is nothing to compare, or why it can't", async () => {
    await show("", []);
    expect(await screen.findByText(/hasn't compared a log with a good run/)).toBeTruthy();
    cleanup();
    vi.spyOn(goodRunApi, "found").mockResolvedValue({ comparisons: [] });
    const compare = await show(`?good=${GOOD}:10&problem=${BAD}:9999`);
    compare.mockRejectedValue(new Error("bad.log has 900 lines."));
    cleanup();
    vi.spyOn(goodRunApi, "compare").mockRejectedValue(new Error("bad.log has 900 lines."));
    render(
      <MemoryRouter initialEntries={[`/investigations/i1/good-run?good=${GOOD}:10&problem=${BAD}:9999`]}>
        <Routes>
          <Route path="/investigations/:id/good-run" element={<GoodRunPage />} />
        </Routes>
      </MemoryRouter>,
    );
    expect((await screen.findByRole("alert")).textContent).toMatch(/^bad\.log has 900 lines\. Line them up/);
  });
});

it("puts a link to both logs into the report, unless the logs are deleted", () => {
  const html = `<p data-good="${GOOD}:10" data-problem="${BAD}:20"></p><p data-good="javascript:1" data-problem="x"></p>`;
  const links = { page: "https://lumina.example/log?at=", compare: "https://lumina.example/investigations/i1/good-run" };
  document.body.innerHTML = html;
  inFrame({ ...links, gone: false });
  const made = [...document.querySelectorAll("a")];
  expect(made.map((a) => [a.textContent, a.target])).toEqual([["Open both logs side by side", "_blank"]]);
  expect(new URL(made[0].href).searchParams.get("problem")).toBe(`${BAD}:20`);
  document.body.innerHTML = html;
  inFrame({ ...links, gone: true });
  expect(document.querySelectorAll("a")).toHaveLength(0);
  document.body.innerHTML = "";
});
