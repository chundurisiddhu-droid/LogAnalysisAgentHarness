import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  api,
  type Attachment,
  type FileTree,
  type Investigation,
  type InvestigationFile,
  type Ticket,
  type TraceEvent,
  type TreeNode,
  type Upload,
} from "./api";
import { AppShell } from "./components/AppShell";
import { pickKey } from "./components/FileTree";
import { TicketDialog } from "./components/TicketDialog";
import { setUserName } from "./identity";
import { InvestigationPage } from "./pages/InvestigationPage";
import * as uploader from "./uploader";

const GAP = "A log of a stop where the pedal is firm.";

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

const file = (name: string, over: Partial<InvestigationFile> = {}): InvestigationFile => ({
  input_path: `uploads/${name}`, size: 2048, source: "upload", source_id: "u0", source_name: name, member: "", why: "",
  turn_number: null, added_by: null, added_at: null, gap: null, waiting: false, good_run: false, ...over,
});

const investigation = (over: Partial<Investigation> = {}) =>
  ({
    id: "i1", project_key: "BRK", project_name: "Brakes", ticket_key: null, ticket_url: null, title: "Pedal feels soft",
    description: "It does", additional_request: "", comment_ids: [], status: "completed", status_detail: "", agent: "rca",
    model_id: "m1", model_name: "Demo", started_by: "Asha Rao", mine: true, created_at: "2026-09-01T10:00:00Z",
    updated_at: "2026-09-01T10:00:00Z", input_bytes: 2048, file_count: 1, cost: 1.5, cost_missing: false,
    input_tokens: 45_000, output_tokens: 2_500, report_version: 1, root_cause_label: "hypothesis",
    root_cause: "Air in the line", files: [file("brake.log")],
    missing: [{ missing: GAP, would_decide: "Whether air is the cause.", files: [], good_run: false }],
    turns: [{ id: 1, number: 1, channel: "ui" }], question: null, reports: [], graph: null, files_deleted_at: null,
    files_deleted_by: null, ...over,
  }) as unknown as Investigation;

const event = (id: number, kind: string, data: TraceEvent["data"]): TraceEvent => ({
  id, turn_id: 1, kind, data, created_at: "2026-09-01T10:05:00Z",
});
const REPORT = event(5, "report", { version: 1, label: "hypothesis", root_cause: "Air in the line", summary: "Soft." });

async function open(over: Partial<Investigation> = {}, events: TraceEvent[] = [REPORT], locked = false) {
  vi.spyOn(api, "projects").mockResolvedValue([
    { key: "BRK", name: "Brakes", status: locked ? "locked" : "active", tracker_type: "jira" },
  ] as unknown as Awaited<ReturnType<typeof api.projects>>);
  vi.spyOn(api, "investigations").mockResolvedValue([]);
  vi.spyOn(api, "models").mockResolvedValue([{ id: "m1", name: "Demo" }] as Awaited<ReturnType<typeof api.models>>);
  vi.spyOn(api, "investigation").mockResolvedValue(investigation(over));
  vi.spyOn(api, "events").mockResolvedValue({ events, last_id: 9 } as Awaited<ReturnType<typeof api.events>>);
  vi.spyOn(api, "workspace").mockResolvedValue([] as unknown as Awaited<ReturnType<typeof api.workspace>>);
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
  await screen.findByRole("heading", { name: "Pedal feels soft" });
}

const node = (over: Partial<TreeNode>): TreeNode => ({
  id: "", name: "x", type: "file", size: 10, why: "log", why_text: "Looks like a log", ticked: true, locked: false,
  error: "", files: 1, children: [], ...over,
});

/** The upload arrives at once, and LUMINA has looked into it. */
function uploads(tree: TreeNode = node({ name: "good.log" })) {
  let n = 0;
  vi.spyOn(uploader, "uploadFile").mockImplementation(async (_, f) => ({ id: `u${++n}`, filename: f.name }) as Upload);
  vi.spyOn(api, "upload").mockImplementation(
    async (id) => ({ id, status: "ready", inventory_status: "ready", inventory_error: "" }) as Upload,
  );
  vi.spyOn(api, "uploadTree").mockImplementation(
    async (id) => ({ source: "upload", id, name: tree.name, state: "ready", error: "", tree }) as FileTree,
  );
}

const button = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;
const choose = (name: string) =>
  fireEvent.change(screen.getByLabelText("Files to add"), { target: { files: [new File(["x"], name)] } });
const waiting = () => within(screen.getByRole("list", { name: "Files to add" }));

it("sends files with a message, or alone, and waits until they are there", async () => {
  uploads();
  const send = vi.spyOn(api, "sendMessage").mockResolvedValue({} as Awaited<ReturnType<typeof api.sendMessage>>);
  await open();
  const input = screen.getByLabelText("Files to add") as HTMLInputElement;
  const picker = vi.spyOn(input, "click").mockImplementation(() => undefined);
  fireEvent.click(button("Add files to the message")); // the "+"
  expect(screen.queryByRole("button", { name: /^Attachments of/ })).toBeNull(); // no ticket
  fireEvent.click(button(/^Files from this computer/));
  expect(picker).toHaveBeenCalled();
  choose("good.log");
  expect(await screen.findByText(/Uploading|Looking inside/)).toBeTruthy();
  expect(button("Send").disabled).toBe(true);
  expect(document.activeElement).toBe(screen.getByLabelText("Message to LUMINA"));
  await waitFor(() => expect(button("Send").disabled).toBe(false), { timeout: 3000 });
  fireEvent.change(screen.getByLabelText("Message to LUMINA"), { target: { value: "A firm pedal." } });
  fireEvent.click(button("Send"));
  await waitFor(() =>
    expect(send).toHaveBeenCalledWith("i1", "A firm pedal.", "m1", [{ source: "upload", id: "u1", member: "", gap: "" }]),
  );
  await waitFor(() => expect(screen.queryByRole("list", { name: "Files to add" })).toBeNull());
  expect(button("Send").disabled).toBe(true);
});

it("lists what is missing, and marks the files that are for it", async () => {
  uploads();
  const send = vi.spyOn(api, "sendMessage").mockRejectedValue(new Error("Too big."));
  await open();
  expect(button("1 missing")).toBeTruthy();
  const card = within(await screen.findByRole("region", { name: "What's missing" }));
  expect(card.getByText(GAP)).toBeTruthy();
  expect(card.getByText("Would decide: Whether air is the cause.")).toBeTruthy();
  vi.spyOn(screen.getByLabelText("Files to add") as HTMLInputElement, "click").mockImplementation(() => undefined);
  fireEvent.click(card.getByRole("button", { name: "Add files" }));
  choose("good.log");
  expect(await waiting().findByText(`For: ${GAP}`)).toBeTruthy();
  await waitFor(() => expect(button("Send").disabled).toBe(false), { timeout: 3000 });
  fireEvent.click(button("Send"));
  await waitFor(() => expect(send.mock.calls[0][3]).toEqual([{ source: "upload", id: "u1", member: "", gap: GAP }]));
  // It failed: the files stay, to try again.
  expect((await screen.findByRole("alert")).textContent).toBe("Too big.");
  expect(waiting().getByText("good.log")).toBeTruthy();
});

it("shows a file that was added, and what it was for", async () => {
  const added = { turn_number: 2, added_by: "Ravi K", added_at: "2026-09-01T11:00:00Z", gap: GAP };
  const came = event(7, "message", {
    role: "user", author: "Ravi K", text: "", turn: 2, files: [{ path: "/inputs/uploads/good.log", size: 2048, gap: GAP }],
  });
  const missing = [{ missing: GAP, would_decide: "", files: ["uploads/good.log"], good_run: false }];
  await open({ files: [file("brake.log"), file("good.log", { ...added, waiting: true })], missing }, [REPORT, came]);
  const list = within(await screen.findByRole("list", { name: "Added files" }));
  expect(list.getByText("good.log")).toBeTruthy();
  expect(list.queryByRole("button")).toBeNull(); // not in the agent's folder yet
  expect(screen.getByText("The agent gets it with this message.")).toBeTruthy();
  expect(screen.getByText("good.log added, waiting for the agent")).toBeTruthy();
  expect(screen.getByText(/^1 input file \(/)).toBeTruthy(); // the start had one
  cleanup();
  await open({ files: [file("brake.log"), file("good.log", added)], missing }, [REPORT, came]);
  expect(await screen.findByText("good.log added with turn 2")).toBeTruthy();
  const content = vi.spyOn(api, "workspaceFile").mockReturnValue(new Promise(() => undefined));
  fireEvent.click(button(/^good\.log/));
  await waitFor(() => expect(content).toHaveBeenCalledWith("i1", "/inputs/uploads/good.log"));
});

it("says which of the files are for a missing item, and shows many files only when asked", async () => {
  const names = ["good.log", "a.log", "b.log", "c.log", "d.log", "e.log", "f.log"];
  const came = event(7, "message", {
    role: "user", author: "Ravi K", text: "Seven files", turn: 2,
    files: names.map((n, i) => ({ path: `/inputs/uploads/${n}`, size: 10, ...(i === 0 && { gap: GAP }) })),
  });
  await open({ files: names.map((n) => file(n, { turn_number: 2 })), missing: [] }, [REPORT, came]);
  const list = within(await screen.findByRole("list", { name: "Added files" }));
  expect(screen.getByText(`good.log for: ${GAP}`)).toBeTruthy();
  expect(list.queryByText("f.log")).toBeNull();
  fireEvent.click(list.getByRole("button", { name: "Show all 7" }));
  expect(list.getByText("f.log")).toBeTruthy();
});

it("takes files as the answer to a question", async () => {
  uploads();
  const answer = vi.spyOn(api, "answer").mockResolvedValue({ status: "answered" });
  const question = {
    id: "q1", turn_id: 1, status: "open", created_at: "2026-09-01T10:05:00Z",
    questions: [{ text: "Is there a log?", why: "", options: [], multi_select: false, allow_text: true, assumption: "No" }],
  };
  await open({ status: "waiting", question });
  expect(button("Send answer").disabled).toBe(true);
  choose("good.log");
  await waitFor(() => expect(button("Send answer").disabled).toBe(false), { timeout: 3000 });
  fireEvent.click(button("Send answer"));
  await waitFor(() => expect(answer.mock.calls[0][3]).toBe(false));
  expect(answer.mock.calls[0][4]).toEqual([{ source: "upload", id: "u1", member: "", gap: "" }]);
});

it("lets people choose files in an archive, and doesn't send an empty choice", async () => {
  uploads(
    node({
      name: "all.zip", type: "archive", files: 2,
      children: [node({ id: "a.log", name: "a.log" }), node({ id: "b.bin", name: "b.bin", ticked: false, why: "none" })],
    }),
  );
  await open();
  choose("all.zip");
  expect(await waiting().findByText(/1 of 2 files/, undefined, { timeout: 3000 })).toBeTruthy();
  fireEvent.click(waiting().getByRole("button", { name: "Choose files" }));
  const dialog = within(screen.getByRole("dialog", { name: "Files in all.zip" }));
  fireEvent.click(dialog.getByRole("button", { name: "Untick a.log" }));
  fireEvent.click(dialog.getByRole("button", { name: "Done" }));
  expect(waiting().getByText(/0 of 2 files/)).toBeTruthy();
  expect(button("Send").disabled).toBe(true);
  expect(button("Send").title).toMatch(/Tick files/);
});

it("offers nothing when files can't be added", async () => {
  await open({}, [REPORT], true); // the project is locked
  expect(await screen.findByText(GAP)).toBeTruthy();
  await waitFor(() => expect(screen.queryByRole("button", { name: /^Add files/ })).toBeNull());
  cleanup();
  await open({ files_deleted_at: "2026-09-02T10:00:00Z", files_deleted_by: "Ravi K" });
  expect(screen.queryByRole("button", { name: /^Add files/ })).toBeNull();
  expect(screen.queryByText(GAP)).toBeNull();
});

it("shows files that are dragged over the conversation where they go", async () => {
  uploads();
  await open();
  const convo = screen.getByRole("region", { name: "Conversation with LUMINA" });
  fireEvent.dragOver(convo, { dataTransfer: { types: ["text/plain"], files: [] } });
  expect(screen.queryByText(/^Drop log files/)).toBeNull();
  fireEvent.dragOver(convo, { dataTransfer: { types: ["Files"], files: [] } });
  expect(screen.getByText(/^Drop log files/)).toBeTruthy();
  fireEvent.drop(convo, { dataTransfer: { types: ["Files"], files: [new File(["x"], "good.log")] } });
  expect(screen.queryByText(/^Drop log files/)).toBeNull();
  expect(await waiting().findByText("good.log")).toBeTruthy();
});

// -- attachments of the ticket ----------------------------------------------------------------
const attachment = (id: string, over: Partial<Attachment> = {}): Attachment => ({
  id, filename: `${id}.log`, parts: [], size: 100, mime_type: "text/plain", author: "Ravi K",
  created: "2026-08-30T10:00:00Z",
  present: true, tag: "Log", tag_why: "name", suggested: true, locked: false, download_status: "ready", bytes_done: 0,
  download_error: "", inventory_status: "ready", inventory_error: "", kind: "file", entry_count: 1, unpacked_size: 100,
  ...over,
});
const ticket = {
  id: "t1", project_key: "BRK", key: "BRK-12", url: "https://jira.example/BRK-12", summary: "Pedal", description: "Soft",
  comments: [], investigations: [],
  attachments: [attachment("old"), attachment("used"), attachment("new", { created: "2026-09-02T10:00:00Z" })],
} as unknown as Ticket;

it("asks the ticket for its attachments, and ticks what came after the start", async () => {
  const fetched = vi.spyOn(api, "fetchTicket").mockResolvedValue(ticket);
  vi.spyOn(api, "limits").mockResolvedValue({
    max_file_bytes: 2e9, max_investigation_bytes: 5e9,
  } as Awaited<ReturnType<typeof api.limits>>);
  vi.spyOn(api, "attachmentTree").mockImplementation(
    async (id) =>
      ({ source: "attachment", id, name: `${id}.log`, state: "ready", error: "", tree: node({ name: `${id}.log` }) }) as FileTree,
  );
  const send = vi.spyOn(api, "sendMessage").mockResolvedValue({} as Awaited<ReturnType<typeof api.sendMessage>>);
  const used = file("used.log", { source: "attachment", source_id: "used", input_path: "ticket/used.log" });
  await open({ ticket_key: "BRK-12", files: [used] });
  fireEvent.click(button("Add files to the message"));
  fireEvent.click(button(/^Attachments of BRK-12/));
  const dialog = within(await screen.findByRole("dialog"));
  expect(fetched).toHaveBeenCalledWith("BRK", "BRK-12", true);
  expect(dialog.queryByText("Comments (0)")).toBeNull();
  expect(dialog.getByRole("button", { name: "Untick new.log" })).toBeTruthy();
  expect(dialog.getByRole("button", { name: "Tick old.log" })).toBeTruthy();
  expect((dialog.getByRole("button", { name: "Tick used.log" }) as HTMLButtonElement).disabled).toBe(true);
  expect(dialog.getByText("Already in the investigation")).toBeTruthy();
  expect(dialog.getByText("New since the start")).toBeTruthy();
  fireEvent.click(dialog.getByRole("button", { name: "Next: files to add" }));
  await waitFor(() => expect((dialog.getByRole("button", { name: "Add to the message" }) as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(dialog.getByRole("button", { name: "Add to the message" }));
  expect(waiting().getByText("new.log")).toBeTruthy();
  fireEvent.click(button("Send"));
  await waitFor(() => expect(send.mock.calls[0][3]).toEqual([{ source: "attachment", id: "new", member: "", gap: "" }]));
});

it("locks the files of an archive that the investigation has", async () => {
  const zip = attachment("zip", { filename: "all.zip", kind: "archive", tag: "Archive", created: "2026-09-02T10:00:00Z" });
  const tree = node({
    name: "all.zip", type: "archive", files: 2,
    children: [node({ id: "a.log", name: "a.log" }), node({ id: "b.log", name: "b.log" })],
  });
  vi.spyOn(api, "attachmentTree").mockResolvedValue({
    source: "attachment", id: "zip", name: "all.zip", state: "ready", error: "", tree,
  } as FileTree);
  const complete = vi.fn();
  render(
    <TicketDialog
      ticket={{ ...ticket, attachments: [zip] }}
      projectName="Brakes"
      trackerLabel="Jira"
      ownBytes={0}
      limits={{ max_file_bytes: 2e9, max_investigation_bytes: 5e9 } as Awaited<ReturnType<typeof api.limits>>}
      initial={null}
      startStep={1}
      adding={{ since: "2026-09-01T10:00:00Z", bytes: 2048, used: new Set([pickKey("attachment", "zip", "a.log")]) }}
      onClose={() => undefined}
      onComplete={complete}
    />,
  );
  expect(screen.getByText("1 file of it in the investigation already")).toBeTruthy();
  fireEvent.click(button("Tick all.zip"));
  fireEvent.click(button("Next: files to add"));
  expect((await screen.findByRole("button", { name: "Tick a.log" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(button("Add to the message"));
  expect(complete.mock.calls[0][0].ticks).toEqual([pickKey("attachment", "zip", "b.log")]);
});
