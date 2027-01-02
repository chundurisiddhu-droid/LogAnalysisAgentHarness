import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, type Investigation, type Redirect, type TraceEvent } from "./api";
import { AppShell } from "./components/AppShell";
import { setUserName } from "./identity";
import { InvestigationPage } from "./pages/InvestigationPage";

let id = 0;
const ev = (kind: string, data: Record<string, unknown>, turn_id: number | null = 1): TraceEvent => ({
  id: ++id, turn_id, kind, data, created_at: new Date(Date.now() - 4000).toISOString(),
});
const atWork = () => [
  ev("turn_queued", { number: 1, kind: "start", by: "Ana", model: "m" }),
  ev("turn_started", { number: 1, model: "m", kind: "start" }),
  ev("tool_call", { n: 12, name: "graph_neighbors", args: { ref: "Audio" } }),
];
const message = (text = "Look at audio") =>
  ev("redirect", { id: "r1", kind: "message", author: "Ana", text, turn: 1 });
const stopped = () => ev("redirect", { id: "r2", kind: "stop", author: "Ana", text: "", turn: 1 });

const investigation = (over: Partial<Investigation> = {}) =>
  ({
    id: "i1", project_key: "IVI", project_name: "Infotainment", ticket_key: "IVI-1", ticket_url: null,
    title: "No sound", description: "No sound after a call", additional_request: "", comment_ids: [], status: "running",
    status_detail: "", agent: "rca", model_id: "m1", model_name: "Demo", started_by: "Ana", mine: true,
    created_at: "2026-09-01T10:00:00Z", updated_at: "2026-09-01T10:00:00Z", input_bytes: 2048, file_count: 3,
    cost: 1, cost_missing: false, input_tokens: 1, output_tokens: 1, report_version: null, files: [], missing: [],
    turns: [], question: null, reports: [], graph: null, files_deleted_at: null, files_deleted_by: null, ...over,
  }) as unknown as Investigation;

/** Opens the page; the function that comes back adds live events. */
async function open(events: TraceEvent[], over: Partial<Investigation> = {}) {
  const sources: { onmessage?: (m: { data: string }) => void }[] = [];
  vi.stubGlobal("EventSource", class {
    onmessage?: (m: { data: string }) => void;
    constructor() {
      sources.push(this);
    }
    close() {}
  });
  vi.spyOn(api, "projects").mockResolvedValue([]);
  vi.spyOn(api, "investigations").mockResolvedValue([]);
  vi.spyOn(api, "models").mockResolvedValue([{ id: "m1", name: "Demo" }] as Awaited<ReturnType<typeof api.models>>);
  vi.spyOn(api, "investigation").mockResolvedValue(investigation(over));
  vi.spyOn(api, "events").mockResolvedValue({ events, last_id: events.at(-1)?.id ?? 0 });
  vi.spyOn(api, "usage").mockReturnValue(new Promise(() => undefined));
  render(
    <MemoryRouter initialEntries={["/investigations/i1"]}>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/investigations/:id" element={<InvestigationPage />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  await screen.findAllByText(/^(Working|Worked) · turn/);
  await waitFor(() => expect(sources.length).toBeGreaterThan(0));
  return (...more: TraceEvent[]) => more.forEach((e) => sources.at(-1)?.onmessage?.({ data: JSON.stringify(e) }));
}

beforeEach(() => setUserName("Ana"));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const button = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;
const no = (name: string | RegExp) => expect(screen.queryByRole("button", { name })).toBeNull();
const box = () => screen.getByLabelText("Message to LUMINA") as HTMLTextAreaElement;
const done = {} as Redirect;

describe("While LUMINA works, who started it", () => {
  it("sends a message that waits for the current step, and can take it back", async () => {
    const redirect = vi.spyOn(api, "redirect").mockResolvedValue({ redirect: done, turn: null });
    const send = vi.spyOn(api, "sendMessage");
    const live = await open(atWork());
    expect(box().placeholder).toBe("Redirect LUMINA after this step…");
    expect(screen.queryByLabelText("Model for the next turn")).toBeNull();
    fireEvent.change(box(), { target: { value: " Look at audio " } });
    fireEvent.click(button("Send"));
    await waitFor(() => expect(redirect).toHaveBeenCalledWith("i1", "Look at audio"));
    expect(send).not.toHaveBeenCalled();
    await waitFor(() => expect(box().value).toBe(""));

    live(message());
    expect((await screen.findByText("Not read yet.")).parentElement?.textContent).toMatch(
      /^Not read yet\. LUMINA reads this after its current step \(#12 graph_neighbors, \d+ s\)\.$/,
    );
    fireEvent.change(box(), { target: { value: "and this" } });
    const back = vi.spyOn(api, "takeBack").mockRejectedValueOnce(new Error("LUMINA has read this already."));
    fireEvent.click(button("Take back"));
    expect((await screen.findByRole("alert")).textContent).toBe("LUMINA has read this already.");
    expect(box().value).toBe("and this");
    back.mockResolvedValue(done);
    fireEvent.click(button("Take back"));
    await waitFor(() => expect(box().value).toBe("Look at audio\nand this"));
    expect(back).toHaveBeenCalledWith("i1", "r1");
    live(ev("redirect_state", { id: "r1", kind: "message", state: "taken_back", by: "Ana" }));
    await waitFor(() => expect(screen.queryByText("Not read yet.")).toBeNull());
  });

  it("sees which model works, also when the next message is for another one", async () => {
    const turn = (number: number, status: string, model_name: string) => ({ id: number, number, status, model_name });
    const model = () => document.querySelector(".dock-model")?.textContent;
    const turns = (...list: ReturnType<typeof turn>[]) => list as unknown as Investigation["turns"];
    await open(atWork(), { model_name: "Fast", turns: turns(turn(1, "running", "Large"), turn(2, "queued", "Fast")) });
    expect(screen.queryByLabelText("Model for the next turn")).toBeNull();
    expect(model()).toBe("Model Large");
    cleanup();
    await open(atWork(), { status: "waiting", model_name: "Fast", turns: turns(turn(1, "done", "Large"), turn(2, "waiting", "Fast")) });
    expect(model()).toBe("Model Fast");
    cleanup();
    // Nothing runs: the picker has the name.
    await open(atWork(), { status: "completed", turns: turns(turn(1, "done", "Large")) });
    expect(model()).toBeUndefined();
    expect(screen.getByLabelText("Model for the next turn")).toBeTruthy();
  });

  it("sees that LUMINA has read it, and what it does then", async () => {
    await open([
      ...atWork(),
      message(),
      ev("tool_result", { n: 12, name: "graph_neighbors" }),
      ev("redirect_state", { id: "r1", kind: "message", state: "read", after: 12 }),
      ev("model_call", { model: "m", agent: "main", text: "I look at audio now.", tool_calls: ["log_search"] }),
      ev("tool_call", { n: 13, name: "log_search", args: { pattern: "focus" } }),
    ]);
    expect(screen.getByText("LUMINA read this after step #12.")).toBeTruthy();
    expect(screen.getByText("I look at audio now.")).toBeTruthy();
    expect(screen.getByText("Working · turn 1, continued")).toBeTruthy();
    no("Take back");
  });

  it("stops the search, gets the report, and may go on searching until LUMINA has read it", async () => {
    const stop = vi.spyOn(api, "stopAndReport").mockRejectedValueOnce(new Error("Infotainment is locked."));
    const live = await open(atWork());
    fireEvent.click(button("Stop and write report"));
    expect((await screen.findByRole("alert")).textContent).toBe("Infotainment is locked.");
    stop.mockResolvedValue(done);
    fireEvent.click(button("Stop and write report"));
    await waitFor(() => expect(stop).toHaveBeenCalledTimes(2));
    live(stopped());
    expect((await screen.findByText("Waiting.")).parentElement?.textContent).toMatch(/LUMINA stops after its current step/);
    expect(button("Stopping…").disabled).toBe(true);
    expect(screen.getByText("LUMINA stops after this step, then writes the report…")).toBeTruthy();
    expect(box().placeholder).toBe("Add something for the report…");
    const back = vi.spyOn(api, "takeBack").mockResolvedValue(done);
    fireEvent.click(button("Keep searching"));
    await waitFor(() => expect(back).toHaveBeenCalledWith("i1", "r2"));
    expect(box().value).toBe("");
    live(ev("tool_result", { n: 12, name: "graph_neighbors" }), ev("redirect_state", { id: "r2", kind: "stop", state: "read", after: 12 }));
    expect(await screen.findByText("LUMINA stopped searching after step #12.")).toBeTruthy();
    expect(button("Writing report…").disabled).toBe(true);
    live(
      ev("report", { version: 1, label: "hypothesis", root_cause: "a", summary: "s", stopped_by: "Ana", not_checked: ["The audio logs"] }),
      ev("message", { role: "agent", author: "LUMINA", text: "Report v1 is ready.", turn: 1 }),
      ev("turn_finished", { number: 1, status: "done" }),
    );
    const left = within(await screen.findByRole("region", { name: "Not checked" }));
    expect(left.getByRole("heading").textContent).toBe("Not checked, because Ana stopped the search");
    expect(left.getByText("The audio logs")).toBeTruthy();
  });

  it("doesn't have to wait for a sub-agent", async () => {
    const live = await open([...atWork().slice(0, 2), ev("tool_call", { n: 2, name: "task", args: {} }), message()]);
    expect(screen.getByText("Not read yet.").parentElement?.textContent).toBe(
      "Not read yet. LUMINA reads this when its sub-agent is done. It has worked for less than a minute.",
    );
    const hurry = vi.spyOn(api, "dontWait").mockResolvedValue(done);
    fireEvent.click(button("Don't wait"));
    await waitFor(() => expect(hurry).toHaveBeenCalledWith("i1", "r1"));
    live(ev("redirect_state", { id: "r1", kind: "message", state: "dont_wait", by: "Ana" }));
    expect(await screen.findByText(/The sub-agent is stopping\. LUMINA reads this right after that\./)).toBeTruthy();
    no("Don't wait");
    expect(button("Take back")).toBeTruthy();
  });

  it("has one button: Cancel, and Send as soon as there is something to send", async () => {
    const redirect = vi.spyOn(api, "redirect").mockResolvedValue({ redirect: done, turn: null });
    await open(atWork());
    expect(screen.getAllByRole("button", { name: "Cancel turn" })).toHaveLength(1); // not on top as well
    expect(button("Cancel turn").textContent).toBe("Cancel");
    no("Send");
    fireEvent.change(box(), { target: { value: "  " } });
    no("Send");
    fireEvent.change(box(), { target: { value: "Look at audio" } });
    no("Cancel turn");
    fireEvent.click(button("Send"));
    await waitFor(() => expect(box().value).toBe(""));
    expect(redirect).toHaveBeenCalledTimes(1);
    // The second click of a double click on Send lands on Cancel.
    fireEvent.click(button("Cancel turn"), { detail: 2 });
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(button("Cancel turn"), { detail: 1 });
    expect(screen.getByRole("dialog", { name: "Cancel this turn?" })).toBeTruthy();
  });

  it("doesn't ask about the next turn when this one ends before the answer", async () => {
    const live = await open(atWork());
    fireEvent.click(button("Cancel turn"));
    expect(screen.getByRole("dialog", { name: "Cancel this turn?" })).toBeTruthy();
    vi.mocked(api.investigation).mockResolvedValue(investigation({ status: "completed" }));
    live(ev("turn_finished", { number: 1, status: "done" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(button("Send").disabled).toBe(true);
    vi.mocked(api.investigation).mockResolvedValue(investigation({ status: "running" }));
    live(ev("turn_started", { number: 2, model: "m", kind: "message" }, 2));
    await waitFor(() => expect(button("Cancel turn")).toBeTruthy());
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("can cancel while LUMINA waits for an answer", async () => {
    const cancel = vi.spyOn(api, "cancel").mockRejectedValueOnce(new Error("Nothing is running.")).mockResolvedValue({ turns: 1 });
    const question = { id: "q1", questions: [{ text: "Was it asleep?", why: "", options: ["Yes"], multi_select: false, allow_text: true, assumption: "Yes" }] };
    await open(atWork(), { status: "waiting", question } as unknown as Partial<Investigation>);
    expect(screen.queryByLabelText("Message to LUMINA")).toBeNull();
    fireEvent.click(button("Cancel turn"));
    const dialog = () => within(screen.getByRole("dialog", { name: "Cancel this turn?" }));
    // Nothing has to be stopped, so there is no report to offer.
    expect(dialog().queryByRole("button", { name: "Stop and write report" })).toBeNull();
    fireEvent.click(dialog().getByRole("button", { name: "Don't cancel" }));
    expect(cancel).not.toHaveBeenCalled();
    fireEvent.click(button("Cancel turn"));
    fireEvent.click(dialog().getByRole("button", { name: "Cancel turn" }));
    expect(await screen.findByText("Nothing is running.")).toBeTruthy();
    expect(cancel).toHaveBeenCalledWith("i1");
  });

  it("is asked before a cancel, and can take the report instead", async () => {
    const cancel = vi.spyOn(api, "cancel").mockResolvedValue({ turns: 1 });
    const stop = vi.spyOn(api, "stopAndReport").mockResolvedValue(done);
    const live = await open(atWork());
    fireEvent.click(button("Cancel turn"));
    const dialog = () => within(screen.getByRole("dialog", { name: "Cancel this turn?" }));
    fireEvent.click(dialog().getByRole("button", { name: "Keep working" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(button("Cancel turn"));
    fireEvent.click(dialog().getByRole("button", { name: "Stop and write report" }));
    await waitFor(() => expect(stop).toHaveBeenCalledWith("i1"));
    expect(cancel).not.toHaveBeenCalled();
    fireEvent.click(button("Cancel turn"));
    fireEvent.click(dialog().getByRole("button", { name: "Cancel turn" }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith("i1"));
    live(ev("cancel_requested", { by: "Ana" }, null));
    await waitFor(() => expect(button("Cancelling…").disabled).toBe(true));
    expect(screen.getByText("LUMINA ends after this step…")).toBeTruthy();
    // What is written now is for the next turn, and so is what LUMINA hasn't read.
    live(message());
    expect(await screen.findByText(/LUMINA reads this when it works again\./)).toBeTruthy();
    no("Stop and write report");
    expect(screen.getByLabelText("Model for the next turn")).toBeTruthy();
  });
});

describe("Everyone else", () => {
  it("reads along, and their message waits for the end of the turn", async () => {
    setUserName("Ben");
    const send = vi.spyOn(api, "sendMessage").mockResolvedValue({} as Awaited<ReturnType<typeof api.sendMessage>>);
    await open(
      [...atWork(), message(), ev("message", { role: "user", author: "Ben", text: "Also after a missed call", turn: 2 }, 2)],
      { mine: false },
    );
    expect(screen.getByText(/Only Ana and admins can redirect LUMINA or stop it while it works\./)).toBeTruthy();
    expect(screen.getAllByText("Not read yet.")).toHaveLength(2);
    expect(screen.getByText(/LUMINA reads this when this turn is finished\./)).toBeTruthy();
    for (const name of ["Take back", "Stop and write report", "Cancel turn"]) no(name);
    expect(button("Send").disabled).toBe(true);
    fireEvent.change(box(), { target: { value: "More" } });
    fireEvent.click(button("Send"));
    await waitFor(() => expect(send).toHaveBeenCalledWith("i1", "More", "m1", []));
    await waitFor(() => expect(box().value).toBe(""));
    no("Cancel turn");
  });
});

describe("An investigation that ended without a report, as asked", () => {
  const ended = () => [
    ...atWork(),
    ev("no_report", { by: "Ana", words: "just analyse it" }),
    ev("message", { role: "agent", author: "LUMINA", text: "The whole analysis.", turn: 1 }),
    ev("turn_finished", { number: 1, status: "done" }),
  ];

  it("says who asked for that, and can still get its report", async () => {
    const write = vi.spyOn(api, "writeReport").mockRejectedValueOnce(new Error("LUMINA is working on this investigation."));
    await open(ended(), { status: "completed" });
    const card = await screen.findByRole("region", { name: "No report, as asked" });
    expect(card.textContent).toContain("Ana asked: “just analyse it”. LUMINA's answer above is the result.");
    fireEvent.click(button("Write the report now"));
    expect((await screen.findByRole("alert")).textContent).toBe("LUMINA is working on this investigation.");
    write.mockResolvedValue({} as Awaited<ReturnType<typeof api.writeReport>>);
    fireEvent.click(button("Write the report now"));
    await waitFor(() => expect(write).toHaveBeenCalledTimes(2));
    expect(write).toHaveBeenCalledWith("i1");
  });

  it.each([
    { status: "running" },
    { status: "completed", report_version: 1 },
    { status: "completed", files_deleted_at: "2026-09-02T10:00:00Z", files_deleted_by: "Ana" },
  ] as Partial<Investigation>[])("offers no report when it can't have one: %o", async (over) => {
    await open(ended(), over);
    await screen.findByRole("region", { name: "No report, as asked" });
    no("Write the report now");
  });
});
