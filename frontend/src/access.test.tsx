import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { badge, find, MENU } from "./adminPages";
import { needText } from "./adminNeeds";
import { mailTo, whoDecides } from "./access";
import type { AccessAdminPage, AccessProject, AccessRequest, AccessState, ProjectPeople } from "./api";
import { firstName } from "./pages/AskForAccess";
import { setCompany, setLogin } from "./identity";

const omar = { name: "Omar Haddad", email: "omar@example.com" };
const project = (key: string, name: string, over: Partial<AccessProject> = {}): AccessProject => ({
  key, name, open: false, admins: [omar], request: null, ...over,
});
const waits = { id: "r1", status: "waiting", asked_at: "2026-12-30T09:00:00Z", decided_at: null, decided_by: "", reason: "" } as const;
const asked = (over: Partial<AccessRequest> = {}): AccessRequest => ({
  id: "r1", person: { id: "p1", name: "Dana Weiss", email: "dana@example.com" }, project_key: "INF", project_name: "Infotainment",
  text: "I test Bluetooth", asked_at: "2026-12-30T09:00:00Z", status: "waiting", decided_at: null, decided_by: "", reason: "",
  has: [], admins: ["Omar Haddad"], late: false, ...over,
});

/** A small LUMINA server with company sign-in on. */
const server = {
  name: "Dana Weiss",
  limited: true,
  admin: false,
  state: {} as AccessState,
  people: {} as ProjectPeople,
  page: {} as AccessAdminPage,
};
let calls: { method: string; path: string; body?: unknown }[] = [];
const sent = (path: string) => calls.filter((c) => c.path === path);
const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

async function serve(url: string, init: RequestInit = {}): Promise<Response> {
  const path = String(url).replace("/api/v1", "");
  const method = init.method ?? "GET";
  const body = init.body ? (JSON.parse(init.body as string) as Record<string, unknown>) : undefined;
  calls.push({ method, path, body });
  if (path === "/auth/session")
    return answer({ company: true, name: server.name, email: "dana@example.com", admin: server.admin, limited: server.limited, address: "https://lumina.example.com" });
  if (path === "/health") return answer({ status: "ok", database: "ok", version: "1" });
  if (path === "/access") return answer(server.state);
  if (path === "/mcp-keys") return answer({ can_make: true, keys: [] });
  if (path === "/access/requests") {
    const keys = body!.projects as string[];
    server.state = {
      ...server.state,
      projects: server.state.projects.map((p) => (keys.includes(p.key) ? { ...p, request: { ...waits, id: `r-${p.key}` } } : p)),
    };
    return answer(server.state);
  }
  if (path.endsWith("/seen")) {
    server.state = { ...server.state, news: [], projects: server.state.projects.map((p) => ({ ...p, request: null })) };
    return answer(server.state);
  }
  if (path === "/projects") {
    return answer(server.state.projects.filter((p) => p.open).map((p) => ({ ...p, id: p.key, status: "active", tracker_type: "jira", graph: null, default_model: null, description: "" })));
  }
  if (path.startsWith("/projects/INF/people")) {
    if (path.endsWith("/others?q=")) return answer([{ id: "p3", name: "Mei Tan", email: "mei@example.com" }]);
    if (path.endsWith("/give")) server.people = { ...server.people, waiting: [] };
    if (path.endsWith("/undo")) server.people = { ...server.people, waiting: [asked()] };
    return answer(server.people);
  }
  if (path === "/admin/session") return answer({ role: "lumina_admin", actor: server.name, expires_at: "", by_password: false, login_id: null, shared: false });
  if (path === "/admin/status") return answer({ has_login: true });
  if (path === "/admin/home") return answer({ health: [], needs: [], asking: 2, projects: [], this_week: 0, running: 0 });
  if (path === "/admin/project-access") {
    if (method === "PUT") server.page = { ...server.page, on: body!.on as boolean };
    return answer(server.page);
  }
  if (path.startsWith("/admin/people")) return answer({ people: [], total: 0, typed_names: [], earlier: [], sign_in_on: true, access_on: server.page.on });
  if (path === "/admin/company-sign-in")
    return answer({ mode: server.page.sign_in_on ? "on" : "off", missing: { off: [], test: [], on: [] }, credential_kind: "", hours: 12, signed_in: 3, test: null });
  if (path.startsWith("/investigations/i1")) {
    return server.state.projects.some((p) => p.key === "INF" && p.open)
      ? answer({ detail: "The report is there, and too long for this test." }, 500)
      : answer({ detail: "You don't have access to Infotainment yet.", no_access: { key: "INF", name: "Infotainment" } }, 403);
  }
  return answer(path.includes("/search") ? { items: [], total: 0 } : []);
}

function open(path: string) {
  window.history.replaceState(null, "", path);
  return render(<App />);
}

beforeEach(() => {
  calls = [];
  Object.assign(server, {
    name: "Dana Weiss",
    limited: true,
    admin: false,
    state: {
      on: true, everything: false, lumina_admins: [], news: [], decides: [],
      projects: [project("INF", "Infotainment"), project("TEL", "Telematics unit"), project("GTW", "Gateway", { admins: [] })],
    },
    people: {
      on: true, project_key: "INF", project_name: "Infotainment", waiting: [asked()],
      access: { role: "project_admin", actor: "Omar Haddad", by_password: false },
      members: [
        { person: { id: "p2", ...omar }, role: "project_admin", given_by: "Ravi K", given_at: "2026-12-01T09:00:00Z", last_sign_in_at: null },
        { person: { id: "p4", name: "Sam Okoye", email: "sam@example.com" }, role: "user", given_by: "Omar Haddad", given_at: "2026-12-02T09:00:00Z", last_sign_in_at: null },
      ],
    },
    page: {
      on: true, sign_in_on: true, without: 4, decided: [],
      projects: [{ key: "INF", name: "Infotainment", admins: ["Omar Haddad"] }, { key: "GTW", name: "Gateway", admins: [] }],
      waiting: [asked(), asked({ id: "r2", project_key: "GTW", project_name: "Gateway", text: "", admins: [] })],
    },
  });
  localStorage.clear();
  sessionStorage.clear();
  setLogin(null);
  setCompany(undefined);
  vi.stubGlobal("fetch", serve);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  setCompany(undefined);
});

describe("someone who has no project yet", () => {
  it("sees only the page that asks, on every address of the workbench", async () => {
    for (const path of ["/", "/new", "/investigations", "/projects/INF"]) {
      open(path);
      expect(await screen.findByRole("heading", { name: "Hello Dana. One more step." }), path).toBeTruthy();
      expect(screen.queryByText("Dashboard"), path).toBeNull();
      cleanup();
    }
  });

  it("connects their assistant already now, and asks for a project from there", async () => {
    open("/guide/mcp");
    expect(await screen.findByRole("button", { name: "Make my key" })).toBeTruthy();
    expect(screen.getByText(/the same projects as you, and you have none yet/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Ask for one" }));
    expect(within(await screen.findByRole("dialog")).getByRole("checkbox", { name: /Infotainment/ })).toBeTruthy();
  });

  it("asks for two projects at once, and sees what became of it", async () => {
    open("/");
    const ask = await screen.findByRole("button", { name: "Ask for access" });
    expect(ask).toHaveProperty("disabled", true);
    expect(screen.getByText("No Project Admin yet, a LUMINA Admin decides")).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: /Infotainment/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Telematics/ }));
    fireEvent.change(screen.getByLabelText(/What do you need it for/), { target: { value: "I test Bluetooth" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask for 2 projects" }));
    expect(await screen.findByRole("heading", { name: "Your request is sent" })).toBeTruthy();
    expect(sent("/access/requests")[0].body).toEqual({ projects: ["INF", "TEL"], text: "I test Bluetooth" });
    expect(screen.getAllByText(/Omar Haddad decides\./)).toHaveLength(2);
    const mail = screen.getAllByRole("link", { name: "Write them an e-mail" })[0].getAttribute("href")!;
    expect(mail).toContain("mailto:omar@example.com?subject=Access%20to%20Infotainment%20in%20LUMINA");
    expect(decodeURIComponent(mail)).toContain("https://lumina.example.com/people/INF");

    // One more: those that were asked for can't be ticked again.
    fireEvent.click(screen.getByRole("button", { name: "Ask for another project" }));
    expect(screen.getByRole("checkbox", { name: /Infotainment/ })).toHaveProperty("disabled", true);
    expect(screen.getByRole("checkbox", { name: /Gateway/ })).toHaveProperty("disabled", false);
  });

  it("opens by itself after the yes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    server.state.projects[0].request = waits;
    open("/");
    await screen.findByRole("heading", { name: "Your request is sent" });
    server.state = {
      ...server.state,
      projects: [project("INF", "Infotainment", { open: true }), project("TEL", "Telematics unit")],
      news: [{ id: "r1", project_key: "INF", project_name: "Infotainment", by: "Omar Haddad" }],
    };
    await vi.advanceTimersByTimeAsync(15_100);
    expect(await screen.findByText("Omar Haddad gave you access to Infotainment.")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Your projects" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByText("Omar Haddad gave you access to Infotainment.")).toBeNull());
    expect(sent("/access/requests/r1/seen")).toHaveLength(1);
  });
});

describe("a link to a report in a project of others", () => {
  it("asks for that project, and opens the report after the yes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    open("/investigations/i1/report");
    expect(await screen.findByRole("heading", { name: "This report belongs to Infotainment" })).toBeTruthy();
    expect(await screen.findByText(/You don't have access to this project yet\. Omar Haddad decides\./)).toBeTruthy();
    const text = screen.getByLabelText(/What do you need it for/);
    expect(text.getAttribute("placeholder")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Ask for access" }));
    expect(await screen.findByText("Your request is sent.")).toBeTruthy();
    expect(sent("/access/requests")[0].body).toEqual({ projects: ["INF"], text: "" });

    server.state.projects[0] = project("INF", "Infotainment", { open: true });
    await vi.advanceTimersByTimeAsync(15_100);
    expect(await screen.findByText("The report is there, and too long for this test.")).toBeTruthy();
  });

  it("closes when somebody takes the project away while it is open", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    server.state.projects[0] = project("INF", "Infotainment", { open: true });
    open("/investigations/i1/report");
    await screen.findByText("The report is there, and too long for this test.");
    server.state = { ...server.state, projects: [project("INF", "Infotainment"), project("TEL", "Telematics unit", { open: true })] };
    await vi.advanceTimersByTimeAsync(15_100);
    expect(await screen.findByRole("heading", { name: "This report belongs to Infotainment" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open LUMINA" })).toBeTruthy();
  });

  it("isn't tried again and again while nothing has changed", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    open("/investigations/i1");
    await screen.findByRole("heading", { name: "This investigation belongs to Infotainment" });
    const before = sent("/investigations/i1").length;
    await vi.advanceTimersByTimeAsync(61_000);
    expect(sent("/investigations/i1")).toHaveLength(before);
  });
});

describe("someone with a project", () => {
  beforeEach(() => {
    server.state.projects[0] = project("INF", "Infotainment", { open: true });
    server.state.projects[1] = project("TEL", "Telematics unit", {
      request: { ...waits, id: "r5", status: "declined", decided_at: "2026-12-30T10:00:00Z", decided_by: "Ana Lopes", reason: "Only the test team" },
    });
  });

  it("asks for another one on the dashboard, and hides a no", async () => {
    open("/");
    expect(await screen.findByText(/“Only the test team”/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Hide" }));
    await waitFor(() => expect(screen.queryByText(/“Only the test team”/)).toBeNull());
    fireEvent.click(screen.getAllByRole("button", { name: "Ask for another project" })[0]);
    const dialog = within(screen.getByRole("dialog", { name: "Ask for another project" }));
    expect(dialog.queryByRole("checkbox", { name: /Infotainment/ })).toBeNull(); // it is open
    fireEvent.click(dialog.getByRole("checkbox", { name: /Gateway/ }));
    fireEvent.click(dialog.getByRole("button", { name: "Ask for access" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await screen.findByText(/It has no Project Admin yet, so a LUMINA Admin decides\./)).toBeTruthy();
  });

  it("can ask on the page of a project that isn't theirs", async () => {
    open("/projects/GTW");
    expect(await screen.findByRole("heading", { name: "Gateway" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Ask for access" }));
    expect(await screen.findByText("Your request is sent.")).toBeTruthy();
  });
});

describe("while project access is off", () => {
  it("asks for nothing and shows nothing of it", async () => {
    server.limited = false;
    server.state = { ...server.state, on: false, everything: true, projects: [] };
    open("/");
    expect(await screen.findByRole("heading", { name: "Projects" })).toBeTruthy();
    expect(sent("/access")).toHaveLength(0);
    expect(screen.queryByText("Ask for another project")).toBeNull();
    expect(screen.queryByText("Access requests")).toBeNull();
  });

  it("shows the projects as buttons with only their names", async () => {
    server.limited = false;
    server.state = { ...server.state, on: false, everything: true, projects: [project("INF", "Infotainment", { open: true })] };
    open("/");
    const section = (await screen.findByRole("heading", { name: "Projects" })).parentElement!;
    const button = await within(section).findByRole("link", { name: "Infotainment" });
    expect(button.getAttribute("href")).toBe("/projects/INF");
    expect(section.textContent).toBe("ProjectsInfotainment");
    expect(screen.getByRole("heading", { name: "Dashboard" }).parentElement!.textContent).toBe("Dashboard+ New investigation");
    expect(sent("/stats")).toHaveLength(0);
  });

  it.each([["/", false], ["/investigations", false], ["/active", false], ["/projects/INF", true]])("has the filters of its list on %s", async (path, all) => {
    server.limited = false;
    server.state = { ...server.state, on: false, everything: true, projects: [project("INF", "Infotainment", { open: true })] };
    open(path);
    const names = within(await screen.findByRole("search")).getAllByRole("combobox").map((s) => s.getAttribute("aria-label"));
    expect(names).toEqual(all ? ["Agent", "Status", "Root cause", "Started"] : ["Project", "Status", "Started"]);
  });

  it("notices when a LUMINA Admin switches it on", async () => {
    server.limited = false;
    open("/");
    await screen.findByRole("heading", { name: "Projects" });
    server.limited = true;
    fireEvent(window, new Event("focus"));
    expect(await screen.findByRole("heading", { name: "Hello Dana. One more step." })).toBeTruthy();
  });
});

describe("a Project Admin", () => {
  beforeEach(() => {
    server.name = "Omar Haddad";
    server.state.projects[0] = project("INF", "Infotainment", { open: true });
    server.state.decides = [{ key: "INF", name: "Infotainment", waiting: 1 }];
  });

  it("finds the requests in the menu, says yes, and takes it back", async () => {
    open("/");
    const link = await screen.findByRole("link", { name: /Access requests/ });
    expect(within(link).getByText("1")).toBeTruthy();
    fireEvent.click(link);
    expect(await screen.findByText("I test Bluetooth")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Give access to Dana Weiss" }));
    expect(await screen.findByText("Dana Weiss can open Infotainment now.")).toBeTruthy();
    expect(screen.getByText("Nobody is waiting.")).toBeTruthy();
    expect(sent("/projects/INF/people/requests/give")[0].body).toEqual({ requests: ["r1"] });
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(await screen.findByText("I test Bluetooth")).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Undo" })).toBeNull());
  });

  it("says no with a reason, lets someone in, and removes only Users", async () => {
    open("/people/INF");
    fireEvent.click(await screen.findByRole("button", { name: "Decline the request of Dana Weiss" }));
    let dialog = within(screen.getByRole("dialog"));
    fireEvent.change(dialog.getByLabelText(/Reason/), { target: { value: "Only the test team" } });
    fireEvent.click(dialog.getByRole("button", { name: "Decline" }));
    expect(await screen.findByText("You declined the request of Dana Weiss.")).toBeTruthy();
    expect(sent("/projects/INF/people/requests/r1/decline")[0].body).toEqual({ reason: "Only the test team" });

    fireEvent.click(screen.getByRole("button", { name: "Give access to someone" }));
    dialog = within(screen.getByRole("dialog"));
    fireEvent.click(await dialog.findByRole("radio", { name: /Mei Tan/ }));
    fireEvent.click(dialog.getByRole("button", { name: "Give access" }));
    expect(await screen.findByText("Mei Tan can open Infotainment now.")).toBeTruthy();
    expect(sent("/projects/INF/people/p3")[0].method).toBe("PUT");

    expect(screen.queryByRole("button", { name: "Remove Omar Haddad" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Remove Sam Okoye" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Remove" }));
    expect(await screen.findByText("Sam Okoye can't open Infotainment any more.")).toBeTruthy();
    expect(sent("/projects/INF/people/p4")[0].method).toBe("DELETE");
  });
});

describe("LUMINA Admin", () => {
  beforeEach(() => {
    Object.assign(server, { name: "Ravi K", admin: true, limited: false });
  });

  it("answers for every project", async () => {
    open("/admin/people");
    const tab = await screen.findByRole("link", { name: /Access requests/ });
    expect(within(tab).getByText("2")).toBeTruthy();
    fireEvent.click(tab);
    expect(await screen.findByText("Only you")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Give Dana Weiss access to Gateway" }));
    await waitFor(() => expect(sent("/projects/GTW/people/requests/give")[0].body).toEqual({ requests: ["r2"] }));
    expect(await screen.findByText("Dana Weiss can open Gateway now.")).toBeTruthy();
  });

  it("switches it on apart from company sign-in, after saying what happens", async () => {
    server.page.on = false;
    open("/admin/sign-in");
    const group = within(await screen.findByRole("radiogroup", { name: "Project access" }));
    expect(screen.getByText("Only LUMINA Admins")).toBeTruthy();
    fireEvent.click(group.getByRole("radio", { name: /^On/ }));
    const dialog = within(screen.getByRole("dialog", { name: "Switch project access on?" }));
    expect(dialog.getByText(/4 people who signed in have no project yet/)).toBeTruthy();
    expect(dialog.getByText(/Gateway has no Project Admin/)).toBeTruthy();
    expect(sent("/admin/project-access").filter((c) => c.method === "PUT")).toHaveLength(0);
    fireEvent.click(dialog.getByRole("button", { name: "Switch on" }));
    await waitFor(() => expect(group.getByRole("radio", { name: /^On/ })).toHaveProperty("checked", true));
  });

  it("can't switch it on before company sign-in", async () => {
    Object.assign(server.page, { on: false, sign_in_on: false });
    open("/admin/sign-in");
    const group = within(await screen.findByRole("radiogroup", { name: "Project access" }));
    expect(group.getByRole("radio", { name: /^On/ })).toHaveProperty("disabled", true);
    expect(group.getByText("First: switch company sign-in on.")).toBeTruthy();
  });

  it("has the requests in the menu, in the search and on Home", () => {
    const people = MENU.flatMap((g) => g.pages).find((p) => p.to === "/admin/people")!;
    expect(badge(people, { health: [], needs: [], asking: 3 })).toBe(3);
    expect(find("grant access", []).map((f) => f.name)).toContain("Access requests");
    const need = { level: "warn", project_key: "GTW", project_name: "Gateway", name: "", by: "Dana Weiss", at: "2026-12-26T09:00:00Z" } as const;
    expect(needText({ ...need, kind: "access_alone", count: 1, message: "" }).title).toBe("Dana Weiss asks for access to Gateway");
    expect(needText({ ...need, kind: "access_late", count: 2, message: "Omar Haddad" }).title).toBe(
      "Gateway: 2 requests for access have no answer for days",
    );
  });
});

describe("the words", () => {
  it("names who decides", () => {
    const names = (n: number) => ["Ana", "Ben", "Cem", "Dia", "Eli"].slice(0, n).map((name) => ({ name, email: "" }));
    expect(whoDecides(names(1))).toBe("Ana decides.");
    expect(whoDecides(names(3))).toBe("Ana, Ben or Cem decides.");
    expect(whoDecides(names(5))).toBe("Ana, Ben or one of 3 others decides.");
    expect(whoDecides([])).toBe("It has no Project Admin yet, so a LUMINA Admin decides.");
  });

  it("greets someone however their company writes the name", () => {
    expect(["Dana Weiss", "Weiss, Dana (Berlin)", "Dr. Dana Weiss", "Dana"].map(firstName)).toEqual(["Dana", "Dana", "Dr. Dana Weiss", "Dana"]);
  });

  it("writes to the LUMINA Admins when a project has nobody", () => {
    const state = { ...server.state, lumina_admins: [{ name: "Ravi K", email: "ravi@example.com" }] };
    expect(mailTo(project("GTW", "Gateway", { admins: [] }), state, "Dana")).toContain("mailto:ravi@example.com?");
    expect(mailTo(project("GTW", "Gateway", { admins: [] }), server.state, "Dana")).toBeNull();
  });
});
