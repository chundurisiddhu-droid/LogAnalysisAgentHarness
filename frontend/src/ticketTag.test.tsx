import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  adminApi, api, ApiError, trackersApi, type AdminProject, type FileRulesState, type Investigation, type ReportBrief,
  type TicketTag, type TraceEvent,
} from "./api";
import { find } from "./adminPages";
import { AppShell } from "./components/AppShell";
import { setCompany, setUserName } from "./identity";
import { AdminProject as ProjectPage } from "./pages/admin/AdminProject";
import { InvestigationPage } from "./pages/InvestigationPage";

beforeEach(() => {
  setUserName("Ana");
  setCompany(null);
  vi.stubGlobal("EventSource", class { close() {} });
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  setCompany(undefined);
});

// --- In the investigation -----------------------------------------------------------------------

const tag = (over: Partial<TicketTag> = {}): TicketTag => ({
  state: "open", tracker: "Jira", ticket_key: "IVI-342", tag: "lumina-analysed", url: "https://jira.example.com/browse/IVI-342",
  by: "", at: null, error: "", ...over,
});
const added = tag({ state: "added", by: "Ana", at: new Date().toISOString() });
const brief = (version: number, ticket_tag: TicketTag | null): ReportBrief => ({
  version, created_at: "2026-12-26T08:00:00Z", turn_number: version, requested_by: "Ana", agent: "rca", model_name: "Model A",
  label: "confirmed", root_cause: "Too early", summary: "The call ends.", views: 0, graph_label: "", post_to: "", posted: null,
  ticket_tag,
});
const investigation = (...tags: (TicketTag | null)[]) =>
  ({
    id: "i1", project_key: "IVI", project_name: "Infotainment", ticket_key: "IVI-342", ticket_url: null, title: "No sound",
    description: "After a call", additional_request: "", comment_ids: [], status: "completed", status_detail: "", agent: "rca",
    model_id: "m1", model_name: "Model A", started_by: "Ana", mine: true, created_at: "2026-12-26T08:00:00Z",
    updated_at: "2026-12-26T08:00:00Z", input_bytes: 1, file_count: 1, cost: 1, cost_missing: false, input_tokens: 1,
    output_tokens: 1, report_version: tags.length, root_cause_label: "confirmed", root_cause: "Too early", files: [],
    missing: [], turns: [], question: null, reports: tags.map((t, i) => brief(i + 1, t)), graph: null, files_deleted_at: null,
    files_deleted_by: null,
  }) as unknown as Investigation;

async function open(...tags: (TicketTag | null)[]) {
  vi.spyOn(api, "projects").mockResolvedValue([]);
  vi.spyOn(api, "investigations").mockResolvedValue([]);
  vi.spyOn(api, "models").mockResolvedValue([]);
  vi.spyOn(api, "workspace").mockResolvedValue([] as unknown as Awaited<ReturnType<typeof api.workspace>>);
  vi.spyOn(api, "usage").mockReturnValue(new Promise(() => undefined));
  const events = tags.map((_, i) => ({
    id: i + 1, turn_id: i + 1, kind: "report", created_at: "2026-12-26T08:00:00Z", agent: "",
    data: { version: i + 1, label: "confirmed", root_cause: "Too early", summary: "The call ends.", replaced: false },
  })) as unknown as TraceEvent[];
  vi.spyOn(api, "events").mockResolvedValue({ events, last_id: tags.length });
  const get = vi.spyOn(api, "investigation").mockResolvedValue(investigation(...tags));
  render(
    <MemoryRouter initialEntries={["/investigations/i1"]}>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="/investigations/:id" element={<InvestigationPage />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  await screen.findByRole("link", { name: `Open report v${tags.length}` });
  return get;
}
const line = () => document.querySelector(".pt-st")?.textContent;

describe("The tag at a report", () => {
  it("is added with one click, and says so", async () => {
    const add = vi.spyOn(api, "addTicketTag").mockResolvedValue(added);
    const get = await open(tag());
    const button = screen.getByRole("button", { name: "Add tag" });
    expect(button.title).toBe("Adds the tag lumina-analysed to IVI-342, if the ticket does not have it yet");
    expect(line()).toBeUndefined();
    get.mockResolvedValue(investigation(added));
    fireEvent.click(button);
    expect(screen.getByRole("button", { name: "Adding…" })).toHaveProperty("disabled", true);
    await waitFor(() => expect(line()).toMatch(/^IVI-342 has the tag lumina-analysed Ana added it, Today .*\. See it in Jira$/));
    expect(add).toHaveBeenCalledExactlyOnceWith("i1", 1);
    expect(screen.queryByRole("button", { name: "Add tag" })).toBeNull();
    expect(screen.getByRole("link", { name: "See it in Jira" }).getAttribute("href")).toBe("https://jira.example.com/browse/IVI-342");
  });

  it("says what LUMINA did by itself, for each report", async () => {
    await open(tag({ state: "added", at: new Date().toISOString() }), tag({ state: "there", url: "" }));
    const lines = [...document.querySelectorAll(".pt-st")].map((p) => p.textContent);
    expect(lines[0]).toMatch(/^IVI-342 has the tag lumina-analysed Added automatically, Today/);
    expect(lines[1]).toBe("IVI-342 has the tag lumina-analysed It was there already, so nothing was added. ");
    expect(screen.getAllByRole("link", { name: "See it in Jira" })).toHaveLength(1); // a demo ticket has no address
    expect(screen.queryByRole("button", { name: "Add tag" })).toBeNull();
  });

  it("waits while LUMINA adds it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const get = await open(tag({ state: "adding" }));
    expect(line()).toBe("LUMINA is adding the tag lumina-analysed to IVI-342…");
    get.mockResolvedValue(investigation(added));
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(line()).toContain("IVI-342 has the tag");
    const asked = get.mock.calls.length;
    await act(() => vi.advanceTimersByTimeAsync(6000));
    expect(get.mock.calls).toHaveLength(asked); // it stops asking
  });

  it("says why it failed, and can be tried again", async () => {
    const add = vi.spyOn(api, "addTicketTag").mockResolvedValue(added);
    const get = await open(tag({ state: "failed", error: "Jira says: You may not edit this ticket." }));
    expect(screen.getByRole("alert").textContent).toBe(
      "The tag lumina-analysed could not be added to IVI-342. Jira says: You may not edit this ticket. Try again",
    );
    get.mockResolvedValue(investigation(added));
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(line()).toContain("Ana added it"));
    expect(add).toHaveBeenCalledOnce();
  });

  it("says so when LUMINA itself says no, for example for an old report", async () => {
    vi.spyOn(api, "addTicketTag").mockRejectedValue(new ApiError(409, "There is a newer report, v2. Add the tag there."));
    const get = await open(tag());
    fireEvent.click(screen.getByRole("button", { name: "Add tag" }));
    expect((await screen.findByRole("alert")).textContent).toBe("There is a newer report, v2. Add the tag there.");
    await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(1)); // the page asks how things are now
  });

  it("says why there is none after Stop, and nothing in a project without a tag", async () => {
    await open(tag({ state: "stopped", by: "Ben" }));
    expect(line()).toBe("No tag was added, because Ben stopped this analysis before it was done.");
    expect(screen.queryByRole("button", { name: "Add tag" })).toBeNull();
    cleanup();
    await open(null);
    expect(line()).toBeUndefined();
    expect(screen.queryByRole("button", { name: "Add tag" })).toBeNull();
  });
});

// --- In LUMINA Admin ----------------------------------------------------------------------------

const ivi = (over: Partial<AdminProject> = {}) =>
  ({
    id: "x1", key: "IVI", name: "Infotainment", description: "", tracker_type: "jira", agent_choice: false, default_model: null,
    status: "active", locked_reason: "", graph: null, tracker: null, ticket_prefixes: ["IVI"], ticket_tag: "", auto_tag: false,
    ...over,
  }) as unknown as AdminProject;

async function admin(project: AdminProject) {
  vi.spyOn(trackersApi, "list").mockResolvedValue([]);
  vi.spyOn(adminApi, "projects").mockResolvedValue([project]);
  vi.spyOn(adminApi, "models").mockResolvedValue([]);
  const rules = { include: [], exclude: [], log_patterns: [], peek: true };
  vi.spyOn(adminApi, "fileRules").mockResolvedValue({ ...rules, is_default: true, defaults: rules } as FileRulesState);
  render(
    <MemoryRouter initialEntries={["/admin/projects/IVI/tickets"]}>
      <Routes>
        <Route path="/admin/projects/:key/:part" element={<ProjectPage />} />
      </Routes>
    </MemoryRouter>,
  );
  return within(await screen.findByRole("form", { name: "Tag on analysed tickets" }));
}

describe("The tag of a project", () => {
  it("is off until the admin types one, and then says if the account may add it", async () => {
    const card = await admin(ivi());
    const auto = card.getByRole("checkbox") as HTMLInputElement;
    expect([auto.checked, auto.disabled]).toEqual([false, true]);
    expect(card.getByText("Type a tag first.")).toBeTruthy();
    expect(card.getByText(/^In Jira it is a label: no spaces\./)).toBeTruthy();
    const update = vi.spyOn(adminApi, "updateProject").mockResolvedValue(ivi({ ticket_tag: "lumina-analysed", auto_tag: true }));
    vi.spyOn(adminApi, "checkTicketTag").mockResolvedValue({ ok: true, message: "The service account may edit tickets in IVI." });
    fireEvent.change(card.getByRole("textbox"), { target: { value: "lumina-analysed " } });
    expect(card.getByText("Off: people press Add tag in the investigation.")).toBeTruthy();
    fireEvent.click(auto);
    expect(card.getByText(/^As soon as a report is ready\./)).toBeTruthy();
    fireEvent.click(card.getByRole("button", { name: "Save" }));
    expect((await card.findByRole("status")).textContent).toBe("Saved. The service account may edit tickets in IVI.");
    expect(update).toHaveBeenCalledWith("x1", { ticket_tag: "lumina-analysed ", auto_tag: true });
    expect(card.getByRole("textbox")).toHaveProperty("value", "lumina-analysed");
  });

  it("says what is wrong with a tag at its field", async () => {
    const card = await admin(ivi());
    const why = "A tag can't have spaces. Write lumina-analysed for example.";
    vi.spyOn(adminApi, "updateProject").mockRejectedValue(new ApiError(422, why));
    const field = card.getByRole("textbox");
    fireEvent.change(field, { target: { value: "lumina analysed" } });
    fireEvent.click(card.getByRole("button", { name: "Save" }));
    expect((await card.findByRole("alert")).textContent).toBe(why);
    expect(field.getAttribute("aria-invalid")).toBe("true");
    fireEvent.change(field, { target: { value: "lumina-analysed" } });
    expect(card.queryByRole("alert")).toBeNull();
  });

  it("is saved also when the tracker says no", async () => {
    const card = await admin(ivi({ tracker_type: "rtc", ticket_tag: "ai-analysis-done", auto_tag: true }));
    expect(card.getByRole("checkbox")).toHaveProperty("checked", true);
    expect(card.getByText(/^No spaces\./)).toBeTruthy();
    const update = vi.spyOn(adminApi, "updateProject").mockResolvedValue(ivi({ ticket_tag: "" }));
    vi.spyOn(adminApi, "checkTicketTag").mockRejectedValue(new Error("Can't reach the server."));
    fireEvent.change(card.getByRole("textbox"), { target: { value: "" } });
    fireEvent.click(card.getByRole("button", { name: "Save" }));
    const said = await card.findByRole("status");
    expect(said.textContent).toBe("Saved. Can't reach the server.");
    expect(said.className).toContain("fail");
    expect(update).toHaveBeenCalledWith("x1", { ticket_tag: "", auto_tag: false });
  });

  it("is found with the search", () => {
    const projects = [{ key: "IVI", name: "Infotainment" }] as Parameters<typeof find>[1];
    for (const words of ["tag", "label ivi", "analysed done"]) {
      expect(find(words, projects).map((f) => f.to)).toContain("/admin/projects/IVI/tickets");
    }
  });
});
