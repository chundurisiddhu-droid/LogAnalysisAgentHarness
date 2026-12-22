import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Outlet, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, type AgentType, type Investigation, type Project } from "./api";
import type { ShellContext } from "./components/AppShell";
import { NewInvestigation } from "./pages/NewInvestigation";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

async function form(defaultAgent: AgentType = "rca") {
  const model = { id: "m1", name: "Demo" };
  vi.spyOn(api, "models").mockResolvedValue([model] as Awaited<ReturnType<typeof api.models>>);
  vi.spyOn(api, "limits").mockResolvedValue({
    max_file_bytes: 1000, max_investigation_bytes: 1000, max_upload_bytes: 1000,
    archive_max_depth: 5, upload_chunk_bytes: 100,
  });
  const project = {
    id: "p1", key: "BRK", name: "Brakes", tracker_type: "jira", status: "active",
    default_agent: defaultAgent, default_model: model, graph: null,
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
  await waitFor(() => expect(screen.getAllByText("project default")).toHaveLength(2)); // agent and model
  fireEvent.change(screen.getByLabelText(/Bug description/), { target: { value: "The pedal feels soft" } });
  return start;
}

const go = () => screen.getByRole("button", { name: "Start investigation" }) as HTMLButtonElement;
const agent = (name: string) => screen.getByText(name, { selector: ".agc b" }).closest("button")!;

describe("starting an investigation without logs", () => {
  it("needs logs for RCA and RCA + FTA", async () => {
    await form();
    expect(screen.getAllByRole("radio")).toHaveLength(3);
    expect(go().disabled).toBe(true);
    expect(screen.getByText(/Without logs, pick the FTA agent/)).toBeTruthy();
    fireEvent.click(agent("RCA + FTA"));
    expect(go().disabled).toBe(true);
  });

  it("starts an FTA from the description alone", async () => {
    const start = await form();
    fireEvent.click(agent("FTA"));
    expect(screen.getByText(/optional for FTA/)).toBeTruthy();
    expect(go().disabled).toBe(false);
    fireEvent.click(go());
    await waitFor(() => expect(screen.getByText("Started")).toBeTruthy());
    expect(start).toHaveBeenCalledWith(
      expect.objectContaining({ agent: "fta", files: [], description: "The pedal feels soft" }),
    );
    cleanup();
    await form("fta"); // the project's default agent
    expect(go().disabled).toBe(false);
  });
});
