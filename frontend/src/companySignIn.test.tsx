import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { api, type SignInSettings } from "./api";
import { askCompany } from "./companySignIn";
import { getUserName, setAdminToken, setCompany, setUserName } from "./identity";

const ADDRESS = "https://lumina.example.com";
const settings: SignInSettings = {
  mode: "test", address: ADDRESS, issuer: "https://sign-in.example.com", client_id: "lumina",
  credential_kind: "secret", credential_expires_on: "2027-01-10", name_field: "name", scopes: "openid profile email",
  hours: 12, ca_bundle: "", callback_path: "/api/v1/auth/callback", signed_out_path: "/signed-out",
  expires_in_days: 17, expires_soon: true, signed_in: 0, missing: { off: [], test: [], on: ["Try the sign-in."] },
  test: null,
};

/** A small LUMINA server: ``server.name`` is who the cookie belongs to. */
const server = { company: true, name: null as string | null, settings };
let calls: { method: string; path: string; headers: Record<string, string>; body?: string }[] = [];
const gone = vi.fn<(url: string) => void>();

const answer = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers });

async function serve(url: string, init: RequestInit = {}): Promise<Response> {
  const path = String(url).replace("/api/v1", "");
  const headers = (init.headers ?? {}) as Record<string, string>;
  calls.push({ method: init.method ?? "GET", path, headers, body: init.body as string | undefined });
  if (path === "/auth/session") {
    return answer(server.company ? { company: true, name: server.name, email: "", address: ADDRESS } : { company: false });
  }
  if (path === "/auth/sign-out") return answer({ company_url: "https://sign-in.example.com/logout" });
  if (path === "/admin/status") return answer({ password_set: true });
  if (path === "/health") return answer({ status: "ok", database: "ok", version: "1" });
  if (server.company && !server.name && headers.Authorization !== "Bearer by-password") {
    return answer({ detail: "Sign in with your company account first." }, 401, { "X-Lumina-Sign-In": "required" });
  }
  if (path === "/admin/session") return answer({ role: "lumina_admin", actor: "password only", expires_at: "" });
  if (path.startsWith("/admin/company-sign-in")) return answer(server.settings);
  if (path.includes("/messages")) return answer({ id: 1 }, 201);
  return answer(path.includes("/search") ? { items: [], total: 0 } : []);
}

function open(path: string) {
  window.history.replaceState(null, "", path);
  return render(<App />);
}

beforeEach(() => {
  calls = [];
  Object.assign(server, { company: true, name: null, settings });
  localStorage.clear();
  sessionStorage.clear();
  setAdminToken(null);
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

  it("opens LUMINA Admin with the password alone", async () => {
    open("/admin/sign-in");
    expect(await screen.findByLabelText("Password")).toBeTruthy();
    expect(gone).not.toHaveBeenCalled();
    act(() => setAdminToken("by-password"));
    expect(await screen.findByRole("heading", { name: "Company sign-in" })).toBeTruthy();
    calls = [];
    await api.models(); // not an admin route, but pages of LUMINA Admin use it
    expect(calls[0].headers.Authorization).toBe("Bearer by-password");
  });
});

describe("the page Company sign-in in LUMINA Admin", () => {
  async function page(over: Partial<SignInSettings> = {}) {
    server.name = "Asha Rao";
    server.settings = { ...settings, ...over };
    setAdminToken("t");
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
    const t = { at: "2026-12-24T10:00:00Z", by: "Ana M", current: true, email: "asha@example.com" };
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
