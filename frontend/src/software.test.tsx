// Several versions of a code graph live at the same time: people choose the software version (F-57).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  api,
  graphApi,
  trackersApi,
  type GraphBrief,
  type GraphPage as Page,
  type GraphVersion,
  type Investigation,
  type Project,
  type Ticket,
  type Tracker,
} from "./api";
import type { ShellContext } from "./components/AppShell";
import { RunAgainDialog, SameAs } from "./components/Runs";
import { setCompany, setUserName } from "./identity";
import { GraphPage } from "./pages/GraphPage";
import { NewInvestigation } from "./pages/NewInvestigation";
import { AdminGraphUpdates } from "./pages/admin/AdminGraphUpdates";
import { AdminTrackers } from "./pages/admin/AdminTrackers";
import { named, softwareText, standsFor } from "./software";

const graph = (number: number, software: string, code_date: string, over: Partial<GraphVersion> = {}): GraphVersion => ({
  id: `g${number}`, number, status: "retired", code_date, software_version: software, built_at_commit: "",
  graphify_version: "0.9.111", live_at: "2026-12-01T03:05:00Z", deleted_at: null, label: `v${number}`,
  filename: "graph.json", upload_size: 1000, received: 1000, json_size: 1000, sha256: "x", notes: "",
  make_live_if_pass: true, uploaded_by: "Gustav", uploaded_role: "graph_manager", created_at: "2026-12-01T03:00:00Z",
  checked_at: null, result: "pass", checks: [], stats: {}, diff: null, progress: {}, error: "", override_reason: "",
  live_by: "Gustav", retired_at: null, deleted_by: "", investigations: 0, ...over,
});
const G4 = graph(4, "1.2.3", "2026-12-28", { status: "live" });
const G3 = graph(3, "1.2.3", "2026-12-19");
const G2 = graph(2, "1.2.2", "2026-12-12", { offered: true });
const G1 = graph(1, "1.2.1", "2026-11-21", { offered: true });
const CHOICE: GraphBrief[] = [G4, G2, G1];

beforeEach(() => {
  setUserName("Asha Rao");
  setCompany(null);
  vi.stubGlobal("EventSource", class { close() {} });
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  setCompany(undefined);
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const project = (graphs: GraphBrief[]) =>
  ({
    id: "p1", key: "IVI", name: "Infotainment", description: "", tracker_type: "jira", agent_choice: false,
    default_model: { id: "m1", name: "Model A" }, status: "active", locked_reason: "", graph: G4, graphs,
  }) as unknown as Project;

describe("the names", () => {
  it("fit when they are the same, or have the same number", () => {
    expect(standsFor(["IVI 1.2.2"], "1.2.2")).toBe(true);
    expect(standsFor([" Main  Line "], "main line")).toBe(true);
    expect(standsFor(["1.2.21", "1.2"], "1.2.2")).toBe(false);
    expect(standsFor(["main"], "")).toBe(false);
    expect(standsFor([], "1.2.2")).toBe(false);
  });

  it("fall back to the date of the code", () => {
    expect(named(G2)).toBe("1.2.2 · code of 12 Dec 2026");
    expect(named({ ...G2, software_version: "" })).toBe("Code of 12 Dec 2026");
    expect(softwareText({ graph: G2, logs_versions: ["1.2.2"] })).toBe("Software 1.2.2");
    expect(softwareText({ graph: G2, logs_versions: [] })).toBe(""); // there was nothing to choose
  });
});

describe("a new investigation", () => {
  const ticket = (over: Partial<Ticket>) =>
    ({
      id: "t1", project_key: "IVI", key: "IVI-342", url: "", summary: "No sound", description: "After a call", status: "",
      priority: "", component: "", reporter: "", created: null, fetched_at: "", comments: [], attachments: [],
      investigations: [], versions: [], graph_version_id: null, ...over,
    }) as Ticket;

  function show(graphs: GraphBrief[] = CHOICE) {
    const reload = vi.fn();
    vi.spyOn(api, "models").mockResolvedValue([{ id: "m1", name: "Model A" }] as never);
    vi.spyOn(api, "limits").mockResolvedValue({ max_file_bytes: 1, max_investigation_bytes: 1 } as never);
    const start = vi.spyOn(api, "startInvestigation").mockResolvedValue({ id: "i1" } as Investigation);
    const context = {
      projects: { data: [project(graphs)], error: null, loading: false, reload },
      reloadInvestigations: () => undefined,
    } as unknown as ShellContext;
    render(
      <MemoryRouter initialEntries={["/new?project=IVI"]}>
        <Routes>
          <Route element={<Outlet context={context} />}>
            <Route path="/new" element={<NewInvestigation />} />
            <Route path="/investigations/:id" element={<p>Started</p>} />
          </Route>
        </Routes>
      </MemoryRouter>,
    );
    return { start, reload };
  }
  const list = () => screen.getByRole("button", { name: /^Software version/ });
  const go = () => screen.getByRole("button", { name: "Start investigation" }) as HTMLButtonElement;
  async function fetchTicket(over: Partial<Ticket>) {
    vi.spyOn(api, "fetchTicket").mockResolvedValue(ticket(over));
    fireEvent.change(await screen.findByLabelText(/^Bug ID/), { target: { value: "IVI-342" } });
    fireEvent.click(screen.getByRole("button", { name: "Fetch details" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getAllByRole("button", { name: /close|cancel/i })[0]);
  }

  it("starts with the project's model, also when the list of models comes first", async () => {
    vi.spyOn(api, "models").mockResolvedValue([{ id: "m0", name: "A model of another endpoint" }, { id: "m1", name: "Model A" }] as never);
    vi.spyOn(api, "limits").mockResolvedValue({ max_file_bytes: 1, max_investigation_bytes: 1 } as never);
    const page = (data: Project[] | null) => (
      <MemoryRouter initialEntries={["/new?project=IVI"]}>
        <Routes>
          <Route element={<Outlet context={{ projects: { data, error: null, loading: !data, reload: vi.fn() } }} />}>
            <Route path="/new" element={<NewInvestigation />} />
          </Route>
        </Routes>
      </MemoryRouter>
    );
    const { rerender } = render(page(null));
    await screen.findByRole("option", { name: "A model of another endpoint" });
    rerender(page([project([])]));
    const model = () => screen.getByLabelText("Model") as HTMLSelectElement;
    expect(model().value).toBe("m1");
    fireEvent.change(model(), { target: { value: "m0" } });
    expect(model().value).toBe("m0");
  });

  it("looks as before when there is nothing to choose", async () => {
    const { start } = show([]);
    expect(await screen.findByText("Code graph v4 · code date 28 Dec 2026")).toBeTruthy();
    expect(screen.queryByText("Software version")).toBeNull();
    fireEvent.change(screen.getByLabelText(/^Bug description/), { target: { value: "It stops" } });
    fireEvent.click(go());
    await screen.findByText("Started");
    expect("graph_version_id" in start.mock.calls[0][0]).toBe(false);
  });

  it("starts with the default, or with what a person chooses", async () => {
    const { start } = show();
    expect((await screen.findByRole("button", { name: /^Software version/ })).textContent).toContain("1.2.3");
    fireEvent.click(list());
    const options = within(screen.getByRole("listbox")).getAllByRole("option");
    expect(options.map((o) => o.getAttribute("aria-selected"))).toEqual(["true", "false", "false"]);
    expect(options[0].textContent).toContain("Newest");
    expect(document.activeElement).toBe(options[0]);
    fireEvent.keyDown(options[0], { key: "ArrowDown" });
    expect(document.activeElement).toBe(options[1]);
    fireEvent.click(options[1]);
    expect(screen.queryByRole("listbox")).toBeNull();
    fireEvent.change(screen.getByLabelText(/^Bug description/), { target: { value: "It stops" } });
    fireEvent.click(go());
    await screen.findByText("Started");
    expect(start.mock.calls[0][0].graph_version_id).toBe("g2");
  });

  it("takes the version of the ticket, until a person takes another one", async () => {
    show();
    await fetchTicket({ versions: ["1.2.2"], graph_version_id: "g2" });
    expect(list().textContent).toContain("1.2.2");
    expect(screen.getByText("The ticket says 1.2.2, so LUMINA chose it. You can change it.")).toBeTruthy();
    fireEvent.click(list());
    expect(screen.getByRole("option", { name: /In the ticket/ }).textContent).toContain("1.2.2");
    fireEvent.click(screen.getByRole("option", { name: /1\.2\.3/ }));
    expect(screen.getByText(/The ticket says 1\.2\.2, and you chose 1\.2\.3\./)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Take 1.2.2" }));
    expect(list().textContent).toContain("1.2.2");
  });

  it("waits for a person when no code graph fits the ticket", async () => {
    const { start, reload } = show();
    await fetchTicket({ versions: ["1.1.9"] });
    expect(list().textContent).toContain("Choose a version");
    expect(screen.getByText(/there is no code graph for it\. Choose the version that is nearest\./)).toBeTruthy();
    expect(go().disabled).toBe(true);
    fireEvent.click(list());
    fireEvent.click(screen.getByRole("option", { name: /1\.2\.1/ }));
    expect(screen.getByText(/The agent is told that the code can differ\./)).toBeTruthy();
    // Someone took this version out meanwhile.
    start.mockRejectedValue(new Error("This software version can't be chosen any more. Choose another one."));
    fireEvent.click(go());
    expect(await screen.findByText(/can't be chosen any more/)).toBeTruthy();
    expect(reload).toHaveBeenCalled();
  });
});

describe("Run again", () => {
  const inv = (over: Partial<Investigation> = {}) =>
    ({
      id: "i1", project_key: "IVI", ticket_key: "IVI-342", comment_ids: [], files: [{ turn_number: null }], agent: "flow",
      graph: G2, logs_versions: ["1.2.2"], other_software: "", run_number: 1,
      runs: [{ id: "i1", number: 1, model_name: "Model A" }], ...over,
    }) as unknown as Investigation;
  const show = (what: Investigation) => {
    vi.spyOn(api, "models").mockResolvedValue([{ id: "m1", name: "Model A" }] as never);
    vi.spyOn(api, "startStatus").mockReturnValue(new Promise(() => undefined));
    const context = { projects: { data: [project(CHOICE)] }, reloadInvestigations: () => undefined } as unknown as ShellContext;
    render(
      <MemoryRouter>
        <Routes>
          <Route element={<Outlet context={context} />}>
            <Route path="/" element={<RunAgainDialog inv={what} onClose={() => undefined} />} />
            <Route path="*" element={<p>Opened</p>} />
          </Route>
        </Routes>
      </MemoryRouter>,
    );
    return vi.spyOn(api, "runAgain").mockResolvedValue(inv({ id: "i2" }));
  };

  it("offers the versions, and says what another one means", async () => {
    vi.spyOn(api, "runPlan").mockResolvedValue({ number: 2, said: [], graphs: CHOICE });
    const start = show(inv());
    const pick = (await screen.findByLabelText("Software version")) as HTMLSelectElement;
    expect(screen.getByRole("heading", { name: "Run again" })).toBeTruthy();
    expect(pick.selectedOptions[0].textContent).toBe("1.2.2 · code of 12 Dec 2026 (used in run 1)");
    expect(screen.getByText("The same stages for the same inputs, and the same code graph (1.2.2).")).toBeTruthy();
    expect(screen.queryByText(/were written by/)).toBeNull();
    fireEvent.change(pick, { target: { value: "g4" } });
    expect(screen.getByText(/The logs were written by 1\.2\.2\. Some lines can be missing or different in the code of 1\.2\.3/)).toBeTruthy();
    expect(screen.getByText("The same stages for the same inputs, and the code of 1.2.3.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Start run 2" }));
    await waitFor(() => expect(start).toHaveBeenCalledWith("i1", "m1", true, undefined, "g4"));
  });

  it("says in the new run what is the same", () => {
    const runs = [{ number: 1, software: "1.2.2" }, { number: 2, software: "1.2.3" }] as Investigation["runs"];
    const { container, rerender } = render(
      <SameAs inv={inv({ graph: G4, run_number: 2, runs, run_from: { id: "i1", number: 1, said: 0 } })} />,
    );
    expect(container.textContent).toContain("Same ticket and files as run 1, with the code of 1.2.3.");
    rerender(<SameAs inv={inv({ run_number: 2, runs: [], run_from: { id: "i1", number: 1, said: 0 } })} />);
    expect(container.textContent).toContain("Same ticket, files and code graph as run 1.");
  });
});

describe("the code graph page", () => {
  const show = (over: Partial<Page> = {}) => {
    const page: Page = {
      project_key: "IVI", project_name: "Infotainment", signed_in_as: null, updates: null, several: true,
      access: {
        role: "graph_manager", actor: "Ana", project_key: "IVI", expires_at: "", can_delete: true, can_override: true,
        by_password: true,
      },
      versions: [G4, G3, G2, G1], ...over,
    };
    vi.spyOn(graphApi, "page").mockResolvedValue(page);
    vi.spyOn(graphApi, "graphMd").mockResolvedValue("# map");
    vi.spyOn(api, "limits").mockResolvedValue({ upload_chunk_bytes: 100 } as never);
    render(
      <MemoryRouter initialEntries={["/graphs/IVI"]}>
        <Routes>
          <Route path="/graphs/:key" element={<GraphPage />} />
        </Routes>
      </MemoryRouter>,
    );
  };
  const rows = async () => (await screen.findAllByRole("row")).slice(1).map((r) => r.lastElementChild!.textContent);
  const pick = (name: string) => fireEvent.click(within(screen.getByRole("table")).getAllByRole("button", { name })[0]);

  it("shows which versions people can choose, and what became of the others", async () => {
    show({ versions: [G4, G3, G2, graph(1, "1.2.1", "2026-11-21")] });
    expect(await rows()).toEqual(["LiveDefault", "Replaced", "Live", "Not in the list"]);
    expect(screen.getByText("People choose between 2 versions")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Take out of the list…" })).toBeNull(); // the default stays
    expect(screen.getByText(/To take it out, make another version the default\./)).toBeTruthy();
  });

  it("takes a version out, and makes one the default", async () => {
    show();
    await rows();
    pick("1.2.2");
    expect(screen.queryByRole("button", { name: "Delete…" })).toBeNull();
    const live = vi.spyOn(graphApi, "makeLive").mockResolvedValue(G2);
    fireEvent.click(screen.getByRole("button", { name: "Make it the default" }));
    await waitFor(() => expect(live).toHaveBeenCalledWith("IVI", "g2", false, "", undefined, undefined, true));
    const out = vi.spyOn(graphApi, "takeOut").mockResolvedValue(G2);
    fireEvent.click(await screen.findByRole("button", { name: "Take out of the list…" }));
    fireEvent.click(within(screen.getByRole("dialog", { name: "Take 1.2.2 out of the list?" })).getByRole("button", { name: "Take out" }));
    await waitFor(() => expect(out).toHaveBeenCalledWith("IVI", "g2"));
  });

  it("asks which one is chosen at first when a new software version joins", async () => {
    const fresh = graph(5, "1.2.4", "2026-12-30", { status: "checked", live_at: null });
    show({ versions: [fresh, G4, G2] });
    await rows();
    pick("1.2.4");
    fireEvent.click(screen.getByRole("button", { name: "Make live…" }));
    const dialog = within(screen.getByRole("dialog", { name: "Make 1.2.4 live?" }));
    expect(dialog.getByText(/1\.2\.3 and 1\.2\.2 stay in the list\./)).toBeTruthy();
    expect((dialog.getByRole("radio", { name: /1\.2\.4, the new one/ }) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(dialog.getByRole("radio", { name: /Still 1\.2\.3/ }));
    const live = vi.spyOn(graphApi, "makeLive").mockResolvedValue(fresh);
    fireEvent.click(dialog.getByRole("button", { name: "Make live" }));
    await waitFor(() => expect(live).toHaveBeenCalledWith("IVI", "g5", false, "", undefined, undefined, false));
  });

  it("says which graph gives way when the software is in the list already", async () => {
    show();
    await rows();
    fireEvent.click(within(screen.getByRole("table")).getAllByRole("button", { name: "1.2.3" })[1]);
    fireEvent.click(screen.getByRole("button", { name: "Make live…" }));
    const dialog = screen.getByRole("dialog", { name: "Make 1.2.3 with graph v3 live?" });
    expect(dialog.textContent).toContain("The list already has 1.2.3, with graph v4. Graph v3 takes its place");
    expect(within(dialog).queryByRole("radio")).toBeNull();
  });

  it("says that only one graph without a software version can be in the list", async () => {
    show({ versions: [G4, graph(6, "", "2026-12-30", { status: "checked", live_at: null }), graph(5, "", "2026-12-12", { offered: true })] });
    await rows();
    fireEvent.click(screen.getByRole("button", { name: "Upload new graph" }));
    expect(screen.getByText("People choose by it. Only one graph without a version can be in the list")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    pick("Not given"); // the newer one
    fireEvent.click(screen.getByRole("button", { name: "Make live…" }));
    expect((await screen.findByRole("dialog")).textContent).toContain(
      "Graph v5 in the list doesn't say its software version either, so graph v6 takes its place.",
    );
  });

  it("is as before while it is switched off", async () => {
    show({ several: false, versions: [G4, G3] });
    expect(await screen.findByText(/^Agents use/)).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Version" })).toBeTruthy();
    expect(screen.queryByText("Default")).toBeNull();
  });
});

describe("LUMINA Admin", () => {
  it("has the switch, which is off at first", async () => {
    vi.spyOn(graphApi, "updates").mockResolvedValue({ on: false, folder: "/x", every_minutes: 10, tested_builds: [], projects: [] });
    vi.spyOn(graphApi, "choice").mockResolvedValue({ on: false, projects: [] });
    const flip = vi.spyOn(graphApi, "switchChoice").mockResolvedValue({
      on: true, projects: [{ key: "IVI", name: "Infotainment", versions: CHOICE, default: "g4" }],
    });
    render(<MemoryRouter><AdminGraphUpdates /></MemoryRouter>);
    const card = within(await screen.findByRole("region", { name: "Several versions at the same time" }));
    expect(card.getByText("Off")).toBeTruthy();
    fireEvent.click(card.getByRole("button", { name: "Let several versions be live" }));
    expect(await card.findByText("1.2.3, 1.2.2 and 1.2.1")).toBeTruthy();
    expect(flip).toHaveBeenCalledWith(true);
  });

  it("asks for the ticket's field only while it is on, and keeps what else is stored", async () => {
    const jira = { id: "t1", name: "Jira", tracker_type: "jira", mode: "live", base_url: "https://jira.example.com", projects: [], extra: { fields: 1 } } as unknown as Tracker;
    vi.spyOn(trackersApi, "list").mockResolvedValue([jira]);
    vi.spyOn(trackersApi, "test").mockResolvedValue({ ok: true, message: "" });
    const choice = vi.spyOn(graphApi, "choice").mockResolvedValue({ on: false, projects: [] });
    const save = vi.spyOn(trackersApi, "update").mockResolvedValue(jira);
    const open = async () => {
      render(<MemoryRouter><AdminTrackers /></MemoryRouter>);
      fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
      await waitFor(() => expect(choice).toHaveBeenCalled());
    };
    await open();
    expect(screen.queryByLabelText(/Field with the software version/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Save and test" }));
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect("extra" in save.mock.calls[0][1]).toBe(false);
    cleanup();
    choice.mockResolvedValue({ on: true, projects: [] });
    await open();
    fireEvent.change(await screen.findByLabelText(/Field with the software version/), { target: { value: " customfield_10042 " } });
    fireEvent.click(screen.getByRole("button", { name: "Save and test" }));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(2));
    expect(save.mock.calls[1][1].extra).toEqual({ fields: 1, version_field: "customfield_10042" });
  });
});
