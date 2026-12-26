import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  adminApi,
  api,
  storageApi,
  type DeletePlan,
  type InvestigationBrief,
  type StorageInvestigation,
} from "./api";
import { AppShell, useShell } from "./components/AppShell";
import { DeleteInvestigation, whyNotDelete } from "./components/DeleteInvestigation";
import { InvestigationsTable } from "./components/InvestigationsTable";
import { setLogin, setUserName } from "./identity";
import { AdminStorage } from "./pages/admin/AdminStorage";
import { aLogin } from "./testing";
import { buildFeed } from "./trace";

const MB = 1024 ** 2;

beforeEach(() => setUserName("Asha Rao"));
afterEach(() => {
  cleanup();
  setLogin(null);
  vi.restoreAllMocks();
});

const brief = (over: Partial<InvestigationBrief> = {}): InvestigationBrief => ({
  id: "i1",
  project_key: "BRK",
  project_name: "Brakes",
  ticket_key: "BRK-12",
  title: "Pedal feels soft",
  status: "completed",
  status_detail: "",
  agent: "rca",
  model_name: "Demo",
  started_by: "Asha Rao",
  mine: true,
  created_at: "2026-09-01T10:00:00Z",
  input_bytes: 50 * MB,
  file_count: 3,
  cost: 0,
  cost_missing: false,
  input_tokens: 0,
  output_tokens: 0,
  report_version: 2,
  root_cause_label: "confirmed",
  root_cause: "Air in the line",
  files_deleted_at: null,
  files_deleted_by: null,
  ...over,
});

const plan = (over: Partial<DeletePlan> = {}): DeletePlan => ({
  investigations: 1,
  test_runs: 0,
  reports: 2,
  files_bytes: 48 * MB,
  all_bytes: 50 * MB,
  skipped: [],
  ...over,
});

describe("Delete on an investigation", () => {
  it("is for who started it and the LUMINA Admin, once it no longer works", () => {
    expect(whyNotDelete(brief(), false)).toBeNull();
    expect(whyNotDelete(brief({ mine: false }), false)).toMatch(/Only Asha Rao/);
    expect(whyNotDelete(brief({ mine: false }), true)).toBeNull();
    expect(whyNotDelete(brief({ status: "running" }), false)).toMatch(/Cancel it first/);
    expect(whyNotDelete(brief({ status: "waiting" }), false)).toBeNull();
  });

  it("asks what to delete, and deletes only the log files unless told otherwise", async () => {
    vi.spyOn(api, "deletePlan").mockResolvedValue(plan());
    const remove = vi
      .spyOn(api, "deleteInvestigation")
      .mockResolvedValue({ investigations: 1, test_runs: 0, freed_bytes: 48 * MB, skipped: [] });
    const onDeleted = vi.fn();
    render(<DeleteInvestigation inv={brief()} onDeleted={onDeleted} />);
    fireEvent.click(screen.getByRole("button", { name: /^Delete BRK-12/ }));
    expect(await screen.findByText(/frees 48 MB/)).toBeTruthy();
    expect(screen.getByText(/2 reports go too, and links to them stop working/)).toBeTruthy();
    expect(remove).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete the log files" }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("i1", "files", false));
    await waitFor(() => expect(onDeleted).toHaveBeenCalledWith("files", false));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("offers only everything once the files are gone, and shows why a delete failed", async () => {
    vi.spyOn(api, "deletePlan").mockResolvedValue(plan({ files_bytes: 0, all_bytes: MB }));
    const remove = vi.spyOn(api, "deleteInvestigation").mockRejectedValue(new Error("Brakes is locked."));
    const onDeleted = vi.fn();
    render(
      <DeleteInvestigation
        inv={brief({ files_deleted_at: "2026-12-01T10:00:00Z", files_deleted_by: "Admin" })}
        onDeleted={onDeleted}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /^Delete BRK-12/ }));
    const files = (await screen.findByRole("radio", { name: /keep the report/ })) as HTMLInputElement;
    expect(files.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("i1", "all", false));
    expect(await screen.findByText("Brakes is locked.")).toBeTruthy();
    expect(onDeleted).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Keep" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("is in the list for your own investigations only", () => {
    render(
      <MemoryRouter>
        <InvestigationsTable
          items={[
            brief(),
            brief({ id: "i2", ticket_key: "BRK-13", started_by: "Ravi K", mine: false }),
            brief({ id: "i3", ticket_key: "BRK-14", files_deleted_at: "2026-12-01T10:00:00Z" }),
          ]}
          empty=""
          onDeleted={() => undefined}
        />
      </MemoryRouter>,
    );
    expect(screen.getByRole("button", { name: /Delete BRK-12/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Delete BRK-13/ })).toBeNull();
    expect(screen.getByText("deleted").title).toMatch(/Log files deleted .* by/);
  });

  it("is told in the conversation", () => {
    const feed = buildFeed([
      { id: 1, turn_id: null, kind: "files_deleted", data: { by: "Asha Rao" }, created_at: "2026-12-01T10:00:00Z" },
    ]);
    expect(feed.items).toMatchObject([{ type: "note", text: "Asha Rao deleted the log files of this investigation." }]);
  });
});

describe("Delete in the sidebar", () => {
  /** Says where the browser is, and how often something was deleted beside the page. */
  function Page() {
    const { deletions } = useShell();
    return <span data-testid="page">{`${useLocation().pathname} ${deletions}`}</span>;
  }
  const page = () => screen.getByTestId("page").textContent;
  const trash = (name: RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;

  async function sidebar(address: string, ...items: InvestigationBrief[]) {
    vi.spyOn(api, "projects").mockResolvedValue([]);
    const list = vi.spyOn(api, "investigations").mockResolvedValue(items);
    vi.spyOn(api, "deletePlan").mockResolvedValue(plan());
    const remove = vi
      .spyOn(api, "deleteInvestigation")
      .mockResolvedValue({ investigations: 1, test_runs: 0, freed_bytes: 50 * MB, skipped: [] });
    render(
      <MemoryRouter initialEntries={[address]}>
        <Routes>
          <Route element={<AppShell />}>
            <Route path="*" element={<Page />} />
          </Route>
        </Routes>
      </MemoryRouter>,
    );
    await screen.findAllByText(/^BRK-/);
    return { list, remove };
  }
  async function deleteAll() {
    fireEvent.click(await screen.findByRole("radio", { name: /Delete everything/ }));
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  }

  it("is on your own investigations, and on all for the LUMINA Admin", async () => {
    const items = [
      brief(),
      brief({ id: "i2", ticket_key: "BRK-13", started_by: "Ravi K", mine: false }),
      brief({ id: "i3", ticket_key: "BRK-14", status: "running" }),
    ];
    await sidebar("/", ...items);
    expect(trash(/Delete BRK-12/).disabled).toBe(false);
    expect(screen.queryByRole("button", { name: /Delete BRK-13/ })).toBeNull();
    expect(trash(/Delete BRK-14/).disabled).toBe(true);
    expect(trash(/Delete BRK-14/).title).toMatch(/Cancel it first/);
    cleanup();
    setLogin(aLogin());
    await sidebar("/", ...items);
    expect(trash(/Delete BRK-13/).disabled).toBe(false);
  });

  it("leaves the page of the investigation that is gone, and no other page", async () => {
    const { list, remove } = await sidebar("/investigations/i1", brief(), brief({ id: "i2", ticket_key: "BRK-13" }));
    fireEvent.click(trash(/Delete BRK-13/));
    // The dialog stays when the list loads again without it.
    list.mockResolvedValue([brief()]);
    await deleteAll();
    expect(remove).toHaveBeenLastCalledWith("i2", "all", false);
    expect(page()).toBe("/investigations/i1 1");
    await waitFor(() => expect(screen.queryByText("BRK-13")).toBeNull());
    fireEvent.click(trash(/Delete BRK-12/));
    await deleteAll();
    await waitFor(() => expect(page()).toBe("/investigations 1"));
  });

  it("stays on the page when only the log files go, and the list says so", async () => {
    const { list, remove } = await sidebar("/investigations/i1", brief());
    fireEvent.click(trash(/Delete BRK-12/));
    list.mockResolvedValue([brief({ files_deleted_at: "2026-12-01T10:00:00Z" })]);
    fireEvent.click(await screen.findByRole("button", { name: "Delete the log files" }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("i1", "files", false));
    expect(await screen.findByText(/log files deleted/)).toBeTruthy();
    expect(page()).toBe("/investigations/i1 1");
  });

  it("goes to the run that is left when only the open run was deleted", async () => {
    const run_group = {
      count: 2, ids: ["i1", "i2"], started_by: "Asha Rao", started_at: "2026-09-01T10:00:00Z",
      active_id: null, active_status: null,
    };
    const { remove } = await sidebar("/investigations/i2", brief({ id: "i2", run_number: 2, run_group }));
    fireEvent.click(trash(/Delete BRK-12/));
    fireEvent.click(await screen.findByRole("button", { name: "Only run 2" }));
    await deleteAll();
    expect(remove).toHaveBeenCalledWith("i2", "all", true);
    await waitFor(() => expect(page()).toBe("/investigations/i1 0"));
  });
});

const stored = (n: number, over: Partial<StorageInvestigation> = {}): StorageInvestigation => ({
  id: `s${n}`,
  project_key: "BRK",
  project_name: "Brakes",
  project_deleted: false,
  ticket_key: `BRK-${n}`,
  title: `Case ${n}`,
  started_by: "Asha Rao",
  created_at: "2026-03-01T10:00:00Z",
  last_activity: "2026-03-02T10:00:00Z",
  status: "completed",
  report_version: 1,
  root_cause_label: "confirmed",
  test_runs: 0,
  bytes: 100 * MB,
  files_deleted_at: null,
  files_deleted_by: null,
  ...over,
});

describe("Storage (LUMINA Admin)", () => {
  function page(total: number) {
    vi.spyOn(storageApi, "state").mockResolvedValue({
      disk_total: 500 * 1024 * MB,
      disk_free: 20 * 1024 * MB,
      stored_files: 40,
      stored_bytes: 900 * MB,
      unused_files: 4,
      unused_bytes: 300 * MB,
      investigations: total,
    });
    vi.spyOn(adminApi, "projects").mockResolvedValue([]);
    const ids = Array.from({ length: total }, (_, n) => `s${n}`);
    return vi.spyOn(storageApi, "investigations").mockImplementation(async (_f, limit, offset) => ({
      ids,
      items: ids.slice(offset, offset + limit).map((_, n) => stored(offset + n)),
    }));
  }

  it("deletes everything that matches in batches, and says what stayed and why", async () => {
    const list = page(120);
    vi.spyOn(storageApi, "plan").mockResolvedValue(plan({ investigations: 119, reports: 119, all_bytes: 1024 * MB }));
    const remove = vi.spyOn(storageApi, "remove").mockImplementation(async (ids) => ({
      investigations: ids.includes("s7") ? ids.length - 1 : ids.length,
      test_runs: 0,
      freed_bytes: ids.length * MB,
      skipped: ids.includes("s7") ? [{ id: "s7", title: "BRK-7: Case 7", reason: "It is still working." }] : [],
    }));
    render(<AdminStorage />);
    expect(await screen.findByText("Case 0")).toBeTruthy();
    expect(screen.getByText("20.00 GB")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Last activity"), { target: { value: "180" } });
    // The old list can't be picked from while the new one loads.
    expect((screen.getByRole("checkbox", { name: "Select this page" }) as HTMLInputElement).disabled).toBe(true);
    await waitFor(() => expect(list.mock.lastCall?.[0]).toMatchObject({ older_than_days: 180 }));
    await screen.findByText("120 investigations");
    fireEvent.click(screen.getByRole("checkbox", { name: "Select this page" }));
    expect(screen.getByText("50 investigations selected")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Select all 120" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete selected" }));
    const dialog = within(await screen.findByRole("dialog"));
    fireEvent.click(await dialog.findByRole("radio", { name: /Delete everything/ }));
    fireEvent.click(dialog.getByRole("button", { name: "Delete 119 investigations" }));

    expect(await screen.findByText("Deleted 119 investigations and freed 120 MB.")).toBeTruthy();
    expect(screen.getByText(/It is still working/)).toBeTruthy();
    expect(remove).toHaveBeenCalledTimes(12);
    expect(new Set(remove.mock.calls.flatMap((c) => c[0])).size).toBe(120);
    expect(remove.mock.calls.every((c) => c[1] === "all")).toBe(true);
    expect((screen.getByRole("button", { name: "Delete selected" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("stops between two batches when asked", async () => {
    page(30);
    vi.spyOn(storageApi, "plan").mockResolvedValue(plan({ investigations: 30 }));
    let release: () => void = () => undefined;
    const remove = vi.spyOn(storageApi, "remove").mockImplementation(async (ids) => {
      await new Promise<void>((r) => (release = r));
      return { investigations: ids.length, test_runs: 0, freed_bytes: MB, skipped: [] };
    });
    render(<AdminStorage />);
    await screen.findByText("Case 0");
    fireEvent.click(screen.getByRole("checkbox", { name: "Select this page" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete selected" }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete the log files" }));
    fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
    release();
    expect(await screen.findByText(/Deleted the log files of 10 investigations .* Stopped before the rest/)).toBeTruthy();
    expect(remove).toHaveBeenCalledTimes(1);
  });

  it("deletes the unused downloads after a second click", async () => {
    page(1);
    const unused = vi
      .spyOn(storageApi, "deleteUnused")
      .mockResolvedValue({ investigations: 0, test_runs: 0, freed_bytes: 300 * MB, skipped: [] });
    render(<AdminStorage />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete them" }));
    expect(unused).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete for good" }));
    expect(await screen.findByText(/freed 300 MB/)).toBeTruthy();
  });
});
