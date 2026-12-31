import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  accessApi, adminApi, graphApi, peopleApi, setupApi,
  type AdminProject, type GraphPage as GraphPageData, type People, type Person, type SetupPage,
} from "./api";
import { setCompany } from "./identity";
import { GraphPage } from "./pages/GraphPage";
import { ManagePage } from "./pages/ManagePage";
import { AdminPeople } from "./pages/admin/AdminPeople";
import { People as ProjectPeople } from "./pages/admin/project/People";

const person = (id: string, name: string, over: Partial<Person> = {}): Person => ({
  id, name, email: `${id}@example.com`, created_at: "2026-12-24T09:00:00Z", last_sign_in_at: "2026-12-24T09:00:00Z",
  signed_in: false, blocked_at: null, blocked_by: "", company: true, login: null, admin: false, roles: [], typed_names: [], mcp_keys: 0, ...over,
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
    typed_names: [{ name: "ravi", investigations: 4, mcp_keys: 1, last_at: null }],
    earlier: [],
    sign_in_on: true,
    access_on: false,
  };
  vi.spyOn(peopleApi, "list").mockImplementation(() => Promise.resolve(people));
  vi.spyOn(adminApi, "projects").mockResolvedValue([suz, clu]);
  vi.spyOn(accessApi, "people").mockResolvedValue({
    on: false, project_key: "SUZ", project_name: "Suzuka", waiting: [], members: [],
    access: { role: "lumina_admin", actor: "Meera Iyer", by_password: false },
  });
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
        <Route path="/admin/projects/SUZ/people" element={<ProjectPeople project={suz} />} />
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
    expect(dialog.getByRole("button", { name: "Give" })).toHaveProperty("disabled", true); // no role chosen
    fireEvent.change(dialog.getByLabelText("Role"), { target: { value: "graph_manager" } });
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
    expect(screen.getByText(/Everyone who is signed in with a shared ID has to sign in again/)).toBeTruthy();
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

  it("says that company accounts open nothing yet while company sign-in is off", async () => {
    people = { ...people, sign_in_on: false };
    show("/admin/people");
    expect(await screen.findByText(/is not on\. Until it is, the roles of company/)).toBeTruthy();
  });
});

describe("roles from before company sign-in", () => {
  const roles = [{ ...role, role: "project_admin" as const }];
  const account = (id: string, name: string) => ({ id, name, email: `${id}@example.com` });

  beforeEach(() => {
    people.earlier = [
      { id: "e1", name: "Asha Rao", login_id: "asha", admin: false, roles, accounts: [account("p1", "Asha Rao")] },
      { id: "e2", name: "Noah Berg", login_id: "noah", admin: false, roles, accounts: [account("p3", "Berg, Noah"), account("p4", "Berg, Noah (X)")] },
      { id: "e3", name: "Lena Vogt", login_id: "lena", admin: false, roles, accounts: [] },
    ];
  });

  it("gives them to the company account with one click, and takes them back with Undo", async () => {
    const give = vi.spyOn(peopleApi, "giveEarlier").mockResolvedValue([{ project_id: "x1", role: "project_admin" }]);
    const setRole = vi.spyOn(peopleApi, "setRole").mockResolvedValue(person("p1", "Asha Rao"));
    show("/admin/people");
    fireEvent.click(await screen.findByRole("button", { name: "Give the role to Asha Rao" }));
    expect(await screen.findByText("Asha Rao is now Project Admin of Suzuka.")).toBeTruthy();
    expect(give).toHaveBeenCalledWith("p1", "e1");
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(setRole).toHaveBeenCalledWith("p1", "x1", null));
  });

  it("asks which account it is when several fit, and waits for who hasn't signed in", async () => {
    const give = vi.spyOn(peopleApi, "giveEarlier").mockResolvedValue([]);
    show("/admin/people");
    const button = await screen.findByRole("button", { name: "Give the role to Noah Berg" });
    expect(button).toHaveProperty("disabled", true);
    fireEvent.change(screen.getByLabelText("Company account of Noah Berg"), { target: { value: "p4" } });
    fireEvent.click(button);
    await waitFor(() => expect(give).toHaveBeenCalledWith("p4", "e2"));
    expect(screen.getByText("Waits for the first sign-in")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Give the role to Lena Vogt" })).toBeNull();
  });

  it("removes an ID that nobody needs any more, after asking", async () => {
    const remove = vi.spyOn(peopleApi, "removeLogin").mockResolvedValue();
    show("/admin/people");
    fireEvent.click(await screen.findByRole("button", { name: "Remove the ID of Lena Vogt" }));
    expect(remove).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Remove lena" }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("e3"));
  });

  it("makes new IDs only for LUMINA Admins", async () => {
    const add = vi.spyOn(peopleApi, "add").mockResolvedValue(
      person("p9", "Kim Tanaka", { admin: true, company: false, login: { login_id: "kim", shared: false, must_change: true, created_by: "", created_at: "" } }),
    );
    show("/admin/people");
    fireEvent.click(await screen.findByRole("button", { name: "Add an ID for a LUMINA Admin" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.queryByLabelText("Project")).toBeNull();
    fireEvent.change(dialog.getByLabelText("Name"), { target: { value: "Kim" } });
    fireEvent.click(dialog.getByRole("button", { name: "Add and get the link" }));
    expect((await screen.findByText(/you are LUMINA Admin in LUMINA/)).textContent).toContain("/login when the company sign-in doesn't answer");
    expect(add).toHaveBeenCalledWith(expect.objectContaining({ login_id: "kim", admin: true, roles: [] }));
  });
});

describe("a project with company sign-in on", () => {
  it("offers people with a company account", async () => {
    setCompany({ name: "Meera Iyer", email: "", admin: true, limited: false, roles: [], address: "", ended: false });
    const setRole = vi.spyOn(peopleApi, "setRole").mockResolvedValue(person("p0", "Meera Iyer"));
    show("/admin/projects/SUZ/people");
    expect(await screen.findByRole("button", { name: "Take the role of Asha Rao away" })).toBeTruthy();
    expect(screen.queryByLabelText(/password/i)).toBeNull();
    const pick = screen.getByLabelText("Person");
    expect(within(pick).queryByRole("option", { name: /Asha Rao/ })).toBeNull();
    fireEvent.change(pick, { target: { value: "p0" } });
    const give = screen.getByRole("button", { name: "Give the role" });
    expect(give).toHaveProperty("disabled", true); // no role chosen
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "graph_manager" } });
    fireEvent.click(give);
    await waitFor(() => expect(setRole).toHaveBeenCalledWith("p0", "x1", "graph_manager"));
  });

  it("tells someone without a role who gives it, and asks for no password", async () => {
    setCompany({ name: "Asha Rao", email: "", admin: false, limited: false, roles: [], address: "", ended: false });
    vi.spyOn(graphApi, "page").mockResolvedValue({
      project_key: "SUZ", project_name: "Suzuka", access: null, signed_in_as: null, versions: [], updates: null,
    } as GraphPageData);
    vi.spyOn(setupApi, "page").mockResolvedValue({
      project_key: "SUZ", project_name: "Suzuka", access: null, signed_in_as: null,
    } as unknown as SetupPage);
    for (const path of ["/graphs/SUZ", "/manage/SUZ"]) {
      show(path);
      expect(await screen.findByText(/Ask a LUMINA Admin, who gives you the role/), path).toBeTruthy();
      expect(screen.getByRole("heading", { name: "You don't look after Suzuka" })).toBeTruthy();
      expect(screen.queryByRole("button", { name: /another ID/ })).toBeNull();
      expect(screen.getByText("Asha Rao")).toBeTruthy();
      expect(screen.queryByLabelText(/password/i)).toBeNull();
      cleanup();
    }
  });
});
