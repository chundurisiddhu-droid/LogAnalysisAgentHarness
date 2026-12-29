import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, type Investigation, type Project } from "./api";
import type { ShellContext } from "./components/AppShell";
import { NewInvestigation } from "./pages/NewInvestigation";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

async function form(agentChoice = false) {
  const model = { id: "m1", name: "Demo" };
  vi.spyOn(api, "models").mockResolvedValue([model] as Awaited<ReturnType<typeof api.models>>);
  vi.spyOn(api, "limits").mockResolvedValue({
    max_file_bytes: 1000, max_investigation_bytes: 1000, max_upload_bytes: 1000,
    archive_max_depth: 5, upload_chunk_bytes: 100,
  });
  const project = {
    id: "p1", key: "BRK", name: "Brakes", tracker_type: "jira", status: "active",
    agent_choice: agentChoice, default_model: model, graph: null,
  } as unknown as Project;
  const shell = {
    projects: { data: [project], error: null, loading: false, reload: () => {} },
    investigations: { data: [], error: null, loading: false, reload: () => {} },
    reloadInvestigations: () => {},
  } as unknown as ShellContext;
  const start = vi.spyOn(api, "startInvestigation").mockResolvedValue({ id: "i1" } as Investigation);
  render(
    <MemoryRouter initialEntries={["/new"]}>
      <Routes>
        <Route element={<Outlet context={shell} />}>
          <Route path="/new" element={<NewInvestigation />} />
          <Route path="/investigations/:id" element={<p>Started</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  await screen.findByText("project default");
  fireEvent.change(screen.getByLabelText(/Bug description/), { target: { value: "The pedal feels soft" } });
  return start;
}

const go = () => screen.getByRole("button", { name: "Start investigation" }) as HTMLButtonElement;
describe("starting an investigation", () => {
  it("asks for no method, and starts from the description alone", async () => {
    const start = await form();
    expect(screen.queryByLabelText("Agent")).toBeNull();
    expect(screen.queryByText("What LUMINA does")).toBeNull();
    fireEvent.click(go());
    await screen.findByText("Started");
    const sent = start.mock.calls[0][0];
    expect(sent).toMatchObject({ files: [], description: "The pedal feels soft" });
    expect(sent).not.toHaveProperty("agent");
  });

  it("offers the older agents where the admin allows it, to compare", async () => {
    const start = await form(true);
    const agent = screen.getByLabelText("Agent") as HTMLSelectElement;
    expect(agent.value).toBe("flow");
    fireEvent.change(agent, { target: { value: "rca_fta" } });
    expect(go().disabled).toBe(true); // needs logs
    expect(screen.getByText(/builds a fault tree of every possible one/)).toBeTruthy();
    fireEvent.change(agent, { target: { value: "fta" } });
    fireEvent.click(go());
    await waitFor(() => expect(start).toHaveBeenCalledWith(expect.objectContaining({ agent: "fta", files: [] })));
  });
});
