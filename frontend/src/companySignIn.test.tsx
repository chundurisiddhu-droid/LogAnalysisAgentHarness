import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { api, type SignInSettings } from "./api";
import { askCompany } from "./companySignIn";
import { getUserName, setCompany, setLogin, setUserName, type Role } from "./identity";
import { aLogin } from "./testing";

const ADDRESS = "https://lumina.example.com";
const settings: SignInSettings = {
  mode: "test", address: ADDRESS, issuer: "https://sign-in.example.com", client_id: "lumina",
  credential_kind: "secret", credential_expires_on: "2027-01-10", name_field: "name", scopes: "openid profile email",
  hours: 12, ca_bundle: "", callback_path: "/api/v1/auth/callback", signed_out_path: "/signed-out",
  expires_in_days: 17, expires_soon: true, signed_in: 0, missing: { off: [], test: [], on: ["Try the sign-in."] },
  test: null,
};

/** A small LUMINA server: ``server.name`` is who the cookie belongs to. */
const server = { company: true, name: null as string | null, admin: false, roles: [] as Role[], settings };
let calls: { method: string; path: string; headers: Record<string, string>; body?: string }[] = [];
const gone = vi.fn<(url: string) => void>();

const answer = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers });

async function serve(url: string, init: RequestInit = {}): Promise<Response> {
  const path = String(url).replace("/api/v1", "");
  const headers = (init.headers ?? {}) as Record<string, string>;
  calls.push({ method: init.method ?? "GET", path, headers, body: init.body as string | undefined });
  if (path === "/auth/session") {
    return answer(server.company ? { company: true, name: server.name, email: "", admin: server.admin, roles: server.roles, lumina_admins: ["Kim Tanaka"], address: ADDRESS } : { company: false });
  }
  if (path === "/auth/sign-out") return answer({ company_url: "https://sign-in.example.com/logout" });
  if (path === "/admin/status") return answer({ has_login: true });
  if (path === "/health") return answer({ status: "ok", database: "ok", version: "1" });
  if (server.company && !server.name && headers.Authorization !== "Bearer by-password") {
    return answer({ detail: "Sign in with your company account first." }, 401, { "X-Lumina-Sign-In": "required" });
  }
  if (path.startsWith("/admin/") && !server.admin && !headers.Authorization) {
    return answer({ detail: "Sign in to LUMINA Admin first." }, 401);
  }
  if (path === "/admin/session") {
    const by_password = !server.admin;
    return answer({ role: "lumina_admin", actor: server.name ?? "password only", expires_at: "", by_password, login_id: null, shared: false });
  }
  if (path === "/admin/home") return answer({ health: [], needs: [], projects: [], this_week: 0, running: 0 });
  if (path.startsWith("/admin/people")) {
    if (path.endsWith("/role")) server.settings = { ...server.settings, test: { ...server.settings.test!, is_admin: true } };
    return answer({ people: [], total: 0, typed_names: [], earlier: [], sign_in_on: server.company });
  }
  if (path.startsWith("/admin/company-sign-in")) return answer(server.settings);
  if (path === "/admin/project-access") {
    return answer({ on: false, sign_in_on: server.settings.mode === "on", projects: [], waiting: [], decided: [], without: 0 });
  }
  if (path.includes("/messages")) return answer({ id: 1 }, 201);
  return answer(path.includes("/search") ? { items: [], total: 0 } : []);
}

function open(path: string) {
  window.history.replaceState(null, "", path);
  return render(<App />);
}

beforeEach(() => {
  calls = [];
  Object.assign(server, { company: true, name: null, admin: false, roles: [], settings });
  localStorage.clear();
  sessionStorage.clear();
  setLogin(null);
  setCompany(undefined);
  vi.stubGlobal("fetch", serve);
  gone.mockReset();
  const real = window.location;
  vi.stubGlobal("location", new Proxy({}, { get: (_, k) => (k === "assign" ? gone : Reflect.get(real, k)) }));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setCompany(undefined);
});

describe("company sign-in off", () => {
  it("asks for a name, as always", async () => {
    server.company = false;
    open("/");
    expect(await screen.findByLabelText(/Your name/)).toBeTruthy();
    cleanup();
    setUserName("Ana M");
    open("/");
    expect((await screen.findAllByText("Ana M")).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "change" })).toBeTruthy();
    expect(gone).not.toHaveBeenCalled();
  });
});

describe("company sign-in on", () => {
  it("goes to the company's page, and back to the page that was opened", async () => {
    setUserName("Ana M"); // typed before: counts for nothing now
    open("/investigations/i1/report/2?x=1#ft-E3");
    await waitFor(() => expect(gone).toHaveBeenCalled());
    const to = encodeURIComponent("/investigations/i1/report/2?x=1#ft-E3");
    expect(gone.mock.calls[0][0]).toBe(`${ADDRESS}/api/v1/auth/sign-in?to=${to}`);

    // Back without a sign-in: it doesn't go there again by itself.
    cleanup();
    gone.mockReset();
    setCompany(undefined);
    open("/");
    expect(await screen.findByText(/LUMINA needs cookies/)).toBeTruthy();
    expect(gone).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Sign in with your company account" }));
    expect(gone).toHaveBeenCalledTimes(1);
  });

  it("shows the name of the company account, which can't be changed, and signs out", async () => {
    setUserName("Somebody Else");
    server.name = "Asha Rao";
    open("/");
    expect(await screen.findByText("Asha Rao")).toBeTruthy();
    expect(screen.queryByText("Somebody Else")).toBeNull();
    expect(screen.queryByRole("button", { name: "change" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "sign out" }));
    await waitFor(() => expect(gone).toHaveBeenCalledWith("/signed-out"));
    expect(calls.find((c) => c.path === "/auth/sign-out")?.headers["X-Lumina-Web"]).toBe("1");

    cleanup();
    server.name = null;
    setCompany(undefined);
    open("/signed-out");
    expect(await screen.findByText("You are signed out of LUMINA")).toBeTruthy();
    expect(screen.getByRole("link", { name: "sign out of it too" }).getAttribute("href")).toContain("/logout");
    expect(gone).toHaveBeenCalledTimes(1); // it stays signed out
  });

  it("says what went wrong", async () => {
    open("/signed-out?problem=refused&to=%2Factive");
    expect((await screen.findByRole("alert")).textContent).toMatch(/didn't let you in/);
    fireEvent.click(screen.getByRole("button", { name: "Sign in with your company account" }));
    expect(gone.mock.calls[0][0]).toContain("to=%2Factive");
  });

  it("keeps the page when the sign-in ends, and sends what was being sent", async () => {
    server.name = "Asha Rao";
    open("/");
    await screen.findByText("Asha Rao");
    server.name = null; // 12 hours are over
    const sent = vi.fn();
    act(() => void api.sendMessage("i1", "Is it the token?", null).then(sent));
    expect(await screen.findByRole("dialog", { name: "Please sign in again" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Dashboard", hidden: true })).toBeTruthy();

    // A page that asks every few seconds waits once.
    calls = [];
    const polls = [api.projects(), api.projects(), api.projects()];
    await act(() => new Promise((r) => setTimeout(r, 20)));
    expect(calls).toEqual([]);

    server.name = "Asha Rao"; // signed in again in the other tab
    act(() => void window.dispatchEvent(new Event("focus")));
    await waitFor(() => expect(sent).toHaveBeenCalled());
    await Promise.all(polls);
    expect(calls.filter((c) => c.path === "/projects")).toHaveLength(1);
    const messages = calls.filter((c) => c.path.includes("/messages"));
    expect(messages.map((m) => JSON.parse(m.body!).text)).toEqual(["Is it the token?"]);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(gone).not.toHaveBeenCalled();
  });

  it("keeps the page of someone who typed a name when it is switched on or off", async () => {
    server.company = false;
    setUserName("Ana M");
    open("/");
    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeTruthy();
    await act(() => askCompany());
    server.company = true;
    const list = api.projects();
    expect(await screen.findByRole("dialog", { name: "Please sign in again" })).toBeTruthy();
    expect(getUserName()).toBeNull();
    server.company = false; // the LUMINA Admin changed their mind
    act(() => void window.dispatchEvent(new Event("focus")));
    expect(await list).toEqual([]);
    expect(getUserName()).toBe("Ana M");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("opens LUMINA Admin with an ID and a password alone", async () => {
    open("/admin/sign-in");
    fireEvent.click(await screen.findByRole("link", { name: "Admin login" }));
    expect(await screen.findByText(/while the company sign-in doesn't answer/)).toBeTruthy();
    expect(screen.getByLabelText("Password")).toBeTruthy();
    expect(gone).not.toHaveBeenCalled();
    act(() => setLogin(aLogin({ token: "by-password" })));
    expect(await screen.findByRole("heading", { name: "Company sign-in" })).toBeTruthy();
    calls = [];
    await api.models(); // not an admin route, but pages of LUMINA Admin use it
    expect(calls[0].headers.Authorization).toBe("Bearer by-password");
  });
});

describe("someone who looks after projects, with company sign-in on", () => {
  const role = (key: string, name: string, what: Role["role"] = "project_admin"): Role => ({
    project_key: key, project_name: name, role: what, given_by: "Kim Tanaka", given_at: "2026-12-30T09:00:00Z",
  });

  it("finds the way to their project on every page, and hears once who gave the role", async () => {
    server.name = "Meera Iyer";
    server.roles = [role("SUZ", "Suzuka")];
    open("/");
    const news = await screen.findByText("Kim Tanaka made you Project Admin of Suzuka.");
    const [link] = screen.getAllByRole("link", { name: "Manage my project" });
    expect(link.getAttribute("href")).toBe("/manage/SUZ");
    const header = within(screen.getByRole("banner"));
    for (const name of ["LUMINA Admin", "Admin login"]) expect(header.queryByRole("link", { name })).toBeNull();
    fireEvent.click(within(news.closest("div")!).getByRole("button", { name: "Close" }));
    expect(screen.queryByText(/made you/)).toBeNull();

    // One more role, a day later.
    cleanup();
    server.roles = [role("SUZ", "Suzuka"), role("CLU", "Cluster", "graph_manager")];
    setCompany(undefined);
    open("/active");
    fireEvent.click(await screen.findByRole("button", { name: /^Manage my projects/ }));
    expect(screen.getByRole("link", { name: /^Suzuka/ }).getAttribute("href")).toBe("/manage/SUZ");
    expect(screen.getByRole("link", { name: /^Cluster/ }).getAttribute("href")).toBe("/graphs/CLU");
    cleanup();
    open("/");
    expect(await screen.findByText("Kim Tanaka made you Graph Manager of Cluster.")).toBeTruthy();
  });

  it("offers nothing to look after to everyone else", async () => {
    server.name = "Asha Rao";
    open("/");
    await screen.findByText("Asha Rao");
    const header = within(screen.getByRole("banner"));
    for (const name of [/^Manage/, "LUMINA Admin", "Admin login"]) expect(header.queryByRole("link", { name })).toBeNull();
    expect(screen.queryByText(/made you/)).toBeNull();
  });
});

describe("LUMINA Admin by name", () => {
  it("opens without an ID for who has the role, and has no sign-out of its own", async () => {
    server.name = "Meera Iyer";
    server.admin = true;
    open("/admin/people");
    expect(await screen.findByRole("heading", { name: "People" })).toBeTruthy();
    expect(screen.getByText("Meera Iyer", { selector: ".adm-me strong" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
    expect(calls.every((c) => !c.headers.Authorization)).toBe(true);

    server.admin = false; // another LUMINA Admin took the role away
    fireEvent.click(screen.getByRole("link", { name: "Audit log" }));
    expect(await screen.findByText("This page is for LUMINA Admins")).toBeTruthy();
  });

  it("offers the company sign-in first to someone who isn't signed in", async () => {
    open("/admin/people");
    fireEvent.click(await screen.findByRole("button", { name: "Sign in with your company account" }));
    expect(gone.mock.calls[0][0]).toContain("to=%2Fadmin%2Fpeople");
  });

  it("is given to whoever tried the sign-in, which On needs", async () => {
    server.name = "Asha Rao";
    const test = {
      at: "2026-12-24T10:00:00Z", by: "Ana M", current: true, email: "", ok: true, message: "", name: "Meera Iyer",
      name_from: "name", fields: ["sub"], person_id: "p1", is_admin: false,
    };
    server.settings = { ...settings, test };
    setLogin(aLogin());
    open("/admin/sign-in");
    fireEvent.click(await screen.findByRole("button", { name: "Make Meera Iyer a LUMINA Admin" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: /^Make/ })).toBeNull());
    expect(calls.find((c) => c.method === "PUT")).toMatchObject({
      path: "/admin/people/p1/role", body: '{"role":"lumina_admin"}',
    });
  });
});

describe("the page Company sign-in in LUMINA Admin", () => {
  async function page(over: Partial<SignInSettings> = {}) {
    server.name = "Asha Rao";
    server.settings = { ...settings, ...over };
    setLogin(aLogin());
    open("/admin/sign-in");
    await screen.findByRole("heading", { name: "Company sign-in" });
  }
  const radio = (name: RegExp) => screen.findByRole("radio", { name }) as Promise<HTMLInputElement>;

  it("lets nobody switch it on before a sign-in has worked", async () => {
    await page();
    expect((await radio(/^On/)).disabled).toBe(true);
    expect(screen.getByText("First: Try the sign-in.")).toBeTruthy();
    expect(screen.getByText(`${ADDRESS}/api/v1/auth/callback`)).toBeTruthy();
  });

  it("asks before it switches on, because everyone notices", async () => {
    await page({ missing: { off: [], test: [], on: [] } });
    fireEvent.click(await radio(/^On/));
    expect(screen.getByRole("dialog", { name: "Switch company sign-in on?" })).toBeTruthy();
    expect(calls.some((c) => c.path.endsWith("/mode"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Switch on" }));
    await waitFor(() => expect(calls.find((c) => c.path.endsWith("/mode"))?.body).toBe('{"mode":"on"}'));
  });

  it("shows what LUMINA was told, and why a try failed", async () => {
    const t = { at: "2026-12-24T10:00:00Z", by: "Ana M", current: true, email: "asha@example.com", person_id: null, is_admin: false };
    await page({
      test: { ...t, ok: true, message: "", name: "arao", name_from: "preferred_username", fields: ["name", "sub"] },
    });
    expect(await screen.findByText("(from preferred_username)")).toBeTruthy();
    cleanup();
    await page({ test: { ...t, ok: false, message: "invalid_client", name: "", name_from: "", fields: [] } });
    expect(await screen.findByText("invalid_client")).toBeTruthy();
  });

  it("warns on every page of LUMINA Admin before the secret expires, once it is on", async () => {
    await page({ mode: "on" });
    expect((await screen.findByRole("alert")).textContent).toMatch(/client secret .* expires in 17 days/);
    expect(((await screen.findByLabelText(/^Issuer/)) as HTMLInputElement).disabled).toBe(true);
    cleanup();
    await page({ mode: "off" });
    await screen.findAllByRole("radio");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("sends the secret only when one was typed", async () => {
    await page();
    fireEvent.click(await screen.findByRole("button", { name: "Save" }));
    await screen.findByText(/^Saved/);
    fireEvent.change(screen.getByLabelText(/^Client secret/), { target: { value: "new one" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "PUT")).toHaveLength(2));
    const [first, second] = calls.filter((c) => c.method === "PUT").map((c) => JSON.parse(c.body!));
    expect(first).not.toHaveProperty("credential");
    expect(second.credential).toBe("new one");
  });
});
