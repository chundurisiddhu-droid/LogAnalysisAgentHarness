import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setAdminToken, setUserName } from "./identity";
import { GraphPage } from "./pages/GraphPage";
import { ManagePage } from "./pages/ManagePage";
import { AdminLayout } from "./pages/admin/AdminLayout";

type Role = "lumina_admin" | "project_admin";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setAdminToken(null);
  setUserName(null);
});

/** Answers every request of the three pages, signed in with this role (or not at all). */
function server(role: Role | null) {
  const access = role && { role, actor: "Bench tester", project_key: "SUZ", expires_at: "", can_approve: false };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
    const u = String(url);
    let body: unknown = {};
    if (u.endsWith("/admin/session")) body = { actor: "Bench tester" };
    else if (u.endsWith("/admin/status")) body = { password_set: true };
    else if (u.endsWith("/agent-setup/SUZ") || u.endsWith("/projects/SUZ/graphs"))
      body = {
        scope: "project",
        project_key: "SUZ",
        project_name: "Suzuka",
        password_set: true,
        access,
        versions: [],
        test_runs: [],
        tools: [],
        models: [],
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
          <Route path="models" element={<p>Models</p>} />
        </Route>
        <Route path="graphs/:key" element={<GraphPage />} />
        <Route path="manage/:key" element={<ManagePage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const logoLink = () => document.querySelector("a.adm-brand")?.getAttribute("href");

describe("the logo in LUMINA Admin", () => {
  it("stays in Admin on the password page", async () => {
    server(null);
    open("/admin/models");
    expect(await screen.findByLabelText("Password")).toBeTruthy();
    expect(logoLink()).toBe("/admin");
  });

  it("stays in Admin once signed in", async () => {
    setAdminToken("t");
    server("lumina_admin");
    open("/admin/models");
    expect(await screen.findByText("Models")).toBeTruthy();
    expect(logoLink()).toBe("/admin");
  });

  it.each(["/graphs/SUZ", "/manage/SUZ"])("leads the LUMINA Admin from %s back to Admin", async (path) => {
    setAdminToken("t");
    server("lumina_admin");
    open(path);
    expect(await screen.findByText("Bench tester", { exact: false })).toBeTruthy();
    expect(logoLink()).toBe("/admin");
  });

  it.each(["/graphs/SUZ", "/manage/SUZ"])("leads a Project Admin from %s to the project", async (path) => {
    server("project_admin");
    open(path);
    expect(await screen.findByText("Project Admin")).toBeTruthy();
    expect(logoLink()).toBe("/projects/SUZ");
  });
});
