import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setupApi, type SetupPage } from "./api";
import { AgentSetup, nameFor } from "./components/AgentSetup";
import { getGraphToken, setGraphToken } from "./identity";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setGraphToken("SUZ", null);
});

const page = (over: Partial<SetupPage> = {}): SetupPage => ({
  scope: "project",
  project_key: "SUZ",
  project_name: "Suzuka",
  password_set: true,
  access: { role: "project_admin", actor: "Bench tester", project_key: "SUZ", expires_at: "", can_approve: false, by_password: true },
  live_number: 1,
  has_draft: true,
  draft_base: 1,
  draft_by: "Bench tester",
  draft_at: "2026-12-21T08:00:00Z",
  draft_changed: true,
  contents: {
    files: [
      { path: "AGENTS.md", bytes: 40, sha256: "a", change: "same", approval: null },
      { path: "scripts/count/count.py", bytes: 90, sha256: "b", change: "added", approval: "pending" },
      { path: "skills/uplink/SKILL.md", bytes: 70, sha256: "c", change: "changed", approval: null },
    ],
    problems: [{ path: "skills/uplink/SKILL.md", message: "The header needs a description.", level: "error" }],
    bytes: 200,
    agents_md: true,
    skills: [],
    subagents: [],
    scripts: [],
    docs: 0,
  },
  versions: [
    {
      number: 1,
      note: "First",
      created_by: "Bench tester",
      created_role: "project_admin",
      created_at: "2026-12-20T08:00:00Z",
      live: true,
      files: 1,
      bytes: 40,
      added: ["AGENTS.md"],
      removed: [],
      changed: [],
    },
  ],
  test_runs: [],
  tools: [],
  models: [],
  global_skills: [],
  sandbox_on: false,
  max_file_bytes: 1_000_000,
  max_bundle_bytes: 20_000_000,
  ...over,
});

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("agent setup editor", () => {
  it("turns a typed name into a file name the bundle accepts", () => {
    expect(nameFor("skill", "  Uplink Sessions! ")).toBe("uplink-sessions");
    expect(nameFor("script", "Decode DLT")).toBe("decode_dlt");
    expect(nameFor("doc", "uplink spec?.md")).toBe("uplink spec-.md");
  });

  it("shows the draft, what waits for approval and what to fix, and saves a file", async () => {
    const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
      const u = String(url);
      if (u.includes("/file?") && (!init || init.method === "GET"))
        return json({ path: "AGENTS.md", content: "# Rules\n", sha256: "a", approval: null });
      if (u.includes("/draft/file?") && init?.method === "PUT") return json(page());
      return json({}, 404);
    });
    const setPage = vi.fn();
    render(
      <MemoryRouter>
        <AgentSetup scope="SUZ" page={page()} setPage={setPage} reload={() => undefined} />
      </MemoryRouter>,
    );
    expect(screen.getByText("Draft")).toBeTruthy();
    expect(screen.getByText("1 to fix")).toBeTruthy();
    expect(screen.getByText("pending")).toBeTruthy();
    const box = (await screen.findByLabelText("Contents of AGENTS.md")) as HTMLTextAreaElement;
    await waitFor(() => expect(box.value).toBe("# Rules\n"));
    fireEvent.change(box, { target: { value: "# Rules\n- UTC\n" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(setPage).toHaveBeenCalled());
    const put = fetch.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(String(put?.[0])).toContain("/agent-setup/SUZ/draft/file?path=AGENTS.md");
    expect(JSON.parse(String(put?.[1]?.body))).toEqual({ content: "# Rules\n- UTC\n" });
  });

  it("keeps the Project Admin's sign-in for this project only", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      json(page({ access: { role: "project_admin", actor: "B", project_key: "SUZ", expires_at: "", can_approve: false, by_password: true, token: "pa-token" } })),
    );
    await setupApi.signIn("SUZ", "a long password");
    expect(getGraphToken("SUZ")).toBe("pa-token");
    expect(getGraphToken("CLU")).toBeNull();
  });
});
