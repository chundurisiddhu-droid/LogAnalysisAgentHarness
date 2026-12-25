// Signing in with an ID and a password, and giving people theirs (F-40).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  adminApi, graphApi, peopleApi, trackersApi,
  type AdminProject, type People, type Person, type PersonLogin,
} from "./api";
import { getLogin, setCompany, setLogin, setUserName } from "./identity";
import { firstPassword, idFor } from "./passwords";
import { GraphPage } from "./pages/GraphPage";
import { AdminLayout } from "./pages/admin/AdminLayout";
import { AdminPassword } from "./pages/admin/AdminPassword";
import { AdminPeople } from "./pages/admin/AdminPeople";
import { AdminProjectSetup } from "./pages/admin/AdminProjectSetup";
import { aLogin } from "./testing";

/** What the server answers, by "METHOD path". */
let server: Record<string, (body: never, token: string | null) => unknown> = {};
let calls: { what: string; body: unknown; token: string | null }[] = [];

class Refused {
  constructor(
    public status: number,
    public detail: string,
  ) {}
}

const roles = [{ project_key: "SUZ", project_name: "Suzuka", role: "graph_manager" as const }];
const answer = { must_change: false, expires_at: "", ...aLogin({ token: "new" }) };
const session = (over = {}) => ({
  role: "lumina_admin", actor: "Bench tester", expires_at: "", by_password: true, login_id: "bench", shared: false, ...over,
});
const page = (over = {}) => ({
  project_key: "SUZ", project_name: "Suzuka", access: null, signed_in_as: null, shared_ids: [], versions: [], ...over,
});

beforeEach(() => {
  calls = [];
  setUserName("Ana M");
  setCompany(null);
  server = {
    "GET /admin/status": () => ({ has_login: true, shared_ids: ["admin"] }),
    "GET /admin/session": () => session(),
    "GET /auth/session": () => ({ company: false }),
    "GET /admin/company-sign-in": () => ({ mode: "off" }),
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    const what = `${init?.method} ${String(url).replace("/api/v1", "")}`;
    const token = ((init?.headers ?? {}) as Record<string, string>).Authorization?.replace("Bearer ", "") ?? null;
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ what, body, token });
    const said = server[what]?.(body as never, token) ?? {};
    return said instanceof Refused
      ? new Response(JSON.stringify({ detail: said.detail }), { status: said.status })
      : new Response(JSON.stringify(said), { status: 200 });
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setLogin(null);
  setUserName(null);
  setCompany(undefined);
});

const open = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="admin" element={<AdminLayout />}>
          <Route index element={<h1>Projects</h1>} />
          <Route path="people" element={<AdminPeople />} />
          <Route path="projects/:id" element={<AdminProjectSetup />} />
          <Route path="password" element={<AdminPassword />} />
        </Route>
        <Route path="graphs/:key" element={<GraphPage />} />
      </Routes>
    </MemoryRouter>,
  );
const type = async (label: string | RegExp, value: string) =>
  fireEvent.change(await screen.findByLabelText(label), { target: { value } });
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

describe("signing in with an ID and a password", () => {
  it("opens LUMINA Admin, and names the ID of the password from before", async () => {
    server["POST /auth/login"] = () => answer;
    open("/admin");
    expect((await screen.findByText(/has the ID/)).textContent).toContain("now has the ID admin. What you do with it is recorded under the name you typed, Ana M.");
    await type("ID", "bench");
    await type("Password", "wrong");
    server["POST /auth/login"] = () => new Refused(401, "The ID or the password is not right.");
    press("Open LUMINA Admin");
    expect(await screen.findByText("The ID or the password is not right.")).toBeTruthy();

    server["POST /auth/login"] = () => answer;
    press("Open LUMINA Admin");
    expect(await screen.findByRole("heading", { name: "Projects" })).toBeTruthy();
    expect(calls.find((c) => c.what === "GET /admin/session")?.token).toBe("new");
    // The request that signs in never carries a token of before.
    expect(calls.filter((c) => c.what === "POST /auth/login").every((c) => c.token === null)).toBe(true);
  });

  it("asks for a password of one's own after a first one", async () => {
    server["POST /auth/login"] = (body: { new_password?: string }) =>
      body.new_password ? answer : { ...answer, must_change: true, token: null };
    open("/admin");
    await type("ID", "bench");
    await type("Password", "a-first-password");
    press("Open LUMINA Admin");
    await type(/^New password(?! again)/, "short");
    await type(/^New password again/, "short");
    const save = screen.getByRole("button", { name: "Save and go on" });
    expect(save).toHaveProperty("disabled", true);
    await type(/^New password(?! again)/, "only I know this");
    await type(/^New password again/, "only I know that");
    expect(screen.getByText("The two new passwords are different.")).toBeTruthy();
    expect(getLogin()).toBeNull();
    await type(/^New password again/, "only I know this");
    fireEvent.click(save);
    expect(await screen.findByRole("heading", { name: "Projects" })).toBeTruthy();
    expect(calls.filter((c) => c.what === "POST /auth/login").at(-1)?.body).toEqual({
      login_id: "bench", password: "a-first-password", new_password: "only I know this",
    });
  });

  it("opens the pages of all one's projects, with one sign-in", async () => {
    server["GET /projects/SUZ/graphs"] = (_, token) =>
      page(token ? { access: { role: "graph_manager", actor: "Asha Rao", by_password: true } } : { shared_ids: ["suz-graph"] });
    server["POST /auth/login"] = () => ({ ...answer, name: "Asha Rao", admin: false, roles });
    open("/graphs/SUZ");
    expect(await screen.findByText("suz-graph")).toBeTruthy();
    await type("ID", "asha");
    await type("Password", "only I know this");
    press("Open the code graph");
    expect(await screen.findByText("Graph Manager")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Change password" })).toBeTruthy();
    press("Sign out");
    expect(await screen.findByLabelText("ID")).toBeTruthy();
    expect(getLogin()).toBeNull();
  });

  it("tells someone without the role what their ID does open", async () => {
    setLogin(aLogin({ name: "Asha Rao", admin: false, roles }));
    server["GET /projects/CLU/graphs"] = () => page({ project_key: "CLU", project_name: "Cluster", signed_in_as: "Asha Rao" });
    open("/graphs/CLU");
    expect(await screen.findByText("Asha Rao")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Code graph" }).getAttribute("href")).toBe("/graphs/SUZ");
    expect(screen.queryByLabelText("Password")).toBeNull();
    cleanup();
    open("/admin");
    expect(await screen.findByText(/who isn't a LUMINA Admin/)).toBeTruthy();
    press("Sign in with another ID");
    expect(await screen.findByLabelText("ID")).toBeTruthy();
  });

  it("notices when the role is gone, and forgets a sign-in that has ended", async () => {
    setLogin(aLogin());
    server["GET /admin/session"] = () => new Refused(403, "This is for a LUMINA Admin.");
    open("/admin");
    expect(await screen.findByText(/who isn't a LUMINA Admin/)).toBeTruthy();
    cleanup();
    setLogin(aLogin());
    server["GET /admin/session"] = () => new Refused(401, "Your sign-in has ended. Sign in again.");
    open("/admin");
    expect(await screen.findByLabelText("ID")).toBeTruthy();
    expect(getLogin()).toBeNull();
    // A page whose server doesn't know the sign-in any more.
    cleanup();
    setLogin(aLogin());
    server["GET /projects/SUZ/graphs"] = () => page();
    await expect(graphApi.page("SUZ")).resolves.toBeTruthy();
    open("/graphs/SUZ");
    await waitFor(() => expect(getLogin()).toBeNull());
  });

  it("reminds whoever uses the shared login to make their own", async () => {
    setLogin(aLogin({ shared: true, login_id: "admin" }));
    server["GET /admin/session"] = () => session({ shared: true, login_id: "admin" });
    open("/admin/password");
    expect((await screen.findByRole("status")).textContent).toMatch(/You use the login admin/);
    expect(screen.getByText(/Several people use your ID/)).toBeTruthy();
  });

  it("changes one's own password and stays signed in", async () => {
    setLogin(aLogin());
    open("/admin/password");
    await type("Current password", "only I know this");
    await type(/^New password(?! again)/, "an even better one");
    await type(/^New password again/, "an even better one");
    server["POST /auth/password"] = () => new Refused(403, "The current password is not right.");
    press("Change password");
    expect(await screen.findByText("The current password is not right.")).toBeTruthy();
    delete server["POST /auth/password"];
    press("Change password");
    expect(await screen.findByText(/^Changed\./)).toBeTruthy();
    expect(calls.at(-1)?.body).toEqual({ current_password: "only I know this", new_password: "an even better one" });
    expect(getLogin()).not.toBeNull();
    expect((screen.getByLabelText(/^New password(?! again)/) as HTMLInputElement).value).toBe("");
  });
});

describe("giving people their ID", () => {
  const own = (login_id: string, over: Partial<PersonLogin> = {}): PersonLogin => ({
    login_id, shared: false, must_change: false, created_by: "Meera Iyer", created_at: "", ...over,
  });
  const someone = (id: string, name: string, over: Partial<Person> = {}): Person => ({
    id, name, email: "", created_at: "", last_sign_in_at: null, signed_in: false, blocked_at: null, blocked_by: "",
    company: false, login: own(id), admin: false, roles: [], typed_names: [], mcp_keys: 0, ...over,
  });
  const suz = { id: "x1", key: "SUZ", name: "Suzuka", graph: null, tracker_type: "jira", tracker: null, ticket_prefixes: [] } as unknown as AdminProject;
  const clu = { id: "x2", key: "CLU", name: "Cluster", graph: null } as AdminProject;
  const manager = { project_id: "x1", project_key: "SUZ", project_name: "Suzuka", role: "graph_manager", given_by: "", given_at: "" } as const;
  let people: People;

  beforeEach(() => {
    setLogin(aLogin());
    people = {
      people: [
        someone("bench", "Bench tester", { admin: true }),
        someone("admin", "LUMINA Admin", { admin: true, login: own("admin", { shared: true }) }),
        someone("asha", "Asha Rao", { roles: [manager], login: own("asha", { must_change: true }), last_sign_in_at: "2026-12-24T09:00:00Z" }),
        someone("lena", "Lena Vogt", { roles: [manager] }),
      ],
      total: 4,
      typed_names: [{ name: "ravi", investigations: 4, questions: 2, mcp_keys: 1, last_at: null }],
      sign_in_on: false,
    };
    vi.spyOn(peopleApi, "list").mockImplementation(() => Promise.resolve(people));
    vi.spyOn(adminApi, "projects").mockResolvedValue([suz, clu]);
  });

  it("shows who has which ID, and nothing about company accounts", async () => {
    open("/admin/people");
    expect(await screen.findAllByText("Graph Manager of SUZ")).toHaveLength(2);
    expect(screen.getByText("Shared")).toBeTruthy();
    expect(screen.getByText("has a new password")).toBeTruthy();
    expect(screen.queryByText("MCP keys", { selector: "th" })).toBeNull();
    expect(screen.queryByText("Names that were typed")).toBeNull();
    expect(screen.queryByText(/is not on/)).toBeNull();
  });

  it("adds someone with roles in two projects, and shows once what to send them", async () => {
    const add = vi.spyOn(peopleApi, "add").mockResolvedValue(
      someone("zoe", "Zoë Lind", { roles: [{ ...manager, role: "project_admin" }], login: own("zoe.lind", { must_change: true }) }),
    );
    open("/admin/people");
    fireEvent.click(await screen.findByRole("button", { name: "Add a person" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Add a person" }));
    const go = dialog.getByRole("button", { name: "Add" });
    fireEvent.change(dialog.getByLabelText("Name"), { target: { value: "Zoë Lind" } });
    expect(dialog.getByLabelText("ID to sign in with")).toHaveProperty("value", "zoe.lind");
    expect(go).toHaveProperty("disabled", true); // no role yet
    fireEvent.change(dialog.getByLabelText("Project"), { target: { value: "x1" } });
    fireEvent.change(dialog.getByLabelText("Role"), { target: { value: "project_admin" } });
    fireEvent.click(dialog.getByRole("button", { name: "One more project" }));
    expect(within(dialog.getByLabelText("Project 2")).queryByRole("option", { name: "Suzuka (SUZ)" })).toBeNull();
    fireEvent.change(dialog.getByLabelText("Project 2"), { target: { value: "x2" } });
    const password = (dialog.getByLabelText("First password") as HTMLInputElement).value;
    expect(password).toMatch(/^[a-z2-9]{4}-[a-z2-9]{4}-[a-z2-9]{4}$/);
    fireEvent.click(go);
    const text = await screen.findByText(/^LUMINA: .*\/manage\/SUZ/);
    expect(text.textContent).toContain(`ID: zoe.lind\nPassword: ${password}`);
    expect(add).toHaveBeenCalledWith({
      name: "Zoë Lind", login_id: "zoe.lind", password, admin: false,
      roles: [{ project_id: "x1", role: "project_admin" }, { project_id: "x2", role: "graph_manager" }],
    });
  });

  it("gives a new password to who forgot theirs, and removes a login", async () => {
    const set = vi.spyOn(peopleApi, "setPassword").mockResolvedValue(people.people[2]);
    const remove = vi.spyOn(peopleApi, "removeLogin").mockResolvedValue();
    open("/admin/people");
    fireEvent.click(await screen.findByRole("button", { name: "Change Asha Rao" }));
    press("New password…");
    const password = (screen.getByLabelText("First password") as HTMLInputElement).value;
    press("Set this password");
    expect((await screen.findByText(/^LUMINA: /)).textContent).toContain(`Password: ${password}`);
    expect(set).toHaveBeenCalledWith("asha", password);
    press("Done");

    press("Change LUMINA Admin");
    press("Remove…");
    expect(remove).not.toHaveBeenCalled();
    press("Remove admin");
    await waitFor(() => expect(remove).toHaveBeenCalledWith("admin"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    press("Change Bench tester"); // yourself
    expect(screen.queryByRole("button", { name: "Remove…" })).toBeNull();
    expect(screen.getByRole("link", { name: "Change your password" })).toBeTruthy();
  });

  it("gives roles on the project's page too", async () => {
    vi.spyOn(adminApi, "project").mockResolvedValue(suz);
    vi.spyOn(trackersApi, "list").mockReturnValue(new Promise(() => {}));
    vi.spyOn(adminApi, "fileRules").mockReturnValue(new Promise(() => {}));
    open("/admin/projects/x1");
    expect(await screen.findByRole("button", { name: "Take the role of Asha Rao away" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Take the role of Lena Vogt away" })).toBeTruthy();
    expect(within(screen.getByLabelText("Person")).getByRole("option", { name: "Bench tester (bench)" })).toBeTruthy();
    fireEvent.click(screen.getByRole("link", { name: "Add a person" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Add a person" }));
    expect(dialog.getByLabelText("Project")).toHaveProperty("value", "x1");
  });
});

describe("IDs and first passwords", () => {
  it("makes an ID from a name", () => {
    expect(idFor("  Meera  Iyer ")).toBe("meera.iyer");
    expect(idFor("José O'Neill-Peña")).toBe("jose.o.neill.pena");
    expect(idFor("田中")).toBe("");
  });

  it("makes another password each time", () => {
    expect(new Set(Array.from({ length: 50 }, firstPassword)).size).toBe(50);
  });
});
