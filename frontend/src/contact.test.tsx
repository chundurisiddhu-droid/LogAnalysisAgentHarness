// The button Contact at the bottom of the sidebar, and the page where LUMINA Admins enter what it shows.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import type { Contact } from "./api";
import { setCompany, setLogin, setUserName } from "./identity";
import { aLogin } from "./testing";

const kim = { name: "Kim Tanaka", about: "Access", email: "kim@example.com", phone: "1234" };
let contact: Contact;
let saved: Contact[];
let asked: string[];

beforeEach(() => {
  contact = { people: [kim], text: "See https://wiki.example.com/lumina.\nMondays 10:00" };
  saved = [];
  asked = [];
  const server: Record<string, unknown> = {
    "GET /admin/session": { role: "lumina_admin", actor: "Bench tester", expires_at: "", by_password: true, login_id: "bench", shared: false },
    "GET /admin/home": { health: [], needs: [], asking: 0, projects: [], this_week: 0, running: 0 },
    "GET /auth/session": { company: false },
    "GET /health": { status: "ok", database: "ok", version: "1.2.3" },
    "GET /projects": [],
    "GET /investigations": [],
    "GET /investigations/search": { items: [], total: 0 },
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    const what = `${init?.method ?? "GET"} ${new URL(String(url), "http://lumina.test").pathname.replace("/api/v1", "")}`;
    asked.push(what);
    if (what === "PUT /admin/contact") {
      contact = JSON.parse(init!.body as string) as Contact;
      saved.push(contact);
    }
    const said = what.endsWith("/contact") ? contact : server[what];
    return new Response(JSON.stringify(said ?? { detail: `Not in the test: ${what}` }), { status: said ? 200 : 404 });
  });
  localStorage.setItem("lumina.opening", "2999-01-01");
  setUserName("Ana M");
  setCompany(null);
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

describe("the button Contact", () => {
  it("shows the names and the text, and asks for them only then", async () => {
    open("/");
    const button = await screen.findByRole("button", { name: "Contact" });
    expect(asked).not.toContain("GET /contact");
    fireEvent.click(button);
    const dialog = within(screen.getByRole("dialog", { name: "Contact" }));
    expect((await dialog.findByRole("link", { name: "kim@example.com" })).getAttribute("href")).toBe("mailto:kim@example.com");
    expect(dialog.getByText("Kim Tanaka")).toBeTruthy();
    expect(dialog.getByText("1234")).toBeTruthy();
    // The full stop behind an address doesn't belong to it.
    expect(dialog.getByRole("link", { name: /wiki/ }).getAttribute("href")).toBe("https://wiki.example.com/lumina");
    fireEvent.click(dialog.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("says who enters them as long as there are none", async () => {
    contact = { people: [], text: "" };
    open("/");
    fireEvent.click(await screen.findByRole("button", { name: "Contact" }));
    expect(await screen.findByText(/No contacts yet\. A LUMINA Admin enters them/)).toBeTruthy();
  });
});

describe("the page Contact in LUMINA Admin", () => {
  it("adds, removes and saves people, and shows a preview", async () => {
    setLogin(aLogin());
    open("/admin/contact");
    const first = within(await screen.findByRole("group", { name: "Person 1" }));
    expect(first.getByLabelText("Name")).toHaveProperty("value", "Kim Tanaka");
    fireEvent.click(screen.getByRole("button", { name: "Add a person" }));
    fireEvent.change(within(screen.getByRole("group", { name: "Person 2" })).getByLabelText("Name"), { target: { value: "Robin" } });
    fireEvent.click(screen.getByRole("button", { name: "Remove Kim Tanaka" }));
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    const dialog = screen.getByRole("dialog", { name: "Contact" });
    expect(await within(dialog).findByText("Robin")).toBeTruthy();
    expect(within(dialog).queryByText("Kim Tanaka")).toBeNull();
    expect(saved).toEqual([]);
    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Saved.")).toBeTruthy();
    await waitFor(() => expect(saved.map((s) => s.people.map((p) => p.name))).toEqual([["Robin"]]));
  });
});
