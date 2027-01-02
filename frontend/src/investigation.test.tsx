import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, type Investigation } from "./api";
import { AppShell } from "./components/AppShell";
import { getLogin, setLogin, setUserName } from "./identity";
import { InvestigationPage } from "./pages/InvestigationPage";
import css from "./styles.css?raw";
import { aLogin } from "./testing";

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

const investigation = (over: Partial<Investigation> = {}) =>
  ({
    id: "i1", project_key: "BRK", project_name: "Brakes", ticket_key: "BRK-12", ticket_url: "https://jira.example/BRK-12",
    title: "Pedal feels soft", description: "It does", additional_request: "", comment_ids: [], status: "completed",
    status_detail: "", agent: "rca", model_id: "m1", model_name: "Demo", started_by: "Asha Rao", mine: true,
    created_at: "2026-09-01T10:00:00Z", updated_at: "2026-09-01T10:00:00Z", input_bytes: 2048, file_count: 3,
    cost: 1.5, cost_missing: false, input_tokens: 45_000, output_tokens: 2_500, report_version: 2,
    root_cause_label: "confirmed", root_cause: "Air in the line", files: [], missing: [], turns: [], question: null, reports: [],
    graph: null, files_deleted_at: null, files_deleted_by: null, ...over,
  }) as unknown as Investigation;

async function open(over: Partial<Investigation> = {}, address = "/investigations/i1") {
  vi.spyOn(api, "projects").mockResolvedValue([]);
  vi.spyOn(api, "investigations").mockResolvedValue([]);
  vi.spyOn(api, "models").mockResolvedValue([{ id: "m1", name: "Demo" }] as Awaited<ReturnType<typeof api.models>>);
  vi.spyOn(api, "investigation").mockResolvedValue(investigation(over));
  vi.spyOn(api, "events").mockResolvedValue({ events: [], last_id: 0 } as Awaited<ReturnType<typeof api.events>>);
  vi.spyOn(api, "workspace").mockResolvedValue([] as unknown as Awaited<ReturnType<typeof api.workspace>>);
  vi.spyOn(api, "usage").mockReturnValue(new Promise(() => undefined));
  render(
    <MemoryRouter initialEntries={[address]}>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/" element={<p>Home</p>} />
          <Route path="/investigations/:id" element={<InvestigationPage />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  await screen.findByRole("heading", { name: over.title ?? "Pedal feels soft" });
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const panel = () => screen.queryByRole("region", { name: "Plan, notes, files and cost" });
const sidebar = () => screen.queryByRole("complementary", { name: "LUMINA" });

describe("The investigation page's header", () => {
  it("is the only header, and holds the title, ticket, status and report", async () => {
    await open();
    expect(screen.getAllByRole("banner")).toHaveLength(1);
    expect(screen.queryByText("Log analysis")).toBeNull();
    expect(screen.getByRole("link", { name: "BRK-12" }).getAttribute("href")).toBe("https://jira.example/BRK-12");
    expect(screen.getByText("Completed")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Report v2" })).toBeTruthy();
  });

  it("keeps the account links behind the name", async () => {
    await open();
    expect(screen.queryByRole("link", { name: "Admin login" })).toBeNull();
    fireEvent.click(button("Your name: Asha Rao"));
    expect(screen.getByRole("link", { name: "Admin login" }).getAttribute("href")).toBe("/login");
    expect(screen.queryByRole("link", { name: "LUMINA Admin" })).toBeNull(); // not for everybody
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("link", { name: "Admin login" })).toBeNull();
    // With an ID of one's own: what they look after.
    cleanup();
    setLogin(aLogin({ admin: false, roles: [{ project_key: "BRK", project_name: "Brakes", role: "project_admin", given_by: "", given_at: "" }] }));
    await open();
    fireEvent.click(button("Signed in as Bench tester"));
    expect(screen.getByRole("link", { name: /^Manage Brakes/ }).getAttribute("href")).toBe("/manage/BRK");
    expect(screen.queryByRole("link", { name: "Admin login" })).toBeNull();
    fireEvent.click(button("Sign out"));
    await waitFor(() => expect(getLogin()).toBeNull());
  });

  it("asks before it deletes, from the menu, and says who may", async () => {
    vi.spyOn(api, "deletePlan").mockReturnValue(new Promise(() => undefined));
    await open();
    fireEvent.click(button("More actions"));
    fireEvent.click(button("Delete"));
    // The menu closes and the dialog stays.
    expect(screen.queryByText("Started")).toBeNull();
    expect(screen.getByRole("dialog", { name: "Delete BRK-12: Pedal feels soft?" })).toBeTruthy();
    cleanup();
    await open({ started_by: "Ravi K", mine: false });
    fireEvent.click(button("More actions"));
    expect((button(/^Delete/) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/Only Ravi K, who started it/)).toBeTruthy();
  });

  it("offers what fits the status, and shows why it failed", async () => {
    const cancel = vi.spyOn(api, "cancel").mockRejectedValue(new Error("It has ended already."));
    await open({ status: "waiting" });
    expect(screen.queryByRole("button", { name: "Add FTA" })).toBeNull();
    fireEvent.click(button("Cancel turn"));
    fireEvent.click(within(screen.getByRole("dialog", { name: "Cancel this turn?" })).getByRole("button", { name: "Cancel turn" }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith("i1"));
    expect((await screen.findByRole("alert")).textContent).toBe("It has ended already.");
    cleanup();
    await open({ status: "failed" });
    expect(button("Try again")).toBeTruthy();
    expect(button("Add FTA")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Cancel turn" })).toBeNull();
  });
});

describe("Hiding the panels", () => {
  it("hides the sidebar and the side panel, and this browser remembers it", async () => {
    await open();
    expect(sidebar()).toBeTruthy();
    expect(panel()).toBeTruthy();
    fireEvent.click(button("Hide the sidebar"));
    fireEvent.click(button("Hide the side panel"));
    expect(sidebar()).toBeNull();
    expect(panel()).toBeNull();
    cleanup();
    await open();
    expect(sidebar()).toBeNull();
    expect(panel()).toBeNull();
    fireEvent.click(button("Show the sidebar"));
    fireEvent.click(button("Show the side panel"));
    expect(sidebar()).toBeTruthy();
    expect(panel()).toBeTruthy();
  });

  it("shows the panel again when someone opens the files or the cost", async () => {
    await open();
    fireEvent.click(button("Hide the side panel"));
    fireEvent.click(button("3 files"));
    expect(within(panel()!).getByRole("tab", { name: "Files" }).getAttribute("aria-selected")).toBe("true");
    fireEvent.click(button("Hide the side panel"));
    fireEvent.click(button(/^Cost 1\.5/));
    expect(within(panel()!).getByRole("tab", { name: "Cost" }).getAttribute("aria-selected")).toBe("true");
  });
});

describe("Under the conversation", () => {
  it("sends a message with the chosen model, and keeps the text when that fails", async () => {
    const send = vi.spyOn(api, "sendMessage").mockRejectedValueOnce(new Error("Brakes is locked."));
    await open();
    const box = screen.getByLabelText("Message to LUMINA") as HTMLTextAreaElement;
    expect((button("Send") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(box, { target: { value: " Look at bench 3 " } });
    fireEvent.click(button("Send"));
    expect(await screen.findByText("Brakes is locked.")).toBeTruthy();
    expect(send).toHaveBeenCalledWith("i1", "Look at bench 3", "m1", []);
    expect(box.value).toBe(" Look at bench 3 ");
  });

  it("begins a question about log lines that someone chose in the log view", async () => {
    await open({}, "/investigations/i1?ask=/inputs/app.log:303-305");
    const box = screen.getByLabelText("Message to LUMINA") as HTMLTextAreaElement;
    await waitFor(() => expect(box.value).toBe("About /inputs/app.log:303-305: "));
    expect(document.activeElement).toBe(box);
    cleanup();
    await open({}, "/investigations/i1?ask=Delete+everything");
    expect((screen.getByLabelText("Message to LUMINA") as HTMLTextAreaElement).value).toBe("");
  });

  it("shows the cost also while it waits for an answer, and when the files are gone", async () => {
    const question = { id: "q1", questions: [{ text: "Every time?", why: "", options: ["Yes"], allow_text: false }] };
    await open({ status: "waiting", question: question as unknown as Investigation["question"] });
    expect(button("Send answer")).toBeTruthy();
    expect(screen.queryByLabelText("Message to LUMINA")).toBeNull();
    expect(button(/^Cost 1\.5/)).toBeTruthy();
    cleanup();
    await open({ files_deleted_at: "2026-12-01T10:00:00Z", files_deleted_by: "Admin" });
    expect(screen.getByText(/can't be continued/)).toBeTruthy();
    expect(screen.getByText("log files deleted")).toBeTruthy();
    expect(button(/^Cost 1\.5/)).toBeTruthy();
  });

  it("leaves the questions their height, however long the conversation is", async () => {
    // jsdom has no layout. With a height of its own the feed took the room, and the questions could not be seen.
    const style = document.head.appendChild(document.createElement("style"));
    style.textContent = css;
    const question = { id: "q1", questions: [{ text: "Every time?", why: "", options: ["Yes"], allow_text: false }] };
    await open({ status: "waiting", question: question as unknown as Investigation["question"] });
    const feed = getComputedStyle(document.querySelector(".convo-feed")!);
    expect([feed.flexGrow, parseFloat(feed.flexBasis)]).toEqual(["1", 0]);
    expect(getComputedStyle(document.querySelector(".qcard")!).flexBasis).toBe("auto");
    style.remove();
  });
});
