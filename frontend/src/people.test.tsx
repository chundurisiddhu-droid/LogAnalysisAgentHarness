import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  adminApi, graphApi, peopleApi, setupApi, trackersApi,
  type AdminProject, type GraphPage as GraphPageData, type People, type Person, type SetupPage,
} from "./api";
import { setCompany } from "./identity";
import { GraphPage } from "./pages/GraphPage";
import { ManagePage } from "./pages/ManagePage";
import { AdminPeople } from "./pages/admin/AdminPeople";
import { AdminProjectSetup } from "./pages/admin/AdminProjectSetup";

const person = (id: string, name: string, over: Partial<Person> = {}): Person => ({
  id, name, email: `${id}@example.com`, created_at: "2026-12-24T09:00:00Z", last_sign_in_at: "2026-12-24T09:00:00Z",
  signed_in: false, blocked_at: null, blocked_by: "", admin: false, roles: [], typed_names: [], mcp_keys: 0, ...over,
});
const suz = { id: "x1", key: "SUZ", name: "Suzuka", graph: null, tracker_type: "jira", tracker: null, ticket_prefixes: [] } as unknown as AdminProject;
const clu = { id: "x2", key: "CLU", name: "Cluster", graph: null } as AdminProject;
const role = { project_id: "x1", project_key: "SUZ", project_name: "Suzuka", role: "graph_manager", given_by: "Ana", given_at: "" } as const;

let people: People;

beforeEach(() => {
  people = {
    people: [
      person("p0", "Meera Iyer", { admin: true }),
      person("p1", "Asha Rao", { roles: [role], typed_names: ["Asha R"], mcp_keys: 2 }),
      person("p2", "Ravi K", { blocked_at: "2026-12-24T10:00:00Z", blocked_by: "Meera Iyer" }),
    ],
    total: 3,
    typed_names: [{ name: "ravi", investigations: 4, questions: 2, mcp_keys: 1, last_at: null }],
    sign_in_on: true,
  };
  vi.spyOn(peopleApi, "list").mockImplementation(() => Promise.resolve(people));
  vi.spyOn(adminApi, "projects").mockResolvedValue([suz, clu]);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setCompany(undefined);
});

const show = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/admin/people" element={<AdminPeople />} />
        <Route path="/admin/projects/:id" element={<AdminProjectSetup />} />
        <Route path="/graphs/:key" element={<GraphPage />} />
        <Route path="/manage/:key" element={<ManagePage />} />
      </Routes>
    </MemoryRouter>,
  );

describe("the page People", () => {
  it("shows roles, and gives and takes them away", async () => {
    const setRole = vi.spyOn(peopleApi, "setRole").mockResolvedValue(person("p1", "Asha Rao"));
    const setAdmin = vi.spyOn(peopleApi, "setAdmin").mockRejectedValue(new Error("Meera Iyer is the only LUMINA Admin."));
    show("/admin/people");
    expect(await screen.findByText("Graph Manager of SUZ")).toBeTruthy();
    expect(screen.getByText(/earlier: Asha R/)).toBeTruthy();
    expect(screen.queryByText(/is not on/)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Change Asha Rao" }));
    const dialog = within(screen.getByRole("dialog", { name: "Asha Rao" }));
    fireEvent.change(dialog.getByLabelText("Role in Suzuka"), { target: { value: "project_admin" } });
    await waitFor(() => expect(setRole).toHaveBeenLastCalledWith("p1", "x1", "project_admin"));
    await waitFor(() => expect(dialog.getByRole("button", { name: /^Take the role/ })).toHaveProperty("disabled", false));
    fireEvent.click(dialog.getByRole("button", { name: /^Take the role/ }));
    await waitFor(() => expect(setRole).toHaveBeenLastCalledWith("p1", "x1", null));
    expect(dialog.queryByRole("option", { name: "Suzuka (SUZ)" })).toBeNull(); // she has one there
    fireEvent.change(dialog.getByLabelText("Project"), { target: { value: "x2" } });
    await waitFor(() => expect(dialog.getByRole("button", { name: "Give" })).toHaveProperty("disabled", false));
    fireEvent.click(dialog.getByRole("button", { name: "Give" }));
    await waitFor(() => expect(setRole).toHaveBeenLastCalledWith("p1", "x2", "graph_manager"));
    fireEvent.click(dialog.getByRole("button", { name: "Done" }));

    fireEvent.click(screen.getByRole("button", { name: "Change Meera Iyer" }));
    fireEvent.click(await screen.findByRole("checkbox", { name: /LUMINA Admin/ }));
    expect(await screen.findByText("Meera Iyer is the only LUMINA Admin.")).toBeTruthy();
    expect(setAdmin).toHaveBeenCalledWith("p0", false);
  });

  it("blocks someone after saying what that means, and lets them in again", async () => {
    const block = vi.spyOn(peopleApi, "block").mockResolvedValue(person("p1", "Asha Rao"));
    const unblock = vi.spyOn(peopleApi, "unblock").mockResolvedValue(person("p2", "Ravi K"));
    show("/admin/people");
    fireEvent.click(await screen.findByRole("button", { name: "Change Asha Rao" }));
    fireEvent.click(screen.getByRole("button", { name: "Block…" }));
    expect(block).not.toHaveBeenCalled();
    expect(screen.getByText(/If they know the password of LUMINA Admin/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Block Asha Rao" }));
    await waitFor(() => expect(block).toHaveBeenCalledWith("p1"));
    fireEvent.click(await screen.findByRole("button", { name: "Done" }));
    fireEvent.click(screen.getByRole("button", { name: "Change Ravi K" }));
    fireEvent.click(screen.getByRole("button", { name: "Let them in again" }));
    await waitFor(() => expect(unblock).toHaveBeenCalledWith("p2"));
  });

  it("gives an old typed name to a person, who isn't guessed", async () => {
    const link = vi.spyOn(peopleApi, "linkName").mockResolvedValue(person("p1", "Asha Rao"));
    show("/admin/people");
    const save = await screen.findByRole("button", { name: "Save who ravi is" });
    expect(save).toHaveProperty("disabled", true);
    const pick = screen.getByLabelText("Who is ravi?");
    await within(pick).findByRole("option", { name: /Asha Rao/ });
    expect(within(pick).queryByRole("option", { name: /Ravi K/ })).toBeNull(); // blocked
    fireEvent.change(pick, { target: { value: "p1" } });
    fireEvent.click(save);
    await waitFor(() => expect(link).toHaveBeenCalledWith("p1", "ravi"));
  });

  it("says that roles don't count yet while company sign-in is off", async () => {
    people = { people: [], total: 0, typed_names: [], sign_in_on: false };
    show("/admin/people");
    expect(await screen.findByText(/is not on\. Roles given here count from the day it/)).toBeTruthy();
    expect(screen.getByText(/^Nobody yet/)).toBeTruthy();
  });
});

describe("a project with company sign-in on", () => {
  beforeEach(() => {
    vi.spyOn(adminApi, "project").mockResolvedValue(suz);
    vi.spyOn(trackersApi, "list").mockReturnValue(new Promise(() => {}));
    vi.spyOn(adminApi, "fileRules").mockReturnValue(new Promise(() => {}));
  });

  it("has people with roles in the place of its passwords", async () => {
    setCompany({ name: "Meera Iyer", email: "", admin: true, address: "", ended: false });
    const setRole = vi.spyOn(peopleApi, "setRole").mockResolvedValue(person("p0", "Meera Iyer"));
    show("/admin/projects/x1");
    expect(await screen.findByRole("button", { name: "Take the role of Asha Rao away" })).toBeTruthy();
    expect(screen.queryByLabelText(/password/i)).toBeNull();
    const pick = screen.getByLabelText("Person");
    expect(within(pick).queryByRole("option", { name: /Asha Rao/ })).toBeNull();
    fireEvent.change(pick, { target: { value: "p0" } });
    fireEvent.click(screen.getByRole("button", { name: "Give the role" }));
    await waitFor(() => expect(setRole).toHaveBeenCalledWith("p0", "x1", "graph_manager"));
  });

  it("keeps the passwords while people type a name", async () => {
    setCompany(null);
    show("/admin/projects/x1");
    expect(await screen.findByLabelText("Graph Manager password")).toBeTruthy();
    expect(screen.getByLabelText("Project Admin password")).toBeTruthy();
    expect(screen.queryByText("Who looks after it")).toBeNull();
  });

  it("tells someone without a role who gives it, and asks for no password", async () => {
    setCompany({ name: "Asha Rao", email: "", admin: false, address: "", ended: false });
    vi.spyOn(graphApi, "page").mockResolvedValue({
      project_key: "SUZ", project_name: "Suzuka", password_set: true, access: null, versions: [], updates: null,
    } as GraphPageData);
    vi.spyOn(setupApi, "page").mockResolvedValue({
      project_key: "SUZ", project_name: "Suzuka", password_set: true, access: null,
    } as SetupPage);
    for (const path of ["/graphs/SUZ", "/manage/SUZ"]) {
      show(path);
      expect(await screen.findByText(/A LUMINA Admin gives you the role/), path).toBeTruthy();
      expect(screen.getByText("Asha Rao")).toBeTruthy();
      expect(screen.queryByLabelText(/password/i)).toBeNull();
      cleanup();
    }
  });
});
