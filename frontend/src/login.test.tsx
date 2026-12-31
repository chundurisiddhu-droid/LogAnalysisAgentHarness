// The page Admin login, the one-time link, and giving people their ID (F-40).
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  adminApi, graphApi, peopleApi, trackersApi,
  type AdminProject, type People, type Person, type PersonLogin,
} from "./api";
import { getLogin, getUserName, setCompany, setLogin, setLuminaAdmins, setUserName, useUserName, type Role } from "./identity";
import { AdminLogin, StartPage } from "./pages/AdminLogin";
import { firstPassword, idFor, linkFor, readLink } from "./passwords";
import { GraphPage } from "./pages/GraphPage";
import { AdminLayout } from "./pages/admin/AdminLayout";
import { AdminPassword } from "./pages/admin/AdminPassword";
import { AdminPeople } from "./pages/admin/AdminPeople";
import { AdminProject as ProjectPage } from "./pages/admin/AdminProject";
import { ManagePage } from "./pages/ManagePage";
import { ownPage } from "./roles";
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

const looksAfter = (key: string, name: string, role: Role["role"] = "graph_manager"): Role => ({
  project_key: key, project_name: name, role, given_by: "Kim Tanaka", given_at: "2026-12-30T09:00:00Z",
});
const roles = [looksAfter("SUZ", "Suzuka")];
const answer = { must_change: false, name_needed: false, ...aLogin({ token: "new" }) };
const session = (over = {}) => ({
  role: "lumina_admin", actor: "Bench tester", expires_at: "", by_password: true, login_id: "bench", shared: false, ...over,
});
const page = (over = {}) => ({
  project_key: "SUZ", project_name: "Suzuka", access: null, signed_in_as: null, versions: [], ...over,
});

beforeEach(() => {
  calls = [];
  setUserName("Ana M");
  setCompany(null);
  server = {
    "GET /admin/status": () => ({ has_login: true }),
    "GET /admin/session": () => session(),
    "GET /auth/session": () => ({ company: false }),
    "GET /admin/company-sign-in": () => ({ mode: "off" }),
    "GET /admin/home": () => ({ health: [], needs: [], projects: [], this_week: 0, running: 0 }),
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    const what = `${init?.method ?? "GET"} ${String(url).replace("/api/v1", "")}`;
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
  setLuminaAdmins([]);
});

const open = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="admin" element={<AdminLayout />}>
          <Route index element={<h1>Home</h1>} />
          <Route path="people" element={<AdminPeople />} />
          <Route path="projects/:key/:part" element={<ProjectPage />} />
          <Route path="password" element={<AdminPassword />} />
        </Route>
        <Route path="login" element={<AdminLogin />} />
        <Route path="start" element={<StartPage />} />
        <Route path="graphs/:key" element={<GraphPage />} />
        <Route path="manage/:key" element={<ManagePage />} />
        <Route path="/" element={<h1>Dashboard</h1>} />
      </Routes>
    </MemoryRouter>,
  );
const type = async (label: string | RegExp, value: string) =>
  fireEvent.change(await screen.findByLabelText(label), { target: { value } });
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

const logIn = async (id: string, password: string) => {
  await type("ID", id);
  await type("Password", password);
  press("Log in");
};
const logins = () => calls.filter((c) => c.what === "POST /auth/login");

describe("Admin login", () => {
  it("opens LUMINA Admin for a LUMINA Admin, and says how long it lasts", async () => {
    server["POST /auth/login"] = () => new Refused(401, "The ID or the password is not right.");
    open("/login");
    expect(await screen.findByRole("heading", { name: "Admin login" })).toBeTruthy();
    await logIn("bench", "wrong");
    expect((await screen.findByRole("alert")).textContent).toBe("The ID or the password is not right.");

    server["POST /auth/login"] = () => ({ ...answer, expires_at: new Date(Date.now() + 12 * 3600_000).toISOString() });
    press("Log in");
    expect(await screen.findByRole("heading", { name: "Home" })).toBeTruthy();
    expect(screen.getByText(/You are signed in until .*, in every tab of this browser/)).toBeTruthy();
    expect(calls.find((c) => c.what === "GET /admin/session")?.token).toBe("new");
    // The request that logs in never carries a token of before.
    expect(logins().every((c) => c.token === null)).toBe(true);
  });

  it.each([
    ["the project of a Graph Manager", roles, "/projects/SUZ/graphs", "graph_manager", "Graph Manager"],
    ["the first of a Project Admin's projects", [looksAfter("CLU", "Cluster", "project_admin"), ...roles], "/projects/CLU/agent-setup", "project_admin", "Project Admin"],
  ])("opens %s", async (_, theirs, path, role, label) => {
    const theirPage = () =>
      page({
        project_key: theirs[0].project_key, project_name: theirs[0].project_name, scope: "project",
        access: { role, actor: "Asha Rao", by_password: true },
        test_runs: [], tools: [], models: [], items: [], global_items: [], global_skills: [],
        contents: { files: [], problems: [], skills: [], subagents: [], scripts: [], docs: 0, bytes: 0 },
      });
    server[`GET ${path}`] = theirPage;
    server[`GET /agent-setup/${theirs[0].project_key}`] = theirPage;
    server["POST /auth/login"] = () => ({ ...answer, name: "Asha Rao", admin: false, roles: theirs });
    open("/login");
    await logIn("asha", "only I know this");
    expect(await screen.findByText(label)).toBeTruthy();
    expect(getUserName()).toBe("Asha Rao"); // the ID brings the name
  });

  it("names no ID, and says whom to ask", async () => {
    open("/login");
    await screen.findByLabelText("ID");
    expect(document.body.textContent).not.toMatch(/suz-|-admin|bench/);
    press("I forgot my ID or password");
    expect(screen.getByText(/Ask a LUMINA Admin\. You get a new link/)).toBeTruthy();
  });

  it("asks for a name when several people use the ID", async () => {
    server["POST /auth/login"] = () =>
      getUserName() ? { ...answer, shared: true, login_id: "admin" } : { ...answer, shared: true, token: null, name_needed: true };
    setUserName(null);
    open("/login");
    await logIn("admin", "everybody knows this");
    await type(/^Your name/, " Ana  M ");
    expect(getLogin()).toBeNull();
    press("Log in");
    expect(await screen.findByRole("heading", { name: "Home" })).toBeTruthy();
    expect(getUserName()).toBe("Ana M");
  });

  it("comes before a page of a role, and leads back to it", async () => {
    server["GET /projects/SUZ/graphs"] = (_, token) =>
      page(token ? { access: { role: "graph_manager", actor: "Asha Rao", by_password: true } } : {});
    server["POST /auth/login"] = () => ({ ...answer, name: "Asha Rao", admin: false, roles: [looksAfter("CLU", "Cluster"), ...roles] });
    open("/graphs/SUZ");
    await logIn("asha", "only I know this");
    expect(await screen.findByText("Graph Manager")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Suzuka" })).toBeTruthy(); // not Cluster, the first one
    expect(screen.getByRole("button", { name: "My password" })).toBeTruthy();
    press("Sign out");
    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeTruthy();
    expect(getLogin()).toBeNull();
    cleanup();
    open("/admin/people");
    expect(await screen.findByRole("heading", { name: "Admin login" })).toBeTruthy();
  });

  it("goes back only to a page of LUMINA", () => {
    expect(ownPage("/graphs/SUZ?x=1#a")).toBe("/graphs/SUZ?x=1#a");
    for (const to of [null, "", "https://evil.example", "//evil.example", "/\\evil.example", "/\t/evil.example", "graphs/SUZ", "/login", "/login?to=/", "/start#a.b"])
      expect(ownPage(to), String(to)).toBeNull();
  });

  it("tells someone on another's page what they do look after, and whom to ask", async () => {
    setLogin(aLogin({ name: "Asha Rao", admin: false, roles }));
    server["GET /auth/session"] = () => ({ company: false, lumina_admins: ["Kim Tanaka", "Ravi Nair"] });
    server["GET /projects/CLU/graphs"] = () => page({ project_key: "CLU", project_name: "Cluster", signed_in_as: "Asha Rao" });
    open("/graphs/CLU");
    expect(await screen.findByRole("heading", { name: "You don't look after Cluster" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Manage Suzuka" }).getAttribute("href")).toBe("/graphs/SUZ");
    expect(screen.getByRole("link", { name: "See the investigations of Cluster" }).getAttribute("href")).toBe("/projects/CLU");
    expect(await screen.findByText(/Ask Kim Tanaka or Ravi Nair, who gives you the role/)).toBeTruthy();
    cleanup();
    server["GET /admin/session"] = () => new Refused(403, "This is for a LUMINA Admin.");
    open("/admin");
    expect(await screen.findByRole("heading", { name: "This page is for LUMINA Admins" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Manage Suzuka" })).toBeTruthy();
    press("Log in with another ID");
    expect(await screen.findByLabelText("ID")).toBeTruthy();
  });

  it("notices when the role is gone, and forgets a login that has ended", async () => {
    setLogin(aLogin());
    server["GET /admin/session"] = () => new Refused(403, "This is for a LUMINA Admin.");
    open("/admin");
    expect(await screen.findByText("This page is for LUMINA Admins")).toBeTruthy();
    cleanup();
    setLogin(aLogin());
    server["GET /admin/session"] = () => new Refused(401, "Your sign-in has ended. Sign in again.");
    open("/admin");
    expect(await screen.findByLabelText("ID")).toBeTruthy();
    expect(getLogin()).toBeNull();
    // A page whose server doesn't know the login any more.
    cleanup();
    setLogin(aLogin());
    server["GET /projects/SUZ/graphs"] = () => page();
    await expect(graphApi.page("SUZ")).resolves.toBeTruthy();
    open("/graphs/SUZ");
    await waitFor(() => expect(getLogin()).toBeNull());
  });
});

describe("a login in this browser", () => {
  afterEach(() => void vi.useRealTimers());

  it("counts in every tab, and signing out does too", async () => {
    open("/login");
    await screen.findByLabelText("ID");
    // Another tab logs in: this one hears of it from the browser.
    localStorage.setItem("lumina.login", JSON.stringify(aLogin()));
    act(() => void window.dispatchEvent(new StorageEvent("storage", { key: "lumina.login" })));
    expect(await screen.findByRole("heading", { name: "Home" })).toBeTruthy();
    localStorage.removeItem("lumina.login");
    act(() => void window.dispatchEvent(new StorageEvent("storage", { key: "lumina.login" })));
    expect(await screen.findByLabelText("ID")).toBeTruthy();
  });

  it("ends by itself, when the server ends it", () => {
    vi.useFakeTimers();
    setUserName("Ana");
    setLogin(aLogin({ expires_at: new Date(Date.now() + 60_000).toISOString() }));
    const Name = () => <p>{useUserName()}</p>;
    render(<Name />);
    expect(screen.getByText("Bench tester")).toBeTruthy();
    act(() => void vi.advanceTimersByTime(61_000));
    expect(getLogin()).toBeNull();
    expect(screen.getByText("Ana")).toBeTruthy(); // what they typed before
  });
});

describe("the one-time link", () => {
  const link = linkFor("asha.rao", "kf7m-9qxw-tb3r");

  it("asks for a password, once, and opens what the person looks after", async () => {
    server["GET /projects/SUZ/graphs"] = () => page({ access: { role: "graph_manager", actor: "Asha Rao", by_password: true } });
    const mine = { ...answer, name: "Asha Rao", login_id: "asha.rao", admin: false, roles };
    server["POST /auth/login"] = (body: { new_password?: string }) =>
      body.new_password ? mine : { ...mine, must_change: true, token: null };
    open(link);
    expect(await screen.findByRole("heading", { name: "Hello Asha Rao, choose your password" })).toBeTruthy();
    expect(screen.getByText(/You are Graph Manager of Suzuka\./)).toBeTruthy();
    const save = screen.getByRole("button", { name: "Save and open my project" });
    await type(/^Password/, "short");
    expect(save).toHaveProperty("disabled", true);
    await type(/^Password/, "only I know this");
    press("Show the password");
    expect(screen.getByLabelText(/^Password/)).toHaveProperty("type", "text");
    expect(getLogin()).toBeNull();
    fireEvent.click(save);
    expect(await screen.findByText("Graph Manager")).toBeTruthy();
    expect(logins().at(-1)?.body).toEqual({
      login_id: "asha.rao", password: "kf7m-9qxw-tb3r", new_password: "only I know this",
    });
  });

  it("says so when it was used, and leads to Admin login", async () => {
    server["POST /auth/login"] = () => new Refused(401, "The ID or the password is not right.");
    open(link);
    expect(await screen.findByRole("heading", { name: "This link doesn't work any more" })).toBeTruthy();
    fireEvent.click(screen.getByRole("link", { name: "Admin login" }));
    expect(await screen.findByLabelText("ID")).toBeTruthy();
    cleanup();
    open("/start"); // cut off by a mail program
    expect(await screen.findByRole("heading", { name: "This link doesn't work any more" })).toBeTruthy();
  });

  it("can be tried again when the server didn't answer", async () => {
    server["POST /auth/login"] = () => new Refused(500, "Something went wrong.");
    open(link);
    expect((await screen.findByRole("alert")).textContent).toBe("Something went wrong.");
    server["POST /auth/login"] = () => ({ ...answer, must_change: true, token: null });
    press("Try again");
    expect(await screen.findByRole("heading", { name: /choose your password$/ })).toBeTruthy();
  });

  it("holds the ID and the first password behind the #", () => {
    expect(link).toBe("/start#asha.rao.kf7m-9qxw-tb3r");
    for (const id of ["asha.rao", "a", "jo_e@x", "a%b", "a#b"])
      expect(readLink(linkFor(id, "ab-cd").replace("/start", ""))).toEqual({ id, first: "ab-cd" });
    for (const hash of ["", "#", "#asha", "#.x", "#%zz.x"]) expect(readLink(hash)).toBeNull();
  });
});

describe("in LUMINA Admin with an ID", () => {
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
      typed_names: [{ name: "ravi", investigations: 4, mcp_keys: 1, last_at: null }],
      earlier: [], sign_in_on: false, access_on: false,
    };
    vi.spyOn(peopleApi, "list").mockImplementation(() => Promise.resolve(people));
    vi.spyOn(adminApi, "projects").mockResolvedValue([suz, clu]);
  });

  it("shows who has which ID, and nothing about company accounts", async () => {
    open("/admin/people");
    expect(await screen.findAllByText("Graph Manager of SUZ")).toHaveLength(2);
    expect(screen.getByText("Shared")).toBeTruthy();
    expect(screen.getByText("has a new link")).toBeTruthy();
    expect(screen.queryByText("MCP keys", { selector: "th" })).toBeNull();
    expect(screen.queryByText("Names that were typed")).toBeNull();
    expect(screen.queryByText(/is not on/)).toBeNull();
  });

  it("adds someone with roles in two projects, and shows once the link to send them", async () => {
    const add = vi.spyOn(peopleApi, "add").mockResolvedValue(
      someone("zoe", "Zoë Lind", { roles: [{ ...manager, role: "project_admin" }], login: own("zoe.lind", { must_change: true }) }),
    );
    open("/admin/people");
    fireEvent.click(await screen.findByRole("button", { name: "Add a person" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Add a person" }));
    const go = dialog.getByRole("button", { name: "Add and get the link" });
    fireEvent.change(dialog.getByLabelText("Name"), { target: { value: "Zoë Lind" } });
    expect(dialog.getByLabelText("ID to log in with")).toHaveProperty("value", "zoe.lind");
    expect(go).toHaveProperty("disabled", true); // no role yet
    fireEvent.change(dialog.getByLabelText("Project"), { target: { value: "x1" } });
    expect(go).toHaveProperty("disabled", true); // nobody is made anything by default
    fireEvent.change(dialog.getByLabelText("Role"), { target: { value: "project_admin" } });
    fireEvent.click(dialog.getByRole("button", { name: "One more project" }));
    expect(within(dialog.getByLabelText("Project 2")).queryByRole("option", { name: "Suzuka (SUZ)" })).toBeNull();
    fireEvent.change(dialog.getByLabelText("Project 2"), { target: { value: "x2" } });
    expect(go).toHaveProperty("disabled", true); // a project without a role
    fireEvent.change(dialog.getByLabelText("Role 2"), { target: { value: "graph_manager" } });
    expect(dialog.queryByLabelText(/password/i)).toBeNull();
    fireEvent.click(go);
    const text = (await screen.findByText(/^Hello Zoë Lind, you are Project Admin of Suzuka in LUMINA\./)).textContent;
    const [, password] = /\/start#zoe\.lind\.([a-z2-9]{4}-[a-z2-9]{4}-[a-z2-9]{4})\n/.exec(text!)!;
    expect(text).toContain("click Admin login at");
    expect(add).toHaveBeenCalledWith({
      name: "Zoë Lind", login_id: "zoe.lind", password, admin: false,
      roles: [{ project_id: "x1", role: "project_admin" }, { project_id: "x2", role: "graph_manager" }],
    });
  });

  it("gives a new link to who forgot their password, and removes a login", async () => {
    const set = vi.spyOn(peopleApi, "setPassword").mockResolvedValue(people.people[2]);
    const remove = vi.spyOn(peopleApi, "removeLogin").mockResolvedValue();
    open("/admin/people");
    fireEvent.click(await screen.findByRole("button", { name: "Change Asha Rao" }));
    press("New link…");
    expect(set).not.toHaveBeenCalled();
    press("Get the link");
    const text = (await screen.findByText(/^Hello Asha Rao, here is a new link for LUMINA\./)).textContent;
    expect(set).toHaveBeenCalledWith("asha", expect.any(String));
    expect(text).toContain(linkFor("asha", set.mock.calls[0][1]));
    press("Done");

    press("Change LUMINA Admin"); // several people use it: a link that works once is nothing for them
    press("New password…");
    const password = (screen.getByLabelText("New password") as HTMLInputElement).value;
    press("Set this password");
    expect((await screen.findByText(/^Click Admin login at/)).textContent).toContain(`ID: admin\nPassword: ${password}`);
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
    vi.spyOn(trackersApi, "list").mockReturnValue(new Promise(() => {}));
    open("/admin/projects/SUZ/people");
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
