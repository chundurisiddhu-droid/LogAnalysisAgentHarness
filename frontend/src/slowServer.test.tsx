// What people see while LUMINA is slow or has an error, and when they go from one thing to the next before
// the answer is there.
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { setCompany, setLogin, setUserName } from "./identity";
import css from "./styles.css?raw";

type Answer = { status?: number; body: unknown; after?: Promise<unknown> };
/** The answers of a small LUMINA server, by path. */
let answers: Record<string, Answer | ((body: Record<string, unknown>) => Answer)>;
let calls: { path: string; body: Record<string, unknown> }[];

const m1 = { id: "m1", name: "Model One" };
const m2 = { id: "m2", name: "Model Two" };
const project = (key: string, name: string, over = {}) => ({
  id: key, key, name, status: "active", tracker_type: "jira", graph: null, default_model: m2, description: "", ...over,
});
const investigation = (id: string, over = {}) => ({
  id, project_key: "BRK", project_name: "Brakes", ticket_key: null, title: `Title of ${id}`, description: "d",
  additional_request: "", comment_ids: [], status: "completed", status_detail: "", agent: "flow", model_id: "gone",
  model_name: "Old model", started_by: "Asha Rao", mine: true, created_at: "2026-09-01T10:00:00Z",
  updated_at: "2026-09-01T10:00:00Z", input_bytes: 0, file_count: 0, cost: 0, cost_missing: false, input_tokens: 0,
  output_tokens: 0, report_version: null, root_cause_label: null, root_cause: "", files: [], missing: [], turns: [],
  question: null, reports: [], graph: null, files_deleted_at: null, files_deleted_by: null, stages: [], ...over,
});
const never = new Promise(() => undefined);

beforeEach(() => {
  calls = [];
  answers = {
    "/auth/session": { body: { company: false } },
    "/access": { body: { on: false, everything: true, projects: [], lumina_admins: [], news: [], decides: [] } },
    "/projects": { body: [project("BRK", "Brakes"), project("INF", "Infotainment")] },
    "/models": { body: [m1, m2] },
    "/feedback/question": { body: null },
    "/limits": { body: { max_file_bytes: 1, max_investigation_bytes: 1, max_upload_bytes: 1, archive_max_depth: 5, upload_chunk_bytes: 1 } },
  };
  localStorage.clear();
  setLogin(null);
  setCompany(undefined);
  setUserName("Asha Rao");
  vi.stubGlobal("EventSource", class { close() {} });
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const path = String(url).replace("/api/v1", "").split("?")[0];
    const body = init.body ? JSON.parse(init.body as string) : {};
    calls.push({ path, body });
    const known = answers[path] ?? { body: path.endsWith("/events") ? { events: [], last_id: 0 } : [] };
    const { status = 200, body: said, after } = typeof known === "function" ? known(body) : known;
    await after;
    return new Response(JSON.stringify(said), { status });
  });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  setCompany(undefined);
});

function open(path: string) {
  window.history.replaceState(null, "", path);
  return render(<App />);
}
const go = (path: string) =>
  act(async () => {
    window.history.pushState(null, "", path);
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
const value = (name: string | RegExp) => (screen.getByLabelText(name) as HTMLInputElement).value;
const type = (name: string | RegExp, text: string) => fireEvent.change(screen.getByLabelText(name), { target: { value: text } });
const down = { status: 500, body: { detail: "Something went wrong in LUMINA." } };

it("says that it is still loading when an answer takes longer than a moment", async () => {
  let arrive: (v?: unknown) => void = () => undefined;
  answers["/graphs/BRK"] = { ...down, after: never };
  answers["/projects/BRK/graphs"] = { ...down, after: new Promise((done) => (arrive = done)) };
  open("/graphs/BRK");
  const words = await screen.findByText("Still loading…", undefined, { timeout: 3000 });
  expect(words.getAttribute("role")).toBe("status");
  act(() => arrive());
  await screen.findByText("Something went wrong in LUMINA.");
  expect(screen.queryByText("Still loading…")).toBeNull();
});

it("doesn't say that a project is missing when the server had an error", async () => {
  answers["/projects"] = down;
  open("/projects/BRK");
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toBe("Something went wrong in LUMINA.");
  expect(screen.queryByText(/No project with key/)).toBeNull();
});

it("says why the form for a new investigation can't be used, and asks again", async () => {
  answers["/models"] = down;
  open("/new");
  expect((await screen.findByRole("alert")).textContent).toContain("Something went wrong in LUMINA.");
  expect(screen.queryByText(/No models yet/)).toBeNull();
  answers["/models"] = { body: [m1, m2] };
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  expect(value("Model")).toBe("m2"); // the project's own
});

it("starts a new form for another project, without the ticket of the one before", async () => {
  let arrive: (v?: unknown) => void = () => undefined;
  const ticket = { id: "t1", key: "BRK-1", url: "", status: "", priority: "", component: "", reporter: "", versions: null, summary: "Soft pedal", description: "From the ticket", comments: [], attachments: [], investigations: [] };
  answers["/projects/BRK/tickets/fetch"] = { body: ticket };
  open("/new?project=BRK");
  await screen.findByText("project default");
  type(/^Bug ID/, "BRK-1");
  fireEvent.click(screen.getByRole("button", { name: "Fetch details" }));
  await waitFor(() => expect(value(/Bug description/)).toBe("From the ticket"));
  type("Model", "m1");
  type("Project *", "INF");
  await waitFor(() => expect(value(/Bug description/)).toBe(""));
  expect([value(/^Bug ID/), value("Model")]).toEqual(["", "m2"]);

  // An answer for the project before comes too late.
  answers["/projects/INF/tickets/fetch"] = { body: { ...ticket, key: "INF-9" }, after: new Promise((done) => (arrive = done)) };
  type(/^Bug ID/, "INF-9");
  type(/Bug description/, "Typed by hand");
  fireEvent.click(screen.getByRole("button", { name: "Fetch details" }));
  type("Project *", "BRK");
  await act(async () => arrive());
  expect(screen.queryByText("INF-9")).toBeNull();
  expect(value(/Bug description/)).toBe("Typed by hand");
  expect((screen.getByRole("button", { name: "Start investigation" }) as HTMLButtonElement).disabled).toBe(false);
});

it("takes another project when the one in the address is gone", async () => {
  open("/new?project=OLD");
  await screen.findByText("project default");
  expect(value("Project *")).toBe("BRK");
});

it("shows nothing of one investigation on the page of the next, and sends with a model that is there", async () => {
  answers["/investigations/i1"] = { body: investigation("i1") };
  answers["/investigations/i2"] = { body: investigation("i2"), after: never };
  answers["/investigations/i1/messages"] = { body: {} };
  open("/investigations/i1");
  await screen.findByRole("heading", { name: "Title of i1" });
  await waitFor(() => expect(value("Model for the next turn")).toBe("m2"));
  type("Message to LUMINA", "Go on");
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  type("Message to LUMINA", "Go on and on");
  await waitFor(() => expect(value("Message to LUMINA")).toBe("and on")); // typed while it was sent
  expect(calls.find((c) => c.path.endsWith("/messages"))!.body).toMatchObject({ text: "Go on", model_id: "m2" });
  await go("/investigations/i2");
  expect(screen.queryByRole("heading", { name: "Title of i1" })).toBeNull();
  expect(screen.queryByLabelText("Message to LUMINA")).toBeNull();
});

it("says that a page has a fault, instead of an empty window", async () => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  answers["/investigations/i1"] = { body: { ...investigation("i1"), turns: null } };
  answers["/investigations/i2"] = { body: investigation("i2") };
  open("/investigations/i1");
  expect(await screen.findByRole("heading", { name: "This page can't be shown" })).toBeTruthy();
  await go("/investigations/i2");
  expect(await screen.findByRole("heading", { name: "Title of i2" })).toBeTruthy();
});

it("says that an address leads nowhere, not what the server checks", async () => {
  answers["/investigations/cut"] = {
    status: 422,
    body: { detail: [{ loc: ["path", "investigation_id"], msg: "Input should be a valid UUID" }] },
  };
  open("/investigations/cut");
  expect(await screen.findByText("There is nothing at this address.")).toBeTruthy();
});

it("counts all investigations of a project, not only the newest 200", async () => {
  answers["/investigations"] = { body: Array.from({ length: 200 }, (_, n) => investigation(`i${n}`)) };
  answers["/stats"] = { body: [{ key: "BRK", total: 731 }, { key: "INF", total: 12 }] };
  open("/guide/mcp");
  expect((await screen.findByText("731")).className).toBe("ps-cnt");
  expect(screen.getByRole("link", { name: /^Infotainment/ }).textContent).toContain("12");
});

it("draws the tag Not matched as small as the others", () => {
  // jsdom doesn't measure: the rule for an empty page must leave such marks alone.
  expect(css).toContain(".none:where(:not(.wtag, .gr-c, i))");
});
