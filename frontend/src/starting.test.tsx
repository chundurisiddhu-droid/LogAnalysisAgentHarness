import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, type Investigation, type InvestigationStatus, type StartProgress, type StartStatus } from "./api";
import { AppShell } from "./components/AppShell";
import { setUserName } from "./identity";
import { InvestigationPage } from "./pages/InvestigationPage";
import { cardText, Flow, overall, stepsOf } from "./starting/flow";
import { follow, isFresh, notFresh, startedHere, unfollow } from "./starting/watch";

const MB = 1024 ** 2;
const progress = (over: Partial<StartProgress> = {}): StartProgress => ({
  step: "index", attempt: 1, seconds: 0, done: 0, total: 0, file: "", lines: 0, logs: true,
  file_count: 2, files: ["main.log", "boot.log"], graph: "v1", queue: null, ...over,
});
const status = (over: Partial<StartProgress> = {}, now: InvestigationStatus = "running", detail = ""): StartStatus => ({
  id: "i1", ticket_key: "BRK-12", title: "Pedal feels soft", status: now, status_detail: detail,
  agent: "rca", input_bytes: 40 * MB, start: progress(over),
});

/** Lets the time pass on the screen, one picture after the other. */
function wait(flow: Flow, ms: number) {
  for (let t = 0; t < ms; t += 20) flow.tick(20);
}
const shown = (flow: Flow) => flow.view().steps.map((s) => s.state);

describe("what the start screen shows", () => {
  it("has the steps of this investigation", () => {
    expect(stepsOf(status())).toEqual(["space", "logs", "index", "graph", "agent"]);
    expect(stepsOf(status({ graph: "" }))).toEqual(["space", "logs", "index", "agent"]);
    expect(stepsOf(status({ logs: false, step: "ticket" }))).toEqual(["space", "ticket", "graph", "agent"]);
  });

  it("shows every step for a moment to who has just started it, and never runs before LUMINA", () => {
    const flow = new Flow(status({ step: "space" }, "preparing"), true);
    wait(flow, 5000);
    expect(flow.step).toBe("space"); // LUMINA is still there
    flow.take(status({ step: "done" }));
    const seen: string[] = [];
    let ms = 0;
    for (; !flow.ready && ms < 20_000; ms += 20) {
      flow.tick(20);
      if (seen.at(-1) !== flow.view().head) seen.push(flow.view().head);
    }
    expect(seen).toEqual([
      "Creating the investigation space",
      "Adding the logs",
      "Indexing the logs",
      "Connecting the code graph",
      "Building the agent",
      "Ready, the agent starts now",
    ]);
    expect(ms).toBeGreaterThan(5000);
    expect(ms).toBeLessThan(9000);
  });

  it("shows anyone else where LUMINA is, without playing it again", () => {
    const flow = new Flow(status({ done: 10 * MB, total: 40 * MB, seconds: 60, file: "main.log" }), false);
    expect(shown(flow)).toEqual(["done", "done", "now", "later", "later"]);
    const view = flow.view();
    expect(view.head).toBe("Indexing the logs");
    expect(view.line).toBe("10 MB of 40 MB · about 3 minutes left");
    expect(view.small).toBe("main.log");
    expect(view.bar).toBe(true);
    expect(flow.part("index")).toBeCloseTo(0.25);
    expect(new Flow(status({ step: "done" }), false).after).toBeGreaterThan(10_000); // it leaves at once
  });

  it("jumps to the current step after the tab was in the background", () => {
    const flow = new Flow(status({ step: "space" }, "preparing"), true);
    flow.take(status({ step: "agent" }));
    flow.tick(60_000);
    expect(flow.step).toBe("agent");
  });

  it("guesses the time that is left only when it can know it", () => {
    const line = (over: Partial<StartProgress>) => new Flow(status({ total: 4000 * MB, ...over }), false).view().line;
    expect(line({ done: 10 * MB, seconds: 20 })).toBe("10 MB of 3.91 GB"); // too early
    expect(line({ done: 2000 * MB, seconds: 7200 })).toBe("1.95 GB of 3.91 GB · about 2 hours left");
    expect(line({ done: 3999 * MB, seconds: 7200 })).toContain("less than a minute left");
    expect(line({ done: 4000 * MB, seconds: 7200 })).toBe("Every line is read. Finishing the index");
  });

  it("says why it waits, and for how long", () => {
    const queue = { places: 6, before: 2, seconds: 61 };
    const flow = new Flow(status({ queue }, "queued"), false);
    wait(flow, 3000);
    expect(flow.view()).toMatchObject({
      mood: "wait",
      head: "Waiting for a free place",
      line: "6 investigations are running. 2 are waiting before this one.",
      small: "Waiting for 1:04",
    });
    expect(flow.part("index")).toBe(0);
    flow.take(status({ queue: { ...queue, before: 0 } }, "queued"));
    expect(flow.view().line).toBe("6 investigations are running. This one is next.");
    flow.take(status({ done: 20 * MB, total: 40 * MB }));
    wait(flow, 1000);
    expect(flow.view().head).toBe("Indexing the logs");
  });

  it("stops where it failed, and goes back when it is tried again", () => {
    const flow = new Flow(status({ step: "space" }, "preparing"), true);
    flow.take(status({ step: "logs" }, "failed", "The server's disk is full."));
    flow.tick(20);
    expect(flow.view()).toMatchObject({
      mood: "stopped",
      head: "The investigation couldn't start",
      line: "The server's disk is full.",
    });
    expect(shown(flow)[1]).toBe("now");
    flow.take(status({ step: "space", attempt: 2 }, "preparing"));
    flow.tick(20);
    expect(flow.view()).toMatchObject({ mood: "go", head: "Creating the investigation space" });
  });

  it("tells the same on the small card", () => {
    expect(cardText(status({ step: "space" }, "preparing")).head).toBe("Creating the investigation space");
    expect(cardText(status({ step: "logs" }, "cancelled", "Cancelled by Asha."))).toEqual({
      head: "The start was cancelled",
      line: "Cancelled by Asha.",
    });
    expect(cardText(status({ step: "done" })).head).toBe("The agent is working");
    // Failed after the agent began: that is the investigation's own story, not the start's.
    expect(cardText(status({ step: "done" }, "failed", "No answer")).head).toBe("The agent is working");
    expect(overall(status({ step: "done" }))).toBe(1);
  });
});

const investigation = (start: StartStatus, over: Partial<Investigation> = {}) =>
  ({
    project_key: "BRK", project_name: "Brakes", ticket_url: null, description: "It does", additional_request: "",
    comment_ids: [], model_id: "m1", model_name: "Demo", started_by: "Asha Rao", mine: true,
    created_at: "2026-12-24T10:00:00Z", updated_at: "2026-12-24T10:00:00Z", file_count: 2, cost: 0,
    cost_missing: false, input_tokens: 0, output_tokens: 0, report_version: null, files: [], missing: [], turns: [],
    question: null, reports: [], graph: null, files_deleted_at: null, ...start, ...over,
  }) as unknown as Investigation;

/** LUMINA's answer; change it and the page sees it at its next question. */
let now: StartStatus;
let over: Partial<Investigation>;

/** The browser of the tests can't animate, so the screen shows only the steps, as with less motion. */
function open(path: string) {
  vi.spyOn(api, "projects").mockResolvedValue([]);
  vi.spyOn(api, "investigations").mockResolvedValue([]);
  vi.spyOn(api, "models").mockResolvedValue([{ id: "m1", name: "Demo" }] as Awaited<ReturnType<typeof api.models>>);
  vi.spyOn(api, "investigation").mockImplementation(async () => investigation(now, over));
  vi.spyOn(api, "startStatus").mockImplementation(async () => now);
  vi.spyOn(api, "events").mockResolvedValue({ events: [], last_id: 0 });
  vi.spyOn(api, "workspace").mockResolvedValue([]);
  vi.spyOn(api, "usage").mockReturnValue(new Promise(() => undefined));
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/" element={<p>The first page</p>} />
          <Route path="/investigations/:id" element={<InvestigationPage />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

const start = () => screen.findByRole("region", { name: "Start of the investigation" });
const conversation = () => screen.queryByRole("region", { name: "Conversation with LUMINA" });
const cards = () => screen.queryByRole("complementary", { name: "Investigations that start" });
const later = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

beforeEach(() => {
  setUserName("Asha Rao");
  now = status();
  over = {};
  vi.stubGlobal("EventSource", class { close() {} });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
});
afterEach(() => {
  cleanup();
  unfollow("i1");
  notFresh("i1");
  localStorage.clear();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the start screen", () => {
  it("is there until the agent works, then the conversation is", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    open("/investigations/i1");
    const box = within(await start());
    expect(box.getByRole("status").textContent).toBe("Indexing the logs");
    expect(box.getByText("Search index").closest("li")!.getAttribute("aria-current")).toBe("step");
    expect(conversation()).toBeNull();
    expect(screen.queryByRole("button", { name: "Hide the side panel" })).toBeNull();
    now = status({ step: "done" });
    await later(4000);
    expect(screen.queryByRole("region", { name: "Start of the investigation" })).toBeNull();
    expect(conversation()).toBeTruthy();
    const asked = vi.mocked(api.startStatus).mock.calls.length;
    await later(4000);
    expect(api.startStatus).toHaveBeenCalledTimes(asked); // nothing more to ask
  });

  it("isn't shown once the agent works, for earlier releases, or when the files are deleted", async () => {
    now = status({ step: "done" });
    open("/investigations/i1");
    await waitFor(() => expect(conversation()).toBeTruthy());
    cleanup();
    now = { ...status(), start: null };
    open("/investigations/i1");
    await waitFor(() => expect(conversation()).toBeTruthy());
    cleanup();
    now = status({}, "failed");
    over = { files_deleted_at: "2026-12-24T11:00:00Z", files_deleted_by: "Asha Rao" };
    open("/investigations/i1");
    await waitFor(() => expect(conversation()).toBeTruthy());
    expect(api.startStatus).not.toHaveBeenCalled();
  });

  it("can be cancelled by who started it, and tried again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const cancel = vi.spyOn(api, "cancel").mockImplementation(async () => {
      now = status({}, "cancelled", "Cancelled by Asha Rao.");
      return { turns: 1 };
    });
    const retry = vi.spyOn(api, "retry").mockImplementation(async () => {
      now = status({ step: "space", attempt: 2 }, "preparing");
      return null;
    });
    open("/investigations/i1");
    const box = within(await start());
    fireEvent.click(box.getByRole("button", { name: "Cancel" }));
    await later(1500);
    expect(cancel).toHaveBeenCalledTimes(1);
    expect(box.getByRole("status").textContent).toBe("The start was cancelled");
    expect(box.getByText("Cancelled by Asha Rao.")).toBeTruthy();
    expect(box.getByRole("link", { name: "New investigation" }).getAttribute("href")).toBe("/new?project=BRK");
    fireEvent.click(box.getByRole("button", { name: "Try again" }));
    await later(1500);
    expect(retry).toHaveBeenCalledWith("i1", null);
    expect(within(await start()).getByRole("status").textContent).toBe("Creating the investigation space");
  });

  it("keeps the reason on the screen when Cancel is refused", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.spyOn(api, "cancel").mockRejectedValue(new ApiError(409, "Nothing is running."));
    open("/investigations/i1");
    const box = within(await start());
    fireEvent.click(box.getByRole("button", { name: "Cancel" }));
    await later(3000);
    expect(box.getByRole("alert").textContent).toBe("Nothing is running.");
    expect((box.getByRole("button", { name: "Cancel" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("can't be cancelled by anyone else, and shows a failed investigation on request", async () => {
    over = { mine: false };
    open("/investigations/i1");
    expect(within(await start()).queryByRole("button", { name: "Cancel" })).toBeNull();
    cleanup();
    now = status({ step: "logs" }, "failed", "Preparing the files failed: the server's disk is full");
    open("/investigations/i1");
    const box = within(await start());
    expect(box.getByRole("status").textContent).toBe("The investigation couldn't start");
    fireEvent.click(box.getByRole("button", { name: "Show the investigation" }));
    expect(conversation()).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Try again" }).length).toBeGreaterThan(0); // in the header
  });

  it("says so when LUMINA can't be reached", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    open("/investigations/i1");
    const box = within(await start());
    vi.mocked(api.startStatus).mockRejectedValue(new TypeError("Failed to fetch"));
    await later(8000);
    expect(box.getByRole("alert").textContent).toMatch(/LUMINA can't be reached/);
  });
});

describe("the small card", () => {
  it("follows an investigation that goes on in the background", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    startedHere("i1");
    expect(isFresh("i1")).toBe(true);
    open("/investigations/i1");
    const box = within(await start());
    expect(cards()).toBeNull(); // not on the page of an investigation
    fireEvent.click(box.getByRole("button", { name: "Continue in the background" }));
    await later(100);
    expect(screen.getByText("The first page")).toBeTruthy();
    expect(isFresh("i1")).toBe(false); // it isn't played again
    expect(within(cards()!).getByRole("status").textContent).toBe("Indexing the logs");
    expect(within(cards()!).getByRole("link").getAttribute("href")).toBe("/investigations/i1");
    now = status({ step: "done" });
    await later(1200);
    expect(within(cards()!).getByRole("status").textContent).toBe("The agent is working");
    await later(31_000);
    expect(cards()).toBeNull();
    expect(localStorage.getItem("lumina.starting")).toBe("[]");
  });

  it("stays when the start failed, until someone hides it", async () => {
    now = status({}, "failed", "The server's disk is full.");
    follow("i1");
    open("/");
    const hide = await screen.findByRole("button", { name: "Hide the card of BRK-12" });
    expect(cards()!.textContent).toContain("BRK-12 · The server's disk is full.");
    fireEvent.click(hide);
    expect(cards()).toBeNull();
  });

  it("goes when the investigation is deleted", async () => {
    follow("i1");
    open("/");
    vi.mocked(api.startStatus).mockRejectedValue(new ApiError(404, "Investigation not found."));
    // Its next question comes a second after the first.
    await waitFor(() => expect(localStorage.getItem("lumina.starting")).toBe("[]"), { timeout: 3000 });
    expect(cards()).toBeNull();
  });
});
