// LUMINA Admin as one place: its menu and search, what needs someone, a project's page, and the
// addresses from before (F-42).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { adminApi, type AdminHome, type AdminNeed, type AdminProjectUse } from "./api";
import { needText } from "./adminNeeds";
import { badge, find, MENU } from "./adminPages";
import { setCompany, setLogin, setUserName } from "./identity";
import { aLogin } from "./testing";

const need = (kind: string, over: Partial<AdminNeed> = {}): AdminNeed => ({
  kind, level: "info", project_key: "SUZ", project_name: "Suzuka", name: "", count: 0, message: "", by: "",
  at: "2026-12-24T09:00:00Z", ...over,
});
const use = (key: string, name: string, over: Partial<AdminProjectUse> = {}): AdminProjectUse => ({
  key, name, status: "active", investigations: 0, people: 0, skills: 0, waiting_by: "", waiting_at: null,
  graph_number: null, graph_code_date: null, graph_live_at: null, ...over,
});
const project = (id: string, key: string, name: string) => ({
  id, key, name, description: "", tracker_type: "rtc", tracker: { id: "t1", name: "Cluster RTC", mode: "live" }, ticket_prefixes: [],
  agent_choice: false, default_model: null, status: "active", locked_reason: "", graph: null,
});
const setup = (key: string | null) => ({
  scope: key ? "project" : "global", project_key: key, project_name: key && "Suzuka",
  access: { role: "lumina_admin", actor: "Bench tester", project_key: key, expires_at: "", can_approve: true, by_password: true },
  signed_in_as: null, shared_ids: [], live_number: 0, has_draft: false, draft_changed: false, draft_by: "", draft_at: null,
  contents: null, items: [], global_items: [], versions: [], test_runs: [], tools: [], models: [], global_skills: [], sandbox_on: false,
});

let home: AdminHome;
let server: Record<string, unknown>;
let calls: { what: string; body: unknown }[];

beforeEach(() => {
  home = {
    health: [
      {
        id: "tracker:t1", kind: "tracker", name: "Cluster RTC", state: "fail", since: "2026-12-24T09:00:00Z", used: true,
        facts: { projects: ["Cluster", "Suzuka"], message: "The server refused the login.", refused: true, demo: false, ms: null },
      },
      // Each project's own line says it already.
      { id: "graphs", kind: "graphs", name: "", state: "warn", since: "2026-12-24T09:00:00Z", used: true, facts: { look: ["Suzuka"], last: null } },
    ],
    needs: [
      need("scripts", { level: "warn", count: 3, by: "Asha Rao" }),
      need("no_graph"),
    ],
    projects: [use("CLU", "Cluster", { investigations: 4, graph_number: 2 }), use("SUZ", "Suzuka", { investigations: 40 })],
    this_week: 9,
    running: 1,
  };
  calls = [];
  server = {
    "GET /admin/session": { role: "lumina_admin", actor: "Bench tester", expires_at: "", by_password: true, login_id: "bench", shared: false },
    "GET /admin/company-sign-in": { mode: "off" },
    "GET /auth/session": { company: false },
    "GET /admin/projects": [project("x1", "SUZ", "Suzuka"), project("x2", "CLU", "Cluster")],
    "GET /admin/trackers": [],
    "GET /admin/people": { people: [], total: 0, typed_names: [], sign_in_on: false },
    "GET /admin/models": [],
    "GET /admin/llm-endpoints": [],
    "GET /admin/audit": { events: [{ id: "e1", at: "2026-12-24T09:00:00Z", actor: "Asha Rao", summary: "Added the skill gaps" }], total: 1 },
    "GET /agent-setup/global": setup(null),
    "GET /agent-setup/SUZ": setup("SUZ"),
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    const at = new URL(String(url), "http://lumina.test");
    const what = `${init?.method ?? "GET"} ${at.pathname.replace("/api/v1", "")}`;
    calls.push({ what: what + at.search, body: init?.body });
    const said = what === "GET /admin/home" ? home : server[what];
    return new Response(JSON.stringify(said ?? { detail: `Not in the test: ${what}` }), { status: said ? 200 : 404 });
  });
  setUserName("Ana M");
  setCompany(null);
  setLogin(aLogin());
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
  setLogin(null);
  setUserName(null);
  setCompany(undefined);
});

function open(path: string) {
  window.history.replaceState(null, "", path);
  return render(<App />);
}
const at = () => window.location.pathname + window.location.search;
const menu = async () => within(await screen.findByRole("navigation", { name: "Admin" }));

describe("the search box", () => {
  const names = (text: string) => find(text, home.projects).map((f) => f.name);

  it("finds a page by its name, by what it's for, and by the name it had before", () => {
    expect(names("sandbox")[0]).toBe("Python sandbox");
    expect(names("agent setup")).toContain("Skills");
    expect(names("limits")).toContain("Long investigations");
    expect(names("jira password")).toContain("Jira and RTC logins");
    expect(names("disk")).toEqual(["Storage"]);
    expect(names("post summary")).toContain("Post summaries to tickets");
    expect(names("   ")).toEqual([]);
  });

  it("finds the parts of a project, by its name or its key", () => {
    expect(names("suzuka")[0]).toBe("Suzuka");
    expect(find("clu skill", home.projects)[0].to).toBe("/admin/projects/CLU/skills");
    expect(names("suz").length).toBeLessThanOrEqual(8);
  });

  it("knows every page of the menu, and each of its pages has an address in Admin", () => {
    const pages = MENU.flatMap((g) => g.pages);
    const known = new Set(pages.flatMap((p) => find(p.name.split(" ")[0], [])).map((f) => f.to.split("?")[0]));
    for (const p of pages) expect(known, p.name).toContain(p.to);
  });

  it("goes there with Enter", async () => {
    open("/admin");
    fireEvent.change(await screen.findByLabelText("Find a page or a setting"), { target: { value: "suzuka people" } });
    expect(await screen.findByRole("link", { name: /^Suzuka: people/ })).toBeTruthy();
    fireEvent.submit(screen.getByLabelText("Find a page or a setting").closest("form")!);
    await waitFor(() => expect(at()).toBe("/admin/projects/SUZ/people"));
    expect(screen.getByLabelText("Find a page or a setting")).toHaveProperty("value", "");
  });
});

describe("what needs someone", () => {
  it("is counted in the menu: each script, but a project's own things only on Home", async () => {
    const page = (to: string) => MENU.flatMap((g) => g.pages).find((p) => p.to === to)!;
    expect(badge(page("/admin/scripts"), home)).toBe(3);
    expect(badge(page("/admin/health"), home)).toBe(2);
    expect(badge(page("/admin/projects"), home)).toBe(0);
    open("/admin");
    const scripts = await (await menu()).findByRole("link", { name: /^Python scripts/ });
    await waitFor(() => expect(scripts.textContent).toBe("Python scripts3")); // the number comes after the menu
  });

  it("is said in words, with a button that goes to the right place", async () => {
    open("/admin");
    expect(await screen.findByText("3 things need you.")).toBeTruthy();
    const broken = screen.getByRole("link", { name: "What to do: Cluster RTC doesn't let LUMINA in" });
    expect(broken.getAttribute("href")).toBe("/admin/health?part=tracker%3At1");
    expect(screen.getByText(/^Since .*\. 2 projects can't fetch tickets\.$/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Read: 3 Python scripts wait for your approval" })).toBeTruthy();
    expect(screen.getByRole("link", { name: /^Upload graph/ }).getAttribute("href")).toBe("/admin/projects/SUZ/graph?upload=1");
    // The projects by how much they are used, and what was changed last.
    const rows = within(screen.getByRole("region", { name: "Investigations in the last 30 days" })).getAllByRole("listitem");
    expect(rows.map((r) => r.textContent)).toEqual(["Suzuka40 investigations", "Cluster4 investigations"]);
    expect(await screen.findByText("Added the skill gaps")).toBeTruthy();
  });

  it("can be nothing at all", async () => {
    home.needs = [];
    home.health = [];
    open("/admin");
    expect(await screen.findByText("Nothing needs you right now.")).toBeTruthy();
  });

  it("has words for every kind, on Home and on the project's page", () => {
    const kinds = [
      "no_model", "no_endpoint", "no_endpoint_address", "no_endpoint_key", "scripts", "graph_waiting", "graph_stopped", "graph_problem",
      "graph_quiet", "graph_checked", "no_graph", "no_tracker", "not_live",
    ];
    for (const kind of kinds) {
      const n = need(kind, { count: 2, name: "Cluster RTC", message: "It said no.", by: "Asha Rao" });
      for (const t of [needText(n), needText(n, true)]) {
        expect(t.title, kind).not.toBe(kind);
        expect(t.title[0], kind).toBe(t.title[0].toUpperCase());
        expect(t.to, kind).toMatch(/^\/admin\//);
      }
    }
  });
});

describe("the usual jobs", () => {
  it("upload a skill for the project that is used most, or another one", async () => {
    open("/admin");
    await screen.findByText("3 things need you.");
    fireEvent.click(screen.getByRole("button", { name: /^Upload a skill/ }));
    server["POST /agent-setup/SUZ/recognize"] = {
      kind: "skill", sure: true, name: "gaps", description: "Gaps.", text: "Look.", files: { "SKILL.md": "x" }, args: [], note: "", items: [],
    };
    fireEvent.change(document.querySelector("input[type=file]")!, { target: { files: [new File(["x"], "SKILL.md")] } });
    expect(await screen.findByLabelText("Project")).toHaveProperty("value", "SUZ");
    fireEvent.click(screen.getByRole("radio", { name: "All projects" }));
    server["PUT /agent-setup/global/item"] = setup(null);
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText("gaps is live for all projects. New investigations use it.")).toBeTruthy();
    expect(at()).toBe("/admin/skills");
  });

  it("upload a code graph asks for the project first", async () => {
    open("/admin");
    await screen.findByText("3 things need you.");
    fireEvent.click(screen.getByRole("button", { name: /^Upload a code graph/ }));
    const links = within(screen.getByRole("dialog")).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual(["ClusterAgents use version 2", "SuzukaIt has none yet"]);
    expect(links[0].getAttribute("href")).toBe("/admin/projects/CLU/graph?upload=1");
  });
});

describe("a project's page", () => {
  it("says what the project has and what is open, and marks the tab", async () => {
    server["GET /admin/people"] = {
      people: [{ id: "p1", name: "Asha Rao", blocked_at: null, roles: [{ project_id: "x1", project_key: "SUZ", project_name: "Suzuka", role: "graph_manager" }] }],
      total: 1, typed_names: [], sign_in_on: false,
    };
    open("/admin/projects/SUZ");
    expect(await screen.findByText("No code graph yet")).toBeTruthy();
    expect(await screen.findByText("Asha Rao looks after it")).toBeTruthy();
    expect(screen.getByText("Tickets come from Cluster RTC")).toBeTruthy();
    expect(screen.getByText("2 things are open")).toBeTruthy(); // the graph, and scripts that wait
    const tabs = within(screen.getByRole("navigation", { name: "Parts of the project" }));
    expect(tabs.getByRole("link", { name: "Code graph, something is open here" })).toBeTruthy();
    expect(tabs.getByRole("link", { name: "People" })).toBeTruthy();
    // Another project, and the same tab stays open.
    fireEvent.click(tabs.getByRole("link", { name: /^People/ }));
    fireEvent.change(await screen.findByLabelText("Go to another project"), { target: { value: "CLU" } });
    await waitFor(() => expect(at()).toBe("/admin/projects/CLU/people"));
  });

  it("lets an admin bring the older agents back, to compare them", async () => {
    server["GET /admin/decision-model"] = { model_id: null, projects: [] };
    const saved = vi.spyOn(adminApi, "updateProject").mockResolvedValue({} as Awaited<ReturnType<typeof adminApi.updateProject>>);
    open("/admin/projects/SUZ/settings");
    const choice = (await screen.findByRole("checkbox", { name: /Let people pick an older agent/ })) as HTMLInputElement;
    expect(choice.checked).toBe(false);
    fireEvent.click(choice);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saved.mock.calls[0][1]).toMatchObject({ agent_choice: true }));
  });

  it("asks for the key before a project is deleted", async () => {
    server["GET /admin/decision-model"] = { model_id: null, projects: [] };
    open("/admin/projects/SUZ/settings");
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
    const dialog = within(screen.getByRole("dialog"));
    const go = dialog.getByRole("button", { name: "Delete project" });
    fireEvent.click(dialog.getByRole("radio", { name: /^Keep the reports/ }));
    expect(go).toHaveProperty("disabled", true);
    fireEvent.change(dialog.getByRole("textbox"), { target: { value: "SUZ" } });
    expect(go).toHaveProperty("disabled", false);
  });

  it("says when there is no such project", async () => {
    open("/admin/projects/NONE");
    expect((await screen.findByText(/There is no project NONE/)).textContent).toContain("All projects");
  });
});

describe("the addresses from before release 0.26", () => {
  it.each([
    ["/admin/agent-setup", "/admin/skills"],
    ["/admin/sandbox", "/admin/scripts/sandbox"],
    ["/admin/decision-model", "/admin/models/decision"],
    ["/admin/models/proxy", "/admin/models/endpoints"],
    ["/admin/projects/x1", "/admin/projects/SUZ"], // the project's ID
    ["/admin/projects/suz/skills?show=doc", "/admin/projects/SUZ/skills?show=doc"],
    ["/admin/projects/SUZ/nothing", "/admin/projects/SUZ"],
    ["/admin/nothing", "/admin"],
    ["/manage/SUZ", "/admin/projects/SUZ/skills"], // a LUMINA Admin has it on the project's page
  ])("lead from %s to %s", async (from, to) => {
    open(from);
    await waitFor(() => expect(at()).toBe(to));
  });
});

const model = (id: string, name: string, deployment: string, effort: string) => ({
  id, name, deployment, provider: "proxy", endpoint_id: "e1", context_window: 400_000, soft_limit_tokens: 250_000,
  hard_limit_tokens: 275_000, enabled: true, notes: "", effort, created_at: "", updated_at: "",
});
const endpoint = (id: string, name: string, more = {}) => ({
  id, name, api_style: "azure", base_url: `https://${id}.example`, api_version: "2024-10-21", has_key: true,
  cost_field: "cost", cost_header: "", verify_tls: true, ca_bundle: "", timeout_seconds: 300, extra_headers: {},
  updated_by: "", updated_at: "2026-12-24T09:00:00Z", models: [], state: null, ...more,
});
const sent = (what: string) => JSON.parse(String(calls.filter((c) => c.what === what).at(-1)!.body));

describe("LLM endpoints", () => {
  const works = { ok: true, at: "2026-12-24T09:00:00Z", since: "2026-12-24T09:00:00Z", message: "", model: "", problem: "" };
  const broken = { ...works, ok: false, model: "Sol", problem: "401" };
  const opus = { id: "m1", name: "Opus", enabled: true };
  const row = async (name: string) => within((await screen.findByRole("rowheader", { name })).closest("tr")!);
  const change = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

  it("says what each one is and if it works", async () => {
    server["GET /admin/llm-endpoints"] = [
      endpoint("e1", "Company LLM proxy", { state: broken, models: [{ ...opus, name: "Sol" }] }),
      endpoint("e2", "Claude gateway", { api_style: "anthropic", has_key: false }),
    ];
    open("/admin/models/endpoints");
    const first = await row("Company LLM proxy");
    expect(first.getByText("Azure OpenAI")).toBeTruthy();
    expect(first.getByText("Doesn't work")).toBeTruthy();
    expect(first.getByText(/Sol, the endpoint refused LUMINA's key \(401\)/)).toBeTruthy();
    expect(first.getByRole("button", { name: "Delete" })).toHaveProperty("disabled", true);
    const second = await row("Claude gateway");
    expect(second.getByText("No key stored")).toBeTruthy();
    expect(second.getByText("Not tested yet")).toBeTruthy();
    expect(second.getByText("None yet")).toBeTruthy();
    server["DELETE /admin/llm-endpoints/e2"] = {};
    fireEvent.click(second.getByRole("button", { name: "Delete" }));
    fireEvent.click(second.getByRole("button", { name: "Delete for good" }));
    expect(await screen.findByText("Claude gateway is deleted.")).toBeTruthy();
  });

  it("is added, after a try", async () => {
    open("/admin/models/endpoints");
    await screen.findByText(/No endpoints yet/);
    fireEvent.click(screen.getByRole("button", { name: "Add an endpoint" }));
    expect(screen.getByText(/Add only endpoints that your company allows/)).toBeTruthy();
    expect(screen.getByLabelText(/^API version/)).toBeTruthy();
    change(/^Name/, "Claude gateway");
    change(/^API style/, "anthropic");
    expect(screen.queryByLabelText(/^API version/)).toBeNull();
    expect(screen.getByText(/^What comes before \/v1\/messages\./)).toBeTruthy();
    change(/^Address/, "https://claude.example/anthropic ");
    change(/^Key/, "made-up");
    change("Try it with a deployment", "claude-opus-5-6");
    server["POST /admin/llm-endpoints/test"] = { ok: true, message: "claude-opus-5-6 answered: 'OK'." };
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect((await screen.findByRole("status")).textContent).toContain("answered");
    expect(sent("POST /admin/llm-endpoints/test")).toMatchObject({
      api_style: "anthropic", base_url: "https://claude.example/anthropic", key: "made-up", deployment: "claude-opus-5-6",
    });
    server["POST /admin/llm-endpoints"] = endpoint("e2", "Claude gateway");
    server["POST /admin/llm-endpoints/e2/test"] = { ok: true, message: "x" };
    fireEvent.click(screen.getByRole("button", { name: "Add endpoint" }));
    expect(await screen.findByText("Claude gateway is added. Now add its models on the tab Models.")).toBeTruthy();
    // What was tried counts as its first test.
    await waitFor(() => expect(sent("POST /admin/llm-endpoints/e2/test")).toEqual({ deployment: "claude-opus-5-6" }));
  });

  it("takes an address with the model's name in it", async () => {
    open("/admin/models/endpoints");
    await screen.findByText(/No endpoints yet/);
    fireEvent.click(screen.getByRole("button", { name: "Add an endpoint" }));
    expect(screen.queryByText(/LUMINA calls/)).toBeNull();
    change(/^Name/, "Google gateway");
    change(/^Address/, "https://llm.example/google/v1/endpoints/gemini-4-argon/openapi");
    fireEvent.click(screen.getByRole("button", { name: "Use OpenAI" }));
    expect(screen.getByLabelText(/^API style/)).toHaveProperty("value", "openai");
    expect(screen.queryByRole("button", { name: /^Use / })).toBeNull();
    const calls = () => screen.getByText(/^LUMINA calls/).textContent;
    expect(calls()).toBe("LUMINA calls https://llm.example/google/v1/endpoints/gemini-4-argon/openapi/chat/completions");
    change("Try it with a deployment", "gemini-4-argon");
    fireEvent.click(screen.getByRole("button", { name: "Use {deployment}" }));
    expect(screen.queryByRole("button", { name: "Use {deployment}" })).toBeNull();
    change("Try it with a deployment", "gemini-4-neon");
    expect(calls()).toBe("LUMINA calls https://llm.example/google/v1/endpoints/gemini-4-neon/openapi/chat/completions");
    server["POST /admin/llm-endpoints/test"] = { ok: true, message: "gemini-4-neon answered: 'OK'." };
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    await screen.findByRole("status");
    expect(sent("POST /admin/llm-endpoints/test")).toMatchObject({
      api_style: "openai", base_url: "https://llm.example/google/v1/endpoints/{deployment}/openapi",
    });
  });

  it("needs no API version", async () => {
    const e = endpoint("e1", "Gateway", { api_version: "" });
    server["GET /admin/llm-endpoints"] = [e];
    server["PATCH /admin/llm-endpoints/e1"] = e;
    open("/admin/models/endpoints");
    fireEvent.click((await row("Gateway")).getByRole("button", { name: "Edit" }));
    const version = screen.getByLabelText(/^API version/);
    expect(version).toHaveProperty("value", "");
    expect(version).toHaveProperty("required", false);
    expect(screen.getByText("https://e1.example/openai/deployments/{deployment}/chat/completions")).toBeTruthy();
    change(/^Address/, "https://other.example");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent("PATCH /admin/llm-endpoints/e1")).toMatchObject({ api_version: "" }));
  });

  it("asks its models again after a change", async () => {
    const e = endpoint("e1", "Gateway", { state: works, models: [opus] });
    server["GET /admin/llm-endpoints"] = [e];
    open("/admin/models/endpoints");
    fireEvent.click((await row("Gateway")).getByRole("button", { name: "Edit" }));
    expect(screen.getByText(/One model belongs to this endpoint/)).toBeTruthy();
    expect(screen.getByLabelText(/^Key/)).toHaveProperty("placeholder", "Stored. Type to replace it");
    change(/^Address/, "https://new.example");
    server["PATCH /admin/llm-endpoints/e1"] = { ...e, state: null };
    server["POST /admin/llm-endpoints/e1/test"] = { ok: false, message: "Opus didn't answer." };
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Gateway: Opus didn't answer.")).toBeTruthy();
    expect(sent("PATCH /admin/llm-endpoints/e1")).toMatchObject({ base_url: "https://new.example", key: null });
  });

  it("is chosen for each model", async () => {
    server["GET /admin/models"] = [model("m1", "Sol", "gpt-x", "none"), { ...model("m2", "Old", "gpt-y", ""), endpoint_id: null }];
    server["GET /admin/llm-endpoints"] = [endpoint("e1", "Proxy"), endpoint("e2", "Claude gateway", { api_style: "anthropic" })];
    server["PATCH /admin/models/m1"] = {};
    server["POST /admin/models"] = {};
    open("/admin/models");
    expect((await row("Sol")).getByText("Proxy")).toBeTruthy();
    expect((await row("Old")).getByText("None yet")).toBeTruthy();
    fireEvent.click((await row("Sol")).getByRole("button", { name: "Edit" }));
    expect(screen.getByLabelText("Endpoint")).toHaveProperty("value", "e1");
    expect(screen.getByLabelText("Effort level")).toHaveProperty("value", "none");
    expect(screen.getByText(/^https:\/\/e1\.example\/openai\/deployments\/gpt-x\//)).toBeTruthy();
    change("Endpoint", "e2"); // Claude has no level "none"
    expect(screen.getByText("https://e2.example/v1/messages")).toBeTruthy();
    expect(screen.getByLabelText("Effort level")).toHaveProperty("value", "");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.what === "PATCH /admin/models/m1")).toBe(true));
    expect(sent("PATCH /admin/models/m1")).toMatchObject({ endpoint_id: "e2", provider: "proxy", effort: "" });
    // With several, nobody is sent to one without having chosen it.
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "Add a model" }));
    expect(screen.getByLabelText("Endpoint")).toHaveProperty("value", "");
    change("Endpoint", "demo");
    expect(screen.queryByLabelText("Effort level")).toBeNull();
  });
});

describe("the effort level of a model", () => {
  beforeEach(() => {
    server["GET /admin/llm-endpoints"] = [endpoint("e1", "Proxy")];
    server["GET /admin/models"] = [model("m1", "Opus", "claude-x", "high"), model("m2", "Sol", "gpt-x", "")];
    server["PATCH /admin/models/m2"] = model("m2", "Sol", "gpt-x", "xhigh");
  });

  it("shows in the list, can be tried, and is saved", async () => {
    server["POST /admin/models/test"] = { ok: true, message: "gpt-x answered with xhigh effort: 'OK'." };
    open("/admin/models");
    const row = async (name: string) => (await screen.findByRole("rowheader", { name })).closest("tr")!;
    expect(within(await row("Opus")).getByText("high")).toBeTruthy();
    expect(within(await row("Sol")).getByText("Default")).toBeTruthy();

    fireEvent.click(within(await row("Sol")).getByRole("button", { name: "Edit" }));
    const level = await screen.findByLabelText("Effort level");
    expect(level).toHaveProperty("value", "");
    fireEvent.change(level, { target: { value: "xhigh" } });
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect((await screen.findByRole("status")).textContent).toContain("answered with xhigh effort");
    expect(sent("POST /admin/models/test")).toEqual({ deployment: "gpt-x", provider: "proxy", endpoint_id: "e1", effort: "xhigh" });

    // An answer is only about what was tried.
    fireEvent.change(level, { target: { value: "max" } });
    expect(screen.queryByRole("status")).toBeNull();

    fireEvent.change(level, { target: { value: "xhigh" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.what === "PATCH /admin/models/m2")).toBe(true));
    const saved = calls.find((c) => c.what === "PATCH /admin/models/m2")!;
    expect(JSON.parse(String(saved.body)).effort).toBe("xhigh");
  });

  it("is not offered for the demo model", async () => {
    server["GET /admin/models"] = [{ ...model("m3", "Demo", "demo", ""), provider: "demo" }];
    open("/admin/models");
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    await screen.findByRole("button", { name: "Save" });
    expect(screen.queryByLabelText("Effort level")).toBeNull();
  });
});
