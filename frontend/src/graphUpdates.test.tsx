import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  api, graphApi, type GraphArrival, type GraphPage as Page, type GraphUpdates, type GraphUpdatesAdmin,
  type GraphVersion,
} from "./api";
import { daysText, needsYou, outcomeSentence, outcomeText, teamText } from "./graphUpdates";
import { setCompany } from "./identity";
import { GraphPage } from "./pages/GraphPage";
import { AdminGraphUpdates } from "./pages/admin/AdminGraphUpdates";

const version = (number: number, over: Partial<GraphVersion> = {}): GraphVersion => ({
  id: `v${number}`, number, status: "retired", code_date: "2026-12-20", software_version: "24.12.4",
  built_at_commit: "49e4eb84f02", graphify_version: "0.9.111", live_at: null, deleted_at: null, label: `v${number}`,
  filename: "graphify-out.zip", upload_size: 1000, received: 1000, json_size: 5000, sha256: "x", notes: "",
  make_live_if_pass: true, uploaded_by: "LUMINA", uploaded_role: "system", created_at: "2026-12-24T03:00:00Z",
  checked_at: null, result: "pass", checks: [], stats: {}, diff: null, progress: {}, error: "", override_reason: "",
  live_by: "", retired_at: null, deleted_by: "", investigations: 0, ...over,
});
const arrival = (number: number, outcome: GraphArrival["outcome"]): GraphArrival => ({
  id: number, number, outcome, arrived_at: "2026-12-24T03:00:00Z", filename: "graphify-out.zip", size: 1000,
});
const updates = (over: Partial<GraphUpdates> = {}): GraphUpdates => ({
  state: "ok", folder: "/srv/lumina/new-graphs/SUZ", every_minutes: 10, looked_at: null, problem: "", left: [],
  coming: null, version_id: null, quiet_days: 3, quiet_choices: [1, 3, 7, 14], hold_by: "", hold_at: null,
  tested_builds: ["Graphify 0.9.111"], arrivals: [arrival(2, "live")], ...over,
});
const live = version(2, { status: "live", live_at: "2026-12-24T03:05:00Z", live_by: "LUMINA" });

let page: Page;

beforeEach(() => {
  setCompany(null);
  page = {
    project_key: "SUZ", project_name: "Suzuka", signed_in_as: null, shared_ids: [],
    access: {
      role: "graph_manager", actor: "Ana", project_key: "SUZ", expires_at: "", can_delete: false,
      can_override: false, by_password: true,
    },
    versions: [live, version(1)], updates: updates(),
  };
  vi.spyOn(graphApi, "page").mockImplementation(() => Promise.resolve(page));
  vi.spyOn(graphApi, "graphMd").mockResolvedValue("# map");
  vi.spyOn(api, "limits").mockResolvedValue({ upload_chunk_bytes: 100 } as never);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setCompany(undefined);
});

const show = () =>
  render(
    <MemoryRouter initialEntries={["/graphs/SUZ"]}>
      <Routes>
        <Route path="/graphs/:key" element={<GraphPage />} />
      </Routes>
    </MemoryRouter>,
  );
const card = async () => within(await screen.findByRole("region", { name: "New graphs arrive by themselves" }));

describe("the words", () => {
  it("say what happened to a graph, in days and weeks a person would say", () => {
    expect(outcomeText(arrival(4, "same"))).toBe("The same code as v4, so nothing changed");
    expect(outcomeSentence(arrival(4, "same"))).toBe("It has the same code as v4, so nothing changed.");
    expect(outcomeSentence(arrival(4, "live"))).toBe("It went live as v4.");
    expect([1, 3, 7, 14].map(daysText)).toEqual(["a day", "3 days", "a week", "2 weeks"]);
  });

  it("tell the team every folder and the order of the three steps", () => {
    const text = teamText([{ name: "Suzuka", folder: "/srv/new/SUZ" }, { name: "A", folder: "/srv/new/A" }], ["G 1"]);
    expect(text).toContain("/srv/new/SUZ   Suzuka\n/srv/new/A     A");
    expect(text.indexOf("graph-info.json")).toBeLessThan(text.indexOf("graphify-out.zip.part"));
    expect(text).toContain("built with G 1.");
  });
});

describe("a project's graph page", () => {
  it("is as before while this is switched off", async () => {
    page.updates = null;
    show();
    expect(await screen.findByRole("button", { name: "Upload new graph" })).toBeTruthy();
    expect(screen.queryByRole("region", { name: "New graphs arrive by themselves" })).toBeNull();
    expect(screen.queryByRole("tab", { name: "What came in" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "v1" }));
    fireEvent.click(screen.getByRole("button", { name: "Roll back to this version…" }));
    expect(screen.queryByText("And the graphs that come in by themselves?")).toBeNull();
  });

  it("takes a graph without a software version", async () => {
    page.updates = null;
    const create = vi.spyOn(graphApi, "create").mockReturnValue(new Promise(() => undefined));
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Upload new graph" }));
    const dialog = within(screen.getByRole("dialog"));
    const send = dialog.getByRole("button", { name: "Upload and check" });
    fireEvent.change(dialog.getByLabelText(/Graph file/), { target: { files: [new File(["{}"], "graph.json")] } });
    expect(send).toHaveProperty("disabled", true); // the code date is still needed
    fireEvent.change(dialog.getByLabelText(/Code date/), { target: { value: "2026-12-30" } });
    expect(dialog.getByLabelText(/Software version/)).toHaveProperty("required", false);
    expect(send).toHaveProperty("disabled", false);
    fireEvent.click(send);
    await waitFor(() =>
      expect(create).toHaveBeenCalledWith("SUZ", expect.objectContaining({ code_date: "2026-12-30", software_version: "" })),
    );
  });

  it("shows that everything is fine, and lists what came in", async () => {
    show();
    const c = await card();
    expect(c.getByText("Up to date")).toBeTruthy();
    expect(c.getByText(/It went live as v2\./)).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "What came in" }));
    expect(screen.getByRole("region", { name: "What came in" }).textContent).toContain("Went live as v2");
  });

  it("asks a person about a warning", async () => {
    const v3 = version(3, {
      status: "checked", result: "warn",
      checks: [{ area: "Logs", name: "Fewer log statements", result: "warn", detail: "6 instead of 9" }],
    });
    page.versions = [v3, ...page.versions];
    page.updates = updates({ state: "waiting", version_id: "v3", arrivals: [arrival(3, "waiting")] });
    const set = vi.spyOn(graphApi, "setUpdates").mockResolvedValue(updates());
    show();
    const c = await card();
    expect(c.getByRole("status").textContent).toMatch(/v3 came .* with 1 warning.*v2 stays live\./);
    fireEvent.click(c.getByRole("button", { name: "Keep v2" }));
    await waitFor(() => expect(set).toHaveBeenCalledWith("SUZ", { settled_number: 3 }));
    fireEvent.click(c.getByRole("button", { name: "Make v3 live…" }));
    expect(within(screen.getByRole("dialog")).getByText("Fewer log statements")).toBeTruthy();
  });

  it("has the text for the team when a check failed", async () => {
    const v3 = version(3, {
      status: "checked", result: "fail",
      checks: [{ area: "Build", name: "Graphify build", result: "fail", detail: "0.9.200 isn't tested" }],
    });
    page.versions = [v3, ...page.versions];
    page.updates = updates({ state: "stopped", version_id: "v3" });
    show();
    const c = await card();
    expect(c.getByText("Stopped by a check")).toBeTruthy();
    expect(c.queryByRole("button", { name: /Make v3 live/ })).toBeNull();
    fireEvent.click(c.getByRole("button", { name: "Tell the Graphify team" }));
    expect(screen.getByRole("dialog").textContent).toContain("- Graphify build: 0.9.200 isn't tested");
  });

  it("asks whether to stay when someone goes back to an older graph", async () => {
    const make = vi.spyOn(graphApi, "makeLive").mockResolvedValue(version(1));
    show();
    await card();
    fireEvent.click(screen.getByRole("button", { name: "v1" }));
    fireEvent.click(screen.getByRole("button", { name: "Roll back to this version…" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByRole("radio", { name: /Stay on v1/ })).toHaveProperty("checked", true);
    fireEvent.click(dialog.getByRole("radio", { name: /Take the next new graph/ }));
    fireEvent.click(dialog.getByRole("button", { name: "Roll back" }));
    await waitFor(() => expect(make).toHaveBeenCalledWith("SUZ", "v1", false, "", false, undefined));
  });

  it("looks into the folder when asked, and says when it can't", async () => {
    vi.spyOn(graphApi, "look").mockRejectedValue(new Error("The project is locked."));
    show();
    const c = await card();
    fireEvent.click(c.getByRole("button", { name: "Look now" }));
    expect(await c.findByText("The project is locked.")).toBeTruthy();
  });

  it("doesn't offer to go on with a file that LUMINA is taking itself", async () => {
    page.versions = [version(3, { status: "receiving", result: null }), ...page.versions];
    page.updates = updates({ state: "coming", coming: { stage: "take", filename: "graphify-out.zip", size: 5 } });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "v3" }));
    expect(screen.queryByRole("button", { name: "Continue the upload…" })).toBeNull();
    expect((await card()).getByText("Taken by LUMINA").getAttribute("aria-current")).toBe("true");
  });
});

describe("the page New code graphs in LUMINA Admin", () => {
  const off: GraphUpdatesAdmin = {
    on: false, folder: "/srv/lumina/new-graphs", every_minutes: 10, tested_builds: ["Graphify 0.9.111"], projects: [],
  };
  const project = {
    key: "SUZ", name: "Suzuka", folder: "/srv/lumina/new-graphs/SUZ", state: "stopped" as const, problem: "",
    live, number: 3, last: arrival(3, "stopped"),
  };

  it("is off until someone switches it on", async () => {
    vi.spyOn(graphApi, "updates").mockResolvedValue(off);
    const flip = vi.spyOn(graphApi, "switchUpdates").mockResolvedValue({ ...off, on: true, projects: [project] });
    render(
      <MemoryRouter>
        <AdminGraphUpdates />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Graphs that come in by themselves are switched off")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Switch it on" }));
    expect(await screen.findByText("Graphs come in by themselves. 1 project needs you.")).toBeTruthy();
    expect(flip).toHaveBeenCalledWith(true);
    expect(screen.getByText("Stopped by a check")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "What to ask the Graphify team" }));
    expect(screen.getByRole("dialog").textContent).toContain("/srv/lumina/new-graphs/SUZ   Suzuka");
  });

  it("counts only the projects that need someone", () => {
    expect(needsYou([project, { ...project, state: "ok" }, { ...project, state: "first" }])).toBe(1);
  });
});
