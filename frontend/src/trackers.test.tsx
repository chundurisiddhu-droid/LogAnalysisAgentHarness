import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { adminApi, trackersApi, type AdminProject, type FileRulesState, type Tracker } from "./api";
import { setCompany } from "./identity";
import { AdminNewProject, keyFor } from "./pages/admin/AdminNewProject";
import { AdminProject as ProjectPage } from "./pages/admin/AdminProject";
import { AdminTrackers } from "./pages/admin/AdminTrackers";

const tracker = (id: string, name: string, over: Partial<Tracker> = {}): Tracker => ({
  id, name, tracker_type: "rtc", mode: "live", base_url: "https://rtc.example.com/ccm", auth_type: "form",
  username: "bot", has_secret: true, api_version: "", verify_tls: true, ca_bundle: "", timeout_seconds: 60, post_summaries: false,
  updated_by: "Ana", updated_at: "2026-12-24T09:00:00Z", projects: [], state: null, ...over,
});
const rtc = tracker("t1", "Cluster RTC", { projects: [{ id: "x1", key: "SUZ", name: "Suzuka" }] });
const jira = tracker("t2", "Company Jira", {
  tracker_type: "jira", base_url: "https://jira.example.com", auth_type: "basic", api_version: "3", has_secret: false,
});
const suz = {
  id: "x1", key: "SUZ", name: "Suzuka", description: "", tracker_type: "rtc", default_agent: "rca", default_model: null,
  status: "active", locked_reason: "", graph: null, tracker: { id: "t1", name: "Cluster RTC", mode: "live" },
  ticket_prefixes: [], ticket_tag: "", auto_tag: false,
} as unknown as AdminProject;

let trackers: Tracker[];

beforeEach(() => {
  setCompany(null);
  trackers = [rtc, jira];
  vi.spyOn(trackersApi, "list").mockImplementation(() => Promise.resolve(trackers));
  vi.spyOn(trackersApi, "test").mockResolvedValue({ ok: true, message: "Connected to RTC as bot." });
  vi.spyOn(adminApi, "projects").mockResolvedValue([suz]);
  vi.spyOn(adminApi, "models").mockResolvedValue([]);
  const rules = { include: [], exclude: [], log_patterns: [], peek: true };
  vi.spyOn(adminApi, "fileRules").mockResolvedValue({ ...rules, is_default: true, defaults: rules } as FileRulesState);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setCompany(undefined);
});

const show = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/admin/trackers" element={<AdminTrackers />} />
        <Route path="/admin/projects/new" element={<AdminNewProject />} />
        <Route path="/admin/projects/:key" element={<p>The project's page</p>} />
        <Route path="/admin/projects/:key/:part" element={<ProjectPage />} />
      </Routes>
    </MemoryRouter>,
  );

describe("the page Jira and RTC", () => {
  it("adds a connection with its login, and tests it at once", async () => {
    const create = vi.spyOn(trackersApi, "create").mockResolvedValue(tracker("t3", "Second RTC"));
    show("/admin/trackers");
    fireEvent.click(await screen.findByRole("button", { name: "Add a connection" }));
    const dialog = within(screen.getByRole("dialog"));
    fireEvent.change(dialog.getByLabelText("Type"), { target: { value: "rtc" } });
    fireEvent.change(dialog.getByLabelText(/^Name/), { target: { value: "Second RTC" } });
    fireEvent.change(dialog.getByLabelText(/^Address/), { target: { value: "https://rtc2.example.com/ccm" } });
    fireEvent.change(dialog.getByLabelText(/^Service account/), { target: { value: "bot" } });
    fireEvent.change(dialog.getByLabelText(/^Password/), { target: { value: "made-up" } });
    fireEvent.click(dialog.getByRole("button", { name: "Save and test" }));
    expect(await screen.findByText("Second RTC: Connected to RTC as bot.")).toBeTruthy();
    expect(create.mock.calls[0][0]).toMatchObject({
      name: "Second RTC", tracker_type: "rtc", auth_type: "form", username: "bot", secret: "made-up", api_version: "",
    });
  });

  it("lets people post summaries once the admin switches it on", async () => {
    const update = vi.spyOn(trackersApi, "update").mockResolvedValue(rtc);
    show("/admin/trackers");
    const row = within((await screen.findByText("Cluster RTC")).closest("tr")!);
    expect(row.getByText("Off")).toBeTruthy();
    fireEvent.click(row.getByRole("button", { name: "Edit" }));
    const box = within(screen.getByRole("dialog")).getByLabelText(/^People can post report summaries/);
    expect((box as HTMLInputElement).checked).toBe(false);
    fireEvent.click(box);
    fireEvent.click(screen.getByRole("button", { name: "Save and test" }));
    await waitFor(() => expect(update).toHaveBeenCalled());
    expect(update.mock.calls[0][1]).toMatchObject({ post_summaries: true });
  });

  it("keeps the stored password when nothing is typed, and says who uses the connection", async () => {
    const update = vi.spyOn(trackersApi, "update").mockResolvedValue(rtc);
    show("/admin/trackers");
    const row = within((await screen.findByText("Cluster RTC")).closest("tr")!);
    expect(row.getByText("Suzuka")).toBeTruthy();
    expect(row.getByRole("button", { name: "Delete" })).toHaveProperty("disabled", true);
    fireEvent.click(row.getByRole("button", { name: "Edit" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByText(/One project uses this connection/)).toBeTruthy();
    expect(dialog.getByLabelText("Type")).toHaveProperty("disabled", true);
    fireEvent.click(dialog.getByRole("button", { name: "Save and test" }));
    await waitFor(() => expect(update).toHaveBeenCalled());
    expect(update.mock.calls[0][1]).toMatchObject({ secret: null, clear_secret: false });
  });

  it("shows a failed test, and a login without a password", async () => {
    vi.mocked(trackersApi.test).mockResolvedValue({ ok: false, message: "Jira refused the service account." });
    show("/admin/trackers");
    const row = within((await screen.findByText("Company Jira")).closest("tr")!);
    expect(row.getByText("No password stored")).toBeTruthy();
    fireEvent.click(row.getByRole("button", { name: "Test" }));
    expect((await screen.findByText(/Company Jira: Jira refused/)).className).toContain("fail");
  });

  it("deletes one that no project uses, after asking", async () => {
    const remove = vi.spyOn(trackersApi, "remove").mockResolvedValue(undefined);
    show("/admin/trackers");
    const row = within((await screen.findByText("Company Jira")).closest("tr")!);
    fireEvent.click(row.getByRole("button", { name: "Delete" }));
    expect(remove).not.toHaveBeenCalled();
    fireEvent.click(row.getByRole("button", { name: "Delete for good" }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("t2"));
  });
});

describe("a project's connection", () => {
  async function newProject() {
    show("/admin/projects/new");
    if (trackers.length) await screen.findByRole("option", { name: trackers[0].name });
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Instrument cluster" } });
    fireEvent.change(screen.getByLabelText(/^Key/), { target: { value: "clu" } });
  }

  it("is chosen when the project is added, without a login", async () => {
    const create = vi.spyOn(adminApi, "createProject").mockResolvedValue(suz);
    await newProject();
    const add = screen.getByRole("button", { name: "Add the project" });
    expect(add).toHaveProperty("disabled", true); // with two connections, the admin chooses
    fireEvent.change(screen.getByLabelText(/^Connection/), { target: { value: "t1" } });
    fireEvent.click(add);
    await waitFor(() => expect(create).toHaveBeenCalled());
    expect(create.mock.calls[0][0]).toMatchObject({ key: "CLU", tracker_id: "t1" });
  });

  it("is already filled in when there is only one", async () => {
    trackers = [rtc];
    await newProject();
    expect(screen.getByLabelText(/^Connection/)).toHaveProperty("value", "t1");
  });

  it("has a key made of its name until someone types one", async () => {
    expect([keyFor("Seat control"), keyFor("Gateway"), keyFor("  "), keyFor("3D view"), keyFor("Türmodul")]).toEqual([
      "SC", "GAT", "", "DVI", "TUR",
    ]);
    show("/admin/projects/new");
    fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "Seat control" } });
    expect(screen.getByLabelText(/^Key/)).toHaveProperty("value", "SC");
    fireEvent.change(screen.getByLabelText(/^Key/), { target: { value: "seat" } });
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Seat control 2" } });
    expect(screen.getByLabelText(/^Key/)).toHaveProperty("value", "SEAT");
  });

  it("can be left for later", async () => {
    trackers = [];
    const create = vi.spyOn(adminApi, "createProject").mockResolvedValue(suz);
    await newProject();
    fireEvent.change(screen.getByLabelText(/^Connection/), { target: { value: "rtc" } });
    fireEvent.click(screen.getByRole("button", { name: "Add the project" }));
    await waitFor(() => expect(create).toHaveBeenCalled());
    expect(create.mock.calls[0][0]).toMatchObject({ tracker_type: "rtc" });
    expect(create.mock.calls[0][0].tracker_id).toBeUndefined();
  });

  it("is changed on the project's page, with the ticket keys that are its own", async () => {
    const update = vi.spyOn(adminApi, "updateProject").mockResolvedValue(suz);
    show("/admin/projects/SUZ/tickets");
    expect(await screen.findByText("https://rtc.example.com/ccm, as bot")).toBeTruthy();
    expect(screen.queryByLabelText(/^Only tickets/)).toBeNull(); // RTC has numbers
    fireEvent.change(screen.getByLabelText(/^Connection/), { target: { value: "t2" } });
    fireEvent.change(screen.getByLabelText(/^Only tickets/), { target: { value: "suz, tcu" } });
    fireEvent.click(within(screen.getByRole("form", { name: "Where tickets come from" })).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(update).toHaveBeenCalledWith("x1", { tracker_id: "t2", ticket_prefixes: ["SUZ", "TCU"] }));
  });

  it("has rules for files that one adds to by typing or pasting", async () => {
    const saved = vi.spyOn(adminApi, "saveFileRules").mockImplementation((_id, body) =>
      Promise.resolve({ ...body, is_default: false, defaults: body } as FileRulesState),
    );
    show("/admin/projects/SUZ/tickets");
    const add = await screen.findByLabelText("Add a file name to tick");
    fireEvent.change(add, { target: { value: "*.log" } });
    fireEvent.keyDown(add, { key: "Enter" });
    fireEvent.paste(add, { clipboardData: { getData: () => "*.dlt\n*.log\n\n*.asc" } });
    fireEvent.click(screen.getByRole("button", { name: "Remove *.dlt" }));
    // What is still in the field counts too: it is added when someone goes on to Save.
    const never = screen.getByLabelText("Add a file name never to tick");
    fireEvent.change(never, { target: { value: "core" } });
    fireEvent.blur(never);
    const rules = within(screen.getByRole("form", { name: /^Which files go to the agent/ }));
    fireEvent.click(rules.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(saved).toHaveBeenCalledWith("x1", { include: ["*.log", "*.asc"], exclude: ["core"], log_patterns: [], peek: true }),
    );
    expect(await rules.findByText(/^Saved\./)).toBeTruthy();
  });
});
