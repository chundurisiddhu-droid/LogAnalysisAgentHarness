import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { api, mcpKeysApi, ownMcpKeysApi, peopleApi, type McpKey, type OwnMcpKey, type Person } from "./api";
import { Snippet } from "./components/Snippet";
import { setCompany, setUserName } from "./identity";
import { AdminMcpKeys } from "./pages/admin/AdminMcpKeys";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  setUserName(null);
  setCompany(undefined);
  window.history.replaceState(null, "", "/");
});

const key = (over: Partial<McpKey> = {}): McpKey => ({
  id: "k1",
  user_name: "Asha Rao",
  note: "laptop",
  prefix: "lmn_AbCdEfGh",
  created_by: "Admin",
  created_at: "2026-12-21T10:00:00Z",
  last_used_at: null,
  revoked_at: null,
  revoked_by: "",
  person_id: null,
  state: "active",
  works_until: null,
  by_themselves: false,
  opens_nothing: false,
  ...over,
});

const meera = { name: "Meera Iyer", email: "", admin: true, limited: false, roles: [], address: "", ended: false };

describe("MCP keys (LUMINA Admin)", () => {
  it("makes a key, shows it once with the client setup, and revokes after a second click", async () => {
    const list = vi.spyOn(mcpKeysApi, "list").mockResolvedValue([key()]);
    const create = vi
      .spyOn(mcpKeysApi, "create")
      .mockResolvedValue({ ...key({ id: "k2", user_name: "Ravi K", note: "" }), key: "lmn_SECRET123" });
    const revoke = vi.spyOn(mcpKeysApi, "revoke").mockResolvedValue(key({ revoked_at: "2026-12-21T11:00:00Z" }));
    render(
      <MemoryRouter>
        <AdminMcpKeys />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Asha Rao")).toBeTruthy();
    expect(screen.getByText("lmn_AbCdEfGh…")).toBeTruthy();
    expect(screen.getByText("Never")).toBeTruthy();

    fireEvent.change(screen.getByPlaceholderText(/Their name/), { target: { value: "Ravi K" } });
    fireEvent.click(screen.getByRole("button", { name: "Make a key" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith({ user_name: "Ravi K" }, ""));
    expect(await screen.findByText("lmn_SECRET123")).toBeTruthy();
    expect(screen.getByText(/claude mcp add --transport http lumina .*\/mcp --scope user .*lmn_SECRET123/)).toBeTruthy();
    expect(screen.getByText(/\/guide\/mcp$/)).toBeTruthy();
    expect(screen.getByText(/only this once/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByText("lmn_SECRET123")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
    expect(revoke).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Revoke for good" }));
    await waitFor(() => expect(revoke).toHaveBeenCalledWith("k1"));
    await waitFor(() => expect(list).toHaveBeenCalledTimes(3));
  });
});

describe("MCP keys with company sign-in on", () => {
  it("makes a key for a person who signed in, and says which keys don't work", async () => {
    setCompany(meera);
    vi.spyOn(mcpKeysApi, "makers").mockResolvedValue({ makers: "admins" });
    const person = (id: string, name: string, over: Partial<Person> = {}): Person => ({
      id, name, email: `${id}@example.com`, created_at: "", last_sign_in_at: null, signed_in: false,
      blocked_at: null, blocked_by: "", company: true, login: null, admin: false, roles: [], typed_names: [], mcp_keys: 0, ...over,
    });
    vi.spyOn(peopleApi, "list").mockResolvedValue({
      people: [person("p1", "Asha Rao"), person("p2", "Ravi K", { blocked_at: "2026-12-24T10:00:00Z" })],
      total: 2,
      typed_names: [],
      earlier: [],
      sign_in_on: true, access_on: false,
    });
    vi.spyOn(mcpKeysApi, "list").mockResolvedValue([
      key({ id: "k1", person_id: "p1", works_until: new Date(Date.now() + 80 * 864e5).toISOString() }),
      key({ id: "k2", person_id: "p3", state: "asleep", works_until: "2026-12-01T10:00:00Z" }),
      key({ id: "k3", person_id: "p2", state: "blocked" }),
      key({ id: "k4", works_until: "2027-03-24T10:00:00Z" }),
    ]);
    const create = vi.spyOn(mcpKeysApi, "create").mockResolvedValue({ ...key(), key: "lmn_SECRET123" });
    render(
      <MemoryRouter>
        <AdminMcpKeys />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Works again once they sign in to LUMINA")).toBeTruthy();
    expect(screen.getByText("Person blocked")).toBeTruthy();
    expect(screen.getByText("Belongs to nobody, stops 24 Mar 2027")).toBeTruthy();
    expect(screen.queryByText(/^Falls asleep/)).toBeNull(); // still far away
    expect(screen.getByText(/2 active/)).toBeTruthy();

    await screen.findByRole("option", { name: "Asha Rao (p1@example.com)" });
    expect(screen.queryByRole("option", { name: /Ravi K/ })).toBeNull();
    fireEvent.change(screen.getByLabelText(/^Person/), { target: { value: "p1" } });
    fireEvent.click(screen.getByRole("button", { name: "Make a key" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith({ person_id: "p1" }, ""));
  });

  it("leaves the making to the people, until a LUMINA Admin decides otherwise", async () => {
    setCompany(meera);
    let makers: "everyone" | "admins" = "everyone";
    vi.spyOn(mcpKeysApi, "makers").mockImplementation(async () => ({ makers }));
    const set = vi.spyOn(mcpKeysApi, "setMakers").mockImplementation(async (who) => ({ makers: (makers = who) }));
    vi.spyOn(mcpKeysApi, "list").mockResolvedValue([]);
    vi.spyOn(peopleApi, "list").mockResolvedValue({ people: [], total: 0, typed_names: [], earlier: [], sign_in_on: true, access_on: false });
    render(
      <MemoryRouter>
        <AdminMcpKeys />
      </MemoryRouter>,
    );
    expect(await screen.findByRole("radio", { name: /Everyone, for themselves/, checked: true })).toBeTruthy();
    expect(await screen.findByText(/People make them on the page MCP guide/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Make a key" })).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: /Only LUMINA Admins/ }));
    expect(await screen.findByRole("button", { name: "Make a key" })).toBeTruthy();
    expect(set).toHaveBeenCalledWith("admins");
  });

  it("finds a key among many", async () => {
    setCompany(meera);
    vi.spyOn(mcpKeysApi, "makers").mockResolvedValue({ makers: "everyone" });
    vi.spyOn(mcpKeysApi, "list").mockResolvedValue([
      key({ id: "k1", person_id: "p1", by_themselves: true, last_used_at: "2026-12-30T10:00:00Z" }),
      key({ id: "k2", person_id: "p2", user_name: "Ravi K", note: "", state: "asleep" }),
      key({ id: "k3", user_name: "Old name", note: "", opens_nothing: true }),
      key({ id: "k4", user_name: "Gone", note: "", state: "revoked", revoked_at: "2026-12-30T10:00:00Z", revoked_by: "Admin" }),
    ]);
    render(
      <MemoryRouter>
        <AdminMcpKeys />
      </MemoryRouter>,
    );
    const names = () => [...document.querySelectorAll("tbody th")].map((th) => th.textContent);
    await screen.findByText("Old name");
    expect(names()).toEqual(["Asha Raolaptop", "Ravi K", "Old name"]);
    expect(screen.getByText(/by themselves/)).toBeTruthy();
    expect(screen.getByText("Belongs to nobody, so it opens no project")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Never used 2" }));
    expect(names()).toEqual(["Ravi K", "Old name"]);
    fireEvent.click(screen.getByRole("button", { name: "Belongs to nobody 1" }));
    expect(names()).toEqual(["Old name"]);
    fireEvent.click(screen.getByRole("button", { name: "Revoked 1" }));
    expect(names()).toEqual(["Gone"]);
    fireEvent.click(screen.getByRole("button", { name: "All 3" }));
    fireEvent.change(screen.getByRole("searchbox", { name: "Find a person" }), { target: { value: "ravi" } });
    expect(names()).toEqual(["Ravi K"]);
  });
});

function open() {
  vi.spyOn(api, "projects").mockResolvedValue([]);
  vi.spyOn(api, "investigations").mockResolvedValue([]);
  vi.spyOn(api, "health").mockResolvedValue({ status: "ok", database: "ok", version: "9.8.7" });
  setUserName("Asha Rao");
  window.history.replaceState(null, "", "/guide/mcp");
  render(<App />);
}

describe("the person's own keys, with company sign-in on", () => {
  const own = (over: Partial<OwnMcpKey> = {}): OwnMcpKey => ({
    id: "o1", note: "my laptop", prefix: "lmn_AbCdEfGh", created_at: "2026-12-30T10:00:00Z", last_used_at: null, ...over,
  });
  /** A server that keeps the keys. */
  function serve(can_make: boolean, keys: OwnMcpKey[] = []) {
    const state = { keys };
    vi.stubGlobal("fetch", async (url: string) =>
      new Response(
        JSON.stringify(
          url.endsWith("/auth/session") ? { company: true, ...meera } : url.includes("/search") ? { items: [], total: 0 } : [],
        ),
      ));
    vi.spyOn(ownMcpKeysApi, "list").mockImplementation(async () => ({ can_make, keys: state.keys }));
    const make = vi.spyOn(ownMcpKeysApi, "make").mockImplementation(async (note) => {
      const row = own({ id: `o${state.keys.length + 1}`, note });
      state.keys = [...state.keys, row];
      return { ...row, key: "lmn_SECRET123" };
    });
    const remove = vi.spyOn(ownMcpKeysApi, "remove").mockImplementation(async (id) => {
      state.keys = state.keys.filter((k) => k.id !== id);
    });
    setCompany(meera);
    return { state, make, remove };
  }
  const connect = () => document.querySelector("#connect")?.textContent ?? "";

  it("makes a key, puts it into the command, and says when it works", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const { state, make } = serve(true);
      open();
      expect(await screen.findByRole("heading", { name: /Your key$/ })).toBeTruthy();
      expect(screen.queryByText(/Ask your LUMINA Admin/)).toBeNull();
      expect(connect()).toContain("Bearer lmn_YOUR_KEY");
      fireEvent.change(screen.getByLabelText(/Name of the key/), { target: { value: " my laptop " } });
      fireEvent.click(screen.getByRole("button", { name: "Make my key" }));
      expect(await screen.findByText("Your key is ready")).toBeTruthy();
      expect(make).toHaveBeenCalledWith("my laptop");
      expect(connect()).toContain("Bearer lmn_SECRET123");
      expect(connect()).not.toContain("lmn_YOUR_KEY");
      expect(screen.getByText("LUMINA is waiting for the first call with this key.")).toBeTruthy();

      state.keys = [own({ last_used_at: "2026-12-31T10:00:00Z" })];
      await vi.advanceTimersByTimeAsync(3_100);
      expect(await screen.findByText("It works. Your assistant used this key just now.")).toBeTruthy();

      // After "Done" nobody sees the key again.
      fireEvent.click(screen.getByRole("button", { name: "Done" }));
      expect(await screen.findByRole("table", { name: "Your keys" })).toBeTruthy();
      expect(document.body.textContent).not.toContain("lmn_SECRET123");
      expect(screen.getByText("lmn_AbCdEfGh…")).toBeTruthy();
    } finally {
      vi.useRealTimers();
    }
  });

  it("removes a key after a second click, and makes another one", async () => {
    const { remove } = serve(true, [own(), own({ id: "o2", note: "" })]);
    open();
    expect(await screen.findByText("Key without a name")).toBeTruthy();
    expect(screen.queryByLabelText(/Name of the key/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Remove my laptop" }));
    expect(remove).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Remove for good" }));
    expect(await screen.findByText(/"my laptop" is removed/)).toBeTruthy();
    expect(remove).toHaveBeenCalledWith("o1");
    await waitFor(() => expect(screen.queryByText("my laptop")).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "Make another key" }));
    expect(screen.getByLabelText(/Name of the key/)).toBeTruthy();
  });

  it("sends people to the LUMINA Admin when only admins make keys, and keeps theirs", async () => {
    serve(false, [own()]);
    open();
    expect(await screen.findByRole("table", { name: "Your keys" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: /Get your key$/ })).toBeTruthy();
    expect(screen.getByText(/Ask your LUMINA Admin for an/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Make (my|another) key/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Remove my laptop" })).toBeTruthy();
  });
});

describe("the MCP guide", () => {

  it("shows how to connect each assistant to this server, and never a real key", async () => {
    open();
    const url = `${window.location.origin}/mcp`;
    expect(await screen.findByRole("heading", { name: "Use LUMINA from your AI assistant" })).toBeTruthy();
    const text = () => document.querySelector("#connect")?.textContent ?? "";
    expect(text()).toContain(`claude mcp add --transport http lumina ${url} --scope user`);
    expect(text()).toContain("Bearer lmn_YOUR_KEY");

    fireEvent.click(screen.getByRole("button", { name: "VS Code" }));
    const json = JSON.parse(document.querySelector("#connect pre")?.textContent ?? "");
    expect(json.servers.lumina).toMatchObject({ type: "http", url });
    // VS Code asks for the key: it must be the same input that the header uses.
    expect(json.servers.lumina.headers.Authorization).toBe(`Bearer \${input:${json.inputs[0].id}}`);
    expect(json.inputs[0].password).toBe(true);
    expect(text()).not.toContain("lmn_");

    fireEvent.click(screen.getByRole("button", { name: "Other assistants" }));
    expect(text()).toContain("claude.ai don't work");
  });

  it("is linked from the header, and every entry of its list leads to a section", async () => {
    open();
    expect((await screen.findByRole("link", { name: "MCP guide" })).getAttribute("href")).toBe("/guide/mcp");
    const links = [...document.querySelectorAll(".gd-toc a")].map((a) => a.getAttribute("href") ?? "");
    expect(links.length).toBeGreaterThan(5);
    for (const href of links) expect(document.querySelector(href), href).toBeTruthy();
  });

  it("names the release in the sidebar and in the help", async () => {
    open();
    await waitFor(() => expect(screen.getAllByText("LUMINA release 9.8.7")).toHaveLength(2));
    expect(document.querySelector(".ps-foot")?.textContent).toContain("LUMINA release 9.8.7");
  });
});

describe("text to copy", () => {
  it("copies it", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    render(<Snippet title="Address" text="https://lumina.example/mcp" />);
    fireEvent.click(screen.getByRole("button", { name: "Copy: Address" }));
    expect(writeText).toHaveBeenCalledWith("https://lumina.example/mcp");
    expect(await screen.findByText("Copied")).toBeTruthy();
  });

  it("selects it when the page may not use the clipboard, as over http://", () => {
    vi.stubGlobal("navigator", { ...navigator, clipboard: undefined });
    render(<Snippet title="Address" text="https://lumina.example/mcp" />);
    fireEvent.click(screen.getByRole("button", { name: "Copy: Address" }));
    expect(screen.getByText(/press Ctrl\+C/)).toBeTruthy();
    expect(window.getSelection()?.toString()).toBe("https://lumina.example/mcp");
  });
});
