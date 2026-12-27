import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setLogin, setUserName } from "./identity";
import { GraphPage } from "./pages/GraphPage";
import { ManagePage } from "./pages/ManagePage";
import { AdminLayout } from "./pages/admin/AdminLayout";
import { aLogin } from "./testing";

type Role = "lumina_admin" | "project_admin";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setLogin(null);
  setUserName(null);
});

/** Answers every request of the three pages, signed in with this role (or not at all). */
function server(role: Role | null) {
  const access = role && { role, actor: "Bench tester", project_key: "SUZ", expires_at: "", can_approve: false };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
    const u = String(url);
    let body: unknown = {};
    if (u.endsWith("/admin/session")) body = { actor: "Bench tester" };
    else if (u.endsWith("/admin/status")) body = { has_login: true, shared_ids: [] };
    else if (u.endsWith("/admin/home")) body = { health: [], needs: [], projects: [], this_week: 0, running: 0 };
    else if (u.endsWith("/agent-setup/SUZ") || u.endsWith("/projects/SUZ/graphs"))
      body = {
        scope: "project",
        project_key: "SUZ",
        project_name: "Suzuka",
        access,
        signed_in_as: null,
        shared_ids: [],
        versions: [],
        test_runs: [],
        tools: [],
        models: [],
        items: [],
        global_items: [],
        global_skills: [],
        contents: { files: [], problems: [], skills: [], subagents: [], scripts: [], docs: 0, bytes: 0 },
      };
    return new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
  });
}

function open(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="admin" element={<AdminLayout />}>
          <Route path="models" element={<p>All models</p>} />
          <Route path="projects/:key/graph" element={<p>The graph, in Admin</p>} />
          <Route path="projects/:key/skills" element={<p>The skills, in Admin</p>} />
        </Route>
        <Route path="graphs/:key" element={<GraphPage />} />
        <Route path="manage/:key" element={<ManagePage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const logoLink = () => document.querySelector("a.adm-brand")?.getAttribute("href");

describe("the logo in LUMINA Admin", () => {
  it("stays in Admin on the sign-in page", async () => {
    server(null);
    open("/admin/models");
    expect(await screen.findByLabelText("Password")).toBeTruthy();
    expect(logoLink()).toBe("/admin");
  });

  it("stays in Admin once signed in", async () => {
    setLogin(aLogin());
    server("lumina_admin");
    open("/admin/models");
    expect(await screen.findByText("All models")).toBeTruthy();
    expect(logoLink()).toBe("/admin");
  });

  it.each([
    ["/graphs/SUZ", "The graph, in Admin"],
    ["/manage/SUZ", "The skills, in Admin"],
  ])("stays in Admin for a LUMINA Admin who opens %s", async (path, there) => {
    setLogin(aLogin());
    server("lumina_admin");
    open(path);
    expect(await screen.findByText(there)).toBeTruthy();
    expect(logoLink()).toBe("/admin");
  });

  it.each(["/graphs/SUZ", "/manage/SUZ"])("leads a Project Admin from %s to the project", async (path) => {
    server("project_admin");
    open(path);
    expect(await screen.findByText("Project Admin")).toBeTruthy();
    expect(logoLink()).toBe("/projects/SUZ");
  });
});
