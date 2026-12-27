// The Health page of LUMINA Admin: what works, what failed, how long everything takes (F-50).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import type { HealthFailure, HealthNow, HealthNumber, HealthPart, HealthSpread, HealthTimeline, HealthTimes } from "./api";
import { path } from "./components/health/bits";
import { causesOf } from "./components/health/Failures";
import { whyLonger } from "./components/health/Times";
import { doingNow, fmtMs, fmtSize, inWords, isLonger, listed, partText, roundTime, roundUp, slots, verdict } from "./health";
import { setCompany, setLogin, setUserName } from "./identity";
import { barName, lanesOf } from "./pages/admin/AdminHealthWork";
import { aLogin } from "./testing";

const GB = 1024 ** 3;
const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

const FACTS: Record<string, HealthPart["facts"]> = {
  tracker: { projects: ["Suzuka", "Cluster"], message: "The server refused the login (401).", refused: true, demo: false, ms: null },
  model: { model_id: "m1", others: 1, now_ms: 48_000, day_ms: 14_000, usual_ms: 14_000, failed: 2, problem: "502" },
  disk: { free: 62 * GB, total: 2048 * GB, per_day: 7 * GB, days: 8.9 },
  app: { started: ago(3000), version: "0.35.0", p95_now: 3000, p50: 60, p95: 400 },
  server: { cpu: 31, memory: 58, memory_total: 64 * GB, cores: 16, cpu95: 60, memory95: 70 },
  database: { ms: 4, bytes: 9 * GB },
  sandbox: { engine: "podman", message: "podman can't find the image." },
  graphs: { look: ["Suzuka"], last: ago(600) },
  backup: { at: ago(300), bytes: GB },
  still: { count: 1, minutes: 25.2, id: "i1", title: "No sound", doing: "tool", name: "run_python" },
  wait: { count: 2, minutes: 45, places: 6 },
  failed: { count: 3 },
  work: { running: 2, waiting: 0 },
};
const part = (kind: string, state: HealthPart["state"] = "ok", over: Partial<HealthPart> = {}) => ({
  id: kind, kind, name: "", state, since: ago(90), used: true, facts: FACTS[kind],
  hours: Array.from({ length: 24 }, (_, i) => (i > 21 && state === "fail" ? ("fail" as const) : ("ok" as const))), ...over,
});
const spread = (p50: number | null, count = 200): HealthSpread => ({
  count, p50, p95: p50 && p50 * 2, p99: p50 && p50 * 3, longest: p50 && p50 * 4,
});
const number = (key: string, group: HealthNumber["group"], over: Partial<HealthNumber> = {}): HealthNumber => ({
  key, group, name: "", count: 200, errors: 0, now: spread(1000), before: spread(1000), trend: [], tokens_per_second: null,
  read_p95: null, cached_share: null, limited: 0, ...over,
});
const failure = (id: number, over: Partial<HealthFailure> = {}): HealthFailure => ({
  id, investigation_id: `i${id}`, title: `Problem ${id}`, ticket_key: `SUZ-${id}`, project_name: "Suzuka", model_name: "Model B",
  reason: "model", error: "Timeout", by: "Asha", at: ago(id * 10), kind: "start", status: "failed", can: true, ...over,
});
const edges = (n: number) => Array.from({ length: n + 1 }, (_, i) => new Date(2026, 11, 21 + i).toISOString());

let now: HealthNow;
let server: Record<string, unknown>;
let calls: { what: string; body: unknown }[];

beforeEach(() => {
  now = {
    checked_at: ago(2),
    parts: [
      part("tracker", "fail", { id: "tracker:t1", name: "Company Jira" }),
      part("model", "warn", { id: "model:m1", name: "Model B" }),
      part("disk"),
      part("sandbox", "off"),
    ],
    running: [
      { id: "i9", title: "No sound", ticket_key: "SUZ-9", project_name: "Suzuka", test_run: false, seconds: 840, doing: "model", name: "Model B", step_seconds: 62 },
    ],
    waiting: 0,
    places: 6,
    days: [
      { done: 18, failed: 5, p50: 25 * 60_000, longest_wait: 400_000 },
      { done: 15, failed: 0, p50: 20 * 60_000, longest_wait: null },
    ],
    again: [],
  };
  calls = [];
  server = {
    "GET /admin/session": { role: "lumina_admin", actor: "Bench tester", expires_at: "", by_password: true, login_id: "bench", shared: false },
    "GET /admin/company-sign-in": { mode: "off" },
    "GET /auth/session": { company: false },
    "GET /admin/home": { health: [], needs: [], projects: [], this_week: 0, running: 0 },
    "GET /admin/projects": [{ id: "p1", key: "SUZ", name: "Suzuka" }],
    "GET /admin/health/parts/model%3Am1/chart": [{ at: ago(60), value: 14_000 }, { at: ago(1), value: 48_000 }],
    "POST /admin/health/check": {},
    "POST /admin/health/try-again": { count: 1, problems: [] },
    "PATCH /admin/models/m1": {},
    "POST /admin/trackers/t1/test": { ok: false, message: "The server refused the login (401)." },
    "GET /admin/health/limits": {
      limits: { disk_days: 14, model_slower: 3, still_minutes: 20, wait_minutes: 30, failed_in_an_hour: 3, page_seconds: 2, memory_percent: 90, backup_days: 2 },
      choices: {
        disk_days: [7, 14, 30], model_slower: [2, 3, 5], still_minutes: [10, 20, 60], wait_minutes: [15, 30, 120],
        failed_in_an_hour: [1, 3, 5], page_seconds: [1, 2, 5], memory_percent: [80, 90, 95], backup_days: [1, 2, 7, 0],
      },
    },
    "PUT /admin/health/limits": {},
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    const at = new URL(String(url), "http://lumina.test");
    const what = `${init?.method ?? "GET"} ${at.pathname.replace("/api/v1", "")}`;
    calls.push({ what: what + at.search, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const said = what === "GET /admin/health" ? now : server[what];
    return new Response(JSON.stringify(said ?? { detail: `Not in the test: ${what}` }), { status: said ? 200 : 404 });
  });
  setUserName("Ana M");
  setCompany(null);
  setLogin(aLogin());
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
  setLogin(null);
  setUserName(null);
  setCompany(undefined);
});

function open(at: string) {
  window.history.pushState({}, "", at);
  render(<App />);
}
const sent = (what: string) => calls.filter((c) => c.what.startsWith(what));

describe("the words and numbers", () => {
  it("shows times and sizes as short as possible", () => {
    expect([0.4, 4, 80, 600, 48_000, 150_000, 1_500_000, 69 * 60_000, 95 * 60_000, null].map(fmtMs)).toEqual([
      "0.4 ms", "4.0 ms", "80 ms", "600 ms", "48 s", "2.5 min", "25 min", "69 min", "1 h 35 min", "",
    ]);
    expect([1000, 48_000, 90 * 60_000].map(inWords)).toEqual(["1.0 seconds", "48 seconds", "1 h 30 min"]);
    expect([62 * GB, 1.5 * GB, 2048 * GB].map(fmtSize)).toEqual(["62 GB", "1.5 GB", "2 TB"]);
    expect([["A"], ["A", "B"], ["A", "B", "C"]].map(listed)).toEqual(["A", "A and B", "A, B and C"]);
    expect([3, 11, 47, 100].map(roundUp)).toEqual([4, 20, 60, 100]);
    expect(roundTime(48_000)).toBe(60_000);
  });

  it("has words for every kind of part, broken or not", () => {
    for (const kind of Object.keys(FACTS)) {
      for (const state of ["ok", "warn", "fail", "off"] as const) {
        const t = partText(part(kind, state));
        const said = Object.values(t).flatMap((v) => (typeof v === "string" ? v : v ? [v.text, v.to] : []));
        expect(said.join(" "), `${kind} ${state}`).not.toMatch(/undefined|NaN|null|\[object/);
        expect(t.lead, `${kind} ${state}`).toBeTruthy();
      }
    }
    expect(partText(part("disk", "warn")).title).toBe("The disk is full in about 9 days");
    expect(partText(part("model", "fail", { name: "Model B" })).text).toMatch(/the LLM proxy answered with an error \(502\)/);
    expect(partText(part("still", "warn")).title).toBe("“No sound” shows no step for 25 minutes");
    expect(partText(part("still", "warn")).text).toBe("It runs a Python script.");
  });

  it("says in one line how it is", () => {
    expect(verdict(now.parts)).toBe("1 part doesn't work, 1 needs a look. Everything else works.");
    expect(verdict([part("disk"), part("sandbox", "off")])).toBe("Everything works.");
    expect(verdict([part("disk", "warn"), part("model", "warn")])).toBe("2 parts need a look. Everything else works.");
    expect(doingNow({ doing: "index", name: "", step_seconds: 3 })).toBe("Indexes the logs");
    expect(doingNow({ doing: "tool", name: "run_python", step_seconds: 120 })).toBe("Runs a Python script, 2.0 min");
  });

  it("names the hours and the days below a chart", () => {
    const week = slots(edges(7)).map((s) => s.label);
    expect(week).toEqual(["Mon 21", "Tue 22", "Wed 23", "Thu 24", "Fri 25", "Sat 26", "Today"]);
    const month = slots(edges(30)).map((s) => s.label);
    expect(month.filter(Boolean)).toHaveLength(6);
    const hours = Array.from({ length: 26 }, (_, i) => new Date(2026, 11, 27, i).toISOString());
    expect(slots(hours).map((s) => s.label).filter(Boolean)[0]).toBe("04:00");
  });

  it("calls something longer only with enough values", () => {
    const more = { now: spread(2000), before: spread(1000) };
    expect(isLonger(number("a", "tools", more), "p99")).toBe(true);
    expect(isLonger(number("a", "tools", { now: spread(2000, 50), before: spread(1000) }), "p99")).toBe(false);
    expect(isLonger(number("a", "tools"), "p50")).toBe(false);
  });

  it("draws a gap where nothing was measured", () => {
    expect(path([[0, 1], [1, 2], null, [3, 4]])).toBe("M0.00 1.00L1.00 2.00M3.00 4.00");
  });

  it("puts each reason together, and each model by itself", () => {
    const list = [failure(1), failure(2, { model_name: "Model A" }), failure(3), failure(4, { reason: "files", model_name: "Model A" })];
    expect(causesOf(list).map((c) => [c.reason, c.model, c.list.length])).toEqual([["model", "Model B", 2], ["model", "Model A", 1], ["files", "", 1]]);
  });
});

describe("Now", () => {
  it("shows what doesn't work first, what runs, and the last 24 hours", async () => {
    open("/admin/health");
    expect(await screen.findByText("Company Jira doesn't let LUMINA in")).toBeTruthy();
    expect(screen.getByText("1 part doesn't work, 1 needs a look. Everything else works.")).toBeTruthy();
    expect(screen.getByRole("link", { name: /^Now\s*2$/ })).toBeTruthy();
    expect(screen.getByText(/An answer takes 48 seconds, usually 14 seconds\./)).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Disk\s*62 GB of 2 TB are free$/ })).toBeTruthy();
    expect(screen.getByText("1 of 6 places busy, nobody waits")).toBeTruthy();
    expect(screen.getByText("Waits 62 s for Model B")).toBeTruthy();
    expect(screen.getByRole("link", { name: "See them" }).getAttribute("href")).toBe("/admin/health/failed?days=1");
    expect(screen.getByRole("img", { name: /In 2 of the last 24 hours it didn't work/ })).toBeTruthy();
  });

  it("says what to do, tests it, and goes to where it is repaired", async () => {
    open("/admin/health?part=tracker%3At1");
    const dialog = await screen.findByRole("dialog", { name: "Company Jira" });
    expect(within(dialog).getByText(/Suzuka and Cluster can't fetch tickets/)).toBeTruthy();
    expect(within(dialog).getByText(/LUMINA doesn't try it by itself/)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Test now" }));
    expect((await within(dialog).findByRole("status")).textContent).toMatch(/refused the login \(401\)\. \(/);
    server["GET /admin/trackers"] = [];
    fireEvent.click(within(dialog).getByRole("button", { name: "Open Jira and RTC" }));
    await waitFor(() => expect(window.location.pathname).toBe("/admin/trackers"));
  });

  it("switches a slow model off, unless it is the only one", async () => {
    open("/admin/health?part=model%3Am1");
    const dialog = await screen.findByRole("dialog", { name: "Model B" });
    expect(await within(dialog).findByRole("img", { name: "Time for an answer (p50): now 48 s" })).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Switch it off" }));
    expect(await within(dialog).findByText(/Model B is switched off/)).toBeTruthy();
    expect(sent("PATCH")[0].body).toEqual({ enabled: false });
    cleanup();
    now.parts[1].facts = { ...FACTS.model, others: 0 };
    open("/admin/health?part=model%3Am1");
    const only = await screen.findByRole("dialog", { name: "Model B" });
    expect(within(only).queryByRole("button", { name: "Switch it off" })).toBeNull();
  });

  it("offers to try again what failed because of a part that works again", async () => {
    now.again = [{ part_id: "model:m1", name: "Model B", kind: "model", investigations: ["i1", "i2"] }];
    server["POST /admin/health/try-again"] = { count: 2, problems: [] };
    open("/admin/health");
    expect(await screen.findByText("Model B works again.")).toBeTruthy();
    now = { ...now, again: [] };
    fireEvent.click(screen.getByRole("button", { name: "Try all 2 again" }));
    expect(await screen.findByText("All 2 run again.")).toBeTruthy();
    expect(sent("POST /admin/health/try-again")[0].body).toEqual({ investigation_ids: ["i1", "i2"] });
    await waitFor(() => expect(screen.queryByText("Model B works again.")).toBeNull());
  });

  it("looks again when asked, and by itself only while someone sees it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      open("/admin/health");
      await screen.findByText("Company Jira doesn't let LUMINA in");
      const before = sent("GET /admin/health").length;
      const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
      vi.advanceTimersByTime(61_000);
      expect(sent("GET /admin/health")).toHaveLength(before);
      hidden.mockReturnValue(false);
      vi.advanceTimersByTime(31_000);
      await waitFor(() => expect(sent("GET /admin/health").length).toBe(before + 1));
      fireEvent.click(screen.getByRole("button", { name: "Check now" }));
      await waitFor(() => expect(sent("POST /admin/health/check")).toHaveLength(1));
    } finally {
      vi.useRealTimers();
    }
  });

  it("asks from when on to warn", async () => {
    open("/admin/health");
    await screen.findByText("Company Jira doesn't let LUMINA in");
    fireEvent.click(screen.getByRole("button", { name: "When to warn" }));
    const dialog = await screen.findByRole("dialog", { name: "When to warn" });
    const backup = await within(dialog).findByLabelText(/The last backup of the database/);
    expect(within(backup).getAllByRole("option").map((o) => o.textContent)).toEqual(["1 day", "2 days", "7 days", "Never warn"]);
    fireEvent.change(backup, { target: { value: "0" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(sent("PUT")[0].body).toMatchObject({ backup_days: 0, disk_days: 14 });
  });
});

describe("What failed", () => {
  beforeEach(() => {
    server["GET /admin/health/failures"] = {
      edges: edges(7),
      parts: Array.from({ length: 7 }, (_, i) => ({ done: 10, failed: i === 6 ? 5 : 0 })),
      now: { done: 70, failed: 5 },
      before: { done: 88, failed: 2 },
      failures: [
        ...[1, 2, 3].map((n) => failure(n)),
        failure(4, { status: "running", can: false }),
        failure(5, { reason: "files", error: "a.zip has a password", can: false }),
      ],
      tool_errors: 12, time_limits: 1, tags: 0, downloads: 2,
    };
  });

  it("puts the reasons together and tries them again", async () => {
    open("/admin/health/failed");
    expect(await screen.findByText("5 of 75 failed, 2 of 90 in the 7 days before.")).toBeTruthy();
    const cause = screen.getByRole("button", { name: /^Model B gave no answer/ });
    expect(cause.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByText("Runs again")).toBeTruthy();
    expect(screen.getByText(/Model B still is slow/)).toBeTruthy();
    expect(screen.getAllByRole("link", { name: /^Where it stopped/ })[0].getAttribute("href")).toBe("/admin/health/work/1");
    fireEvent.click(screen.getByRole("button", { name: "Try again: Problem 2" }));
    await waitFor(() => expect(screen.getAllByText("Runs again")).toHaveLength(2));
    expect(screen.getByRole("button", { name: "Try all 2 again" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /^A file couldn't be opened/ }));
    expect(screen.getByText(/a\.zip has a password/)).toBeTruthy();
    expect(screen.queryByText("Problem 1")).toBeNull();
  });

  it("asks for another time and project, and keeps them on the other tabs", async () => {
    open("/admin/health/failed");
    await screen.findByText(/^5 of 75 failed/);
    fireEvent.click(screen.getByRole("button", { name: "30 days" }));
    fireEvent.change(await screen.findByLabelText("Project"), { target: { value: "p1" } });
    await waitFor(() => expect(sent("GET /admin/health/failures").at(-1)!.what).toMatch(/days=30.*project_id=p1/));
    expect(screen.getByRole("link", { name: "All numbers" }).getAttribute("href")).toBe("/admin/health/numbers?days=30&project=p1");
  });
});

const TIMES: HealthTimes = {
  done: 80,
  steps: [
    { step: "wait", now: 400_000, before: 5000 },
    { step: "index", now: 300_000, before: 100_000 },
    { step: "model", now: 600_000, before: 590_000 },
  ],
  logs: [
    { name: "", now: 3 * GB, before: 2 * GB },
    { name: "Suzuka", now: 6 * GB, before: 2 * GB },
  ],
  longest: [{ id: 7, title: "No sound", ticket_key: null, agent: "rca", model_name: "Model B", total_ms: 69 * 60_000 }],
  numbers: [
    number("whole", "work", { now: spread(25 * 60_000, 80), before: spread(18 * 60_000, 90) }),
    number("wait", "work", { now: spread(1000, 80), before: spread(1000, 90) }),
    number("model:Model B", "models", { name: "Model B", count: 210, errors: 10, trend: [1, null, 3], tokens_per_second: 40.4, read_p95: 78_000, cached_share: 0.64, limited: 3 }),
    number("tool:run_python", "tools", { name: "run_python" }),
    number("web", "lumina"),
  ],
};

describe("How long it takes", () => {
  it("shows the times in short, the steps, and why it took longer", async () => {
    server["GET /admin/health/times"] = TIMES;
    open("/admin/health/times?days=7");
    const tiles = await screen.findByRole("region", { name: "In short" });
    expect(tiles.textContent).toContain("Usual time for one (p50)25 min18 min in the 7 days before");
    expect(tiles.textContent).toContain("a hint, only 80 were done");
    expect(whyLonger(TIMES)).toBe("Indexes the logs: 5.0 min instead of 1.7 min. Suzuka has larger logs: 6 GB for each investigation, 2 GB before.");
    expect(screen.getByText(whyLonger(TIMES))).toBeTruthy();
    expect(screen.getByRole("link", { name: /No sound/ }).getAttribute("href")).toBe("/admin/health/work/7");
    expect(within(screen.getByRole("region", { name: "Models" })).getAllByRole("cell").map((c) => c.textContent)).toEqual(["200", "1.0 s", "2.0 s", "3.0 s", "10", ""]);
  });
});

describe("All numbers", () => {
  it("shows a chosen line as a chart", async () => {
    server["GET /admin/health/numbers"] = {
      edges: edges(7),
      numbers: TIMES.numbers,
      server: [{ kind: "busy", full: 6, now: 3, p95: 5.4, most: 6, trend: [1, 2] }],
    };
    server["GET /admin/health/numbers/chart"] = { edges: edges(7), parts: Array.from({ length: 7 }, () => spread(1000, 5)) };
    open("/admin/health/numbers");
    expect(await screen.findByRole("heading", { name: "Whole investigation" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Pages and API" }));
    expect(await screen.findByRole("heading", { name: "Pages and API" })).toBeTruthy();
    await waitFor(() => expect(sent("GET /admin/health/numbers/chart").at(-1)!.what).toContain("key=web"));
    const tokens = screen.getByRole("region", { name: "Tokens" });
    expect(within(tokens).getAllByRole("cell").map((c) => c.textContent)).toEqual(["40", "78k", "64 %", "3"]);
    expect(within(screen.getByRole("region", { name: "Server" })).getByRole("rowheader").textContent).toBe("Busy places of 6");
  });
});

describe("one investigation as a timeline", () => {
  const bar = (lane: string, start_ms: number, ms: number, name = "", agent = "main", failed = false) => ({ lane, start_ms, ms, name, agent, failed });
  const work: HealthTimeline = {
    investigation_id: "i7", title: "No sound", ticket_key: "SUZ-7", project_name: "Suzuka", agent: "rca_fta", model_name: "Model B",
    by: "Asha", start: ago(100), kind: "start", reason: "", error: "",
    took: { total: 69 * 60_000, wait: 0, files: 60_000, index: 0, model: 50 * 60_000, tools: 60_000, report: 60_000 },
    usual: { total: { p50: 25 * 60_000, p95: 40 * 60_000 }, model: { p50: 12 * 60_000, p95: 20 * 60_000 } },
    bars: [
      bar("files", 0, 60_000), bar("model", 60_000, 50 * 60_000, "Model B"), bar("model", 70_000, 9000, "Model B", "log-reader"),
      bar("tools", 80_000, 60_000, "run_python", "main", true), bar("report", 90_000, 60_000, "submit_report"),
    ],
  };

  it("has a lane for each step and each agent", () => {
    expect(lanesOf(work).map((l) => l.name)).toEqual(["Files", "Model", "Main agent", "log-reader", "Tools", "Report"]);
    expect(work.bars.map(barName)).toEqual(["Fetches and unpacks files", "Answer of Model B", "Answer of Model B", "Runs a Python script", "Hands in the report"]);
    const many = { ...work, bars: Array.from({ length: 9 }, (_, i) => bar("model", i, 5, "Model B", `helper-${i}`)) };
    expect(lanesOf(many).map((l) => l.name).slice(-2)).toEqual(["helper-4", "4 more"]);
  });

  it("says which step took longer than usual", async () => {
    server["GET /admin/health/work/7"] = work;
    open("/admin/health/work/7");
    expect(await screen.findByText("It took 69 min. Similar ones take 25 min.")).toBeTruthy();
    expect(screen.getByText("Most of the extra time: the model thinks, 50 min, usually 12 min.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open the investigation" }).getAttribute("href")).toBe("/investigations/i7");
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(window.location.pathname).toBe("/admin/health"));
  });

  it("says why it stopped", async () => {
    server["GET /admin/health/work/8"] = { ...work, reason: "model", error: "APITimeoutError: Request timed out.", usual: {} };
    open("/admin/health/work/8");
    expect(await screen.findByText("It stopped after 69 min")).toBeTruthy();
    expect(screen.getByText("Model B gave no answer. LUMINA waited, and tried it several times.")).toBeTruthy();
    expect(screen.getByText("APITimeoutError: Request timed out.")).toBeTruthy();
  });
});
