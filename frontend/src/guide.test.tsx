// The guides for users, Graph Managers and Project Admins: their texts, and where people find them (docs/22).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { find } from "./adminPages";
import sizes from "./guides/pictures.json";
import { readGuide } from "./guides/read";
import { markReport } from "./guides/reportMarks";
import { setCompany, setLogin, setUserName } from "./identity";
import { aLogin } from "./testing";

const TEXTS = import.meta.glob<string>("./guides/*.md", { eager: true, query: "?raw", import: "default" });
const FILES = Object.keys(import.meta.glob("./assets/guides/*.webp", { query: "?url" }));
const picturesIn = (text: string) => [...text.matchAll(/^!\[[^\]]+\]\(([^)]+)\)$/gm)].map((m) => m[1]);

const PAGE = `<html><head></head><body><b data-guide="The label of the root cause.">Confirmed</b><p data-guide="The cited lines.">a.log:4</p></body></html>`;
let role = "graph_manager";
let server: Record<string, unknown>;

beforeEach(() => {
  const access = () => ({ role, actor: "Bench tester", project_key: "SUZ", expires_at: "", can_approve: false, can_delete: false, can_override: false, by_password: true });
  server = {
    "GET /auth/session": { company: false },
    "GET /admin/session": { role: "lumina_admin", actor: "Bench tester", expires_at: "", by_password: true, login_id: "bench", shared: false },
    "GET /admin/home": { health: [], needs: [], projects: [], this_week: 0, running: 0 },
    "GET /projects": [],
    "GET /investigations": [],
    "GET /investigations/search": { items: [], total: 0 },
    "GET /report-example": { html: PAGE, scripts: false, custom: true },
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    const what = `${init?.method ?? "GET"} ${new URL(String(url), "http://lumina.test").pathname.replace("/api/v1", "")}`;
    const said =
      what === "GET /projects/SUZ/graphs"
        ? { project_key: "SUZ", project_name: "Suzuka", signed_in_as: null, access: access(), versions: [], updates: null }
        : what === "GET /agent-setup/SUZ"
          ? { project_key: "SUZ", project_name: "Suzuka", signed_in_as: null, access: role === "graph_manager" ? null : access() }
          : server[what];
    return new Response(JSON.stringify(said ?? { detail: `Not in the test: ${what}` }), { status: said ? 200 : 404 });
  });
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
const at = () => window.location.pathname;
const title = (name: string) => screen.findByRole("heading", { level: 1, name });

describe("the texts", () => {
  it("are three", () => {
    expect(Object.keys(TEXTS).sort()).toEqual(["graph-managers", "project-admins", "users"].map((n) => `./guides/${n}.md`));
  });

  it.each(Object.entries(TEXTS))("%s: is read to the end, and its links and pictures are there", (_, text) => {
    const guide = readGuide(text);
    expect(guide.title).toBeTruthy();
    expect(guide.lead).toBeTruthy();
    const ids = guide.sections.map((s) => s.id);
    expect(ids).toHaveLength(text.match(/^## /gm)!.length); // each one has an id
    expect(new Set(ids).size).toBe(ids.length);
    expect(guide.sections.every((s) => s.group)).toBe(true);
    // Formal (Siddhu, 31 Dec 2026): nobody is spoken to as "you". Names of buttons and states stay as they are.
    expect(text.replace(/\*\*.+?\*\*|\{.+?\}/g, "").match(/\b(you|yours?|we|our)\b|n't\b/gi)).toBeNull();

    for (const name of picturesIn(text)) expect(Object.keys(sizes)).toContain(name);
    const { container } = render(<>{guide.sections.map((s) => <section key={s.id}>{s.body}</section>)}</>, {
      wrapper: MemoryRouter,
      container: document.body.appendChild(document.createElement("div")),
    });
    expect(container.querySelectorAll("img")).toHaveLength(picturesIn(text).length);
    // Nothing is left of the marks of the text.
    container.querySelectorAll("pre, code").forEach((c) => c.remove());
    expect(container.textContent).not.toMatch(/\*\*|\]\(|\{\w|^\s*[|>#]|<kbd|`/m);
    for (const a of container.querySelectorAll<HTMLAnchorElement>('a[href^="#"]'))
      expect(ids, a.textContent!).toContain(a.getAttribute("href")!.slice(1));
  });

  it("use every picture that is there, and no other", () => {
    const used = new Set(Object.values(TEXTS).flatMap(picturesIn));
    const names = FILES.map((f) => f.replace(/^.*\/|\.webp$/g, "")).sort();
    expect(names).toEqual(Object.keys(sizes).sort());
    expect([...used].sort()).toEqual(names);
  });
});

describe("the user guide", () => {
  it("is a link at the top of every page, with its sections and pictures that open", async () => {
    open("/");
    fireEvent.click(await screen.findByRole("link", { name: "User guide" }));
    await title("User guide");
    expect(at()).toBe("/guide");
    const list = within(screen.getByRole("navigation", { name: "On this page" }));
    expect(list.getByRole("link", { name: "Start from a ticket" }).getAttribute("href")).toBe("#ticket");
    expect(document.getElementById("ticket")).toBeTruthy();
    const picture = screen.getByRole("button", { name: /^Make this picture larger: The empty page New investigation/ });
    const marks = within(picture.closest("figure")!).getAllByRole("listitem");
    expect(marks[2].textContent).toBe("Click Fetch details.");
    fireEvent.click(picture);
    const large = await screen.findByRole("dialog", { name: "The empty page New investigation" });
    fireEvent.click(within(large).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("shows a report in the template of this LUMINA, with numbered boxes that the template asks for", async () => {
    open("/guide#report");
    const frame = await screen.findByTitle<HTMLIFrameElement>("Example report");
    expect(frame.srcdoc).toContain("Confirmed");
    const boxes = frame.closest(".gd-rep")!.nextElementSibling!;
    expect(within(boxes as HTMLElement).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "The label of the root cause.",
      "The cited lines.",
    ]);
    // As it looks in real use: without the boxes and their script.
    fireEvent.click(screen.getByRole("button", { name: "Open in full size" }));
    const full = within(await screen.findByRole("dialog", { name: "Example report" }));
    expect(full.getByTitle<HTMLIFrameElement>("Example report in full size").srcdoc).not.toContain("<script");
  });
});

describe("the boxes on the example report", () => {
  it("lets only its own script run in a template without scripts", () => {
    const { html, texts } = markReport({ html: PAGE, scripts: false, custom: true });
    expect(texts).toHaveLength(2);
    const nonce = /script-src 'nonce-(\w+)'/.exec(html)![1];
    expect(html).toContain(`<script nonce="${nonce}">`);
  });

  it("knows LUMINA's own layout, and changes nothing in a template that asks for no boxes", () => {
    const own = `<html><head></head><body><span class="rc-badge">Confirmed</span><section id="s-summary">It hangs.</section></body></html>`;
    expect(markReport({ html: own, scripts: false, custom: false }).texts).toEqual([
      "The label of the root cause: Confirmed, Hypothesis or Ruled out.",
      "The course of events in three sentences.",
    ]);
    expect(markReport({ html: own, scripts: false, custom: true })).toEqual({ html: own, texts: [] });
  });
});

describe("the guides of a project", () => {
  it("a Graph Manager has one tab with their guide", async () => {
    role = "graph_manager";
    setLogin(aLogin({ admin: false, roles: [{ project_key: "SUZ", project_name: "Suzuka", role: "graph_manager", given_by: "", given_at: "" }] }));
    open("/graphs/SUZ");
    const tabs = within(await screen.findByRole("navigation", { name: "Parts of the project" }));
    fireEvent.click(tabs.getByRole("link", { name: "Guide" }));
    await title("Guide for Graph Managers");
    expect(at()).toBe("/graphs/SUZ/guide");
    const now = within(screen.getByRole("navigation", { name: "Parts of the project" }));
    expect(now.getByRole("link", { name: "Guide" }).getAttribute("aria-current")).toBe("page");
    expect(now.getByRole("link", { name: "Code graph" }).getAttribute("aria-current")).toBeNull();
    expect(screen.queryByRole("navigation", { name: "Guides" })).toBeNull();
  });

  it("a Project Admin has both", async () => {
    role = "project_admin";
    setLogin(aLogin({ admin: false, roles: [{ project_key: "SUZ", project_name: "Suzuka", role: "project_admin", given_by: "", given_at: "" }] }));
    open("/manage/SUZ/guide");
    await title("Guide for Project Admins");
    fireEvent.click(within(screen.getByRole("navigation", { name: "Guides" })).getByRole("link", { name: "For Graph Managers" }));
    await title("Guide for Graph Managers");
    expect(at()).toBe("/graphs/SUZ/guide");
    const tabs = within(screen.getByRole("navigation", { name: "Parts of the project" }));
    expect(tabs.getByRole("link", { name: "Guide" }).getAttribute("aria-current")).toBe("page");
  });
});

describe("LUMINA Admin", () => {
  beforeEach(() => setLogin(aLogin()));

  it("has the guides in its menu and in its search", async () => {
    open("/admin");
    fireEvent.click(await within(await screen.findByRole("navigation", { name: "Admin" })).findByRole("link", { name: "Guides" }));
    await title("Guide for Project Admins");
    expect(at()).toBe("/admin/guides/project-admins");
    fireEvent.click(within(screen.getByRole("navigation", { name: "Guides" })).getByRole("link", { name: "For Graph Managers" }));
    await title("Guide for Graph Managers");
    expect(at()).toBe("/admin/guides/graph-managers");
    expect(find("guide", []).map((f) => f.to)).toEqual(
      expect.arrayContaining(["/admin/guides/project-admins", "/admin/guides/graph-managers", "/guide"]),
    );
  });

  it("gets a link to the guide of a project there too", async () => {
    role = "lumina_admin";
    open("/graphs/SUZ/guide");
    await title("Guide for Graph Managers");
    await waitFor(() => expect(at()).toBe("/admin/guides/graph-managers"));
  });
});
