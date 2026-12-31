// The page Home, and the page Investigations that it leads to (F-61).
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { InvestigationBrief } from "./api";
import { App } from "./App";
import { readGuide } from "./guides/read";
import guideText from "./guides/users.md?raw";
import { setCompany, setUserName } from "./identity";

const brief = (id: string, over: Partial<InvestigationBrief> = {}): InvestigationBrief => ({
  id,
  project_key: "BRK",
  project_name: "Brakes",
  ticket_key: id.toUpperCase(),
  title: `Bug ${id}`,
  status: "completed",
  status_detail: "",
  agent: "rca_fta",
  model_name: "Demo",
  started_by: "Ana M",
  mine: true,
  created_at: "2026-12-30T09:00:00Z",
  input_bytes: 0,
  file_count: 0,
  cost: 0,
  cost_missing: false,
  input_tokens: 0,
  output_tokens: 0,
  report_version: 2,
  root_cause_label: "hypothesis",
  root_cause: "It hangs.",
  ...over,
});

let mine: InvestigationBrief[];
let waiting: InvestigationBrief[];
let total: number;
let searched: URLSearchParams[];
let projects: unknown[];

beforeEach(() => {
  [mine, waiting, total, searched, projects] = [[], [], 0, [], [{ id: "p1", key: "BRK", name: "Brakes", status: "active" }]];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
    const { pathname, searchParams } = new URL(String(url), "http://lumina.test");
    const path = pathname.replace("/api/v1", "");
    if (path === "/investigations/search") searched.push(searchParams);
    const said: Record<string, unknown> = {
      "/auth/session": { company: false },
      "/projects": projects,
      "/investigations": [],
      "/skill-builder/news": { on: true, news: 0 },
      "/investigations/search":
        searchParams.get("mine") === "true"
          ? { items: mine, total: total || mine.length }
          : { items: searchParams.get("status") === "waiting" ? waiting : [], total: 0 },
    };
    return new Response(JSON.stringify(said[path] ?? { detail: "Not in the test" }), { status: path in said ? 200 : 404 });
  });
  setUserName("Ana M");
  setCompany(null);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
  setUserName(null);
  setCompany(undefined);
});

function open(path: string) {
  window.history.replaceState(null, "", path);
  return render(<App />);
}
const box = async (name: string) => within((await screen.findByRole("heading", { level: 2, name })).closest("section")!);

describe("Home", () => {
  it("shows what the person started, each with what can be done now", async () => {
    mine = [
      brief("brk-3", { status: "waiting", report_version: null }),
      brief("brk-2", { status: "running" }),
      brief("brk-1"),
      brief("brk-0", { status: "failed", report_version: null }),
    ];
    open("/");
    const list = await box("My investigations");
    const rows = await list.findAllByRole("listitem");
    expect(rows).toHaveLength(4);
    expect(within(rows[0]).getByRole("link", { name: "Answer the question about BRK-3" }).getAttribute("href")).toBe("/investigations/brk-3");
    expect(within(rows[1]).getByText("Running")).toBeTruthy(); // the report before this turn isn't the last word
    expect(within(rows[2]).getByRole("link", { name: "Report of BRK-1" }).getAttribute("href")).toBe("/investigations/brk-1/report/2");
    expect(within(rows[3]).getByText("Failed")).toBeTruthy();
    expect(list.queryByText(/Show all/)).toBeNull();
    // Nothing of what is on the page Investigations: no search, no numbers of projects.
    expect(screen.queryByRole("search")).toBeNull();
    expect(within(screen.getByRole("main")).queryByText("Brakes")).toBeNull();
  });

  it("shows what waits for an answer, but nothing twice", async () => {
    const own = brief("brk-3", { status: "waiting" });
    const later = brief("brk-4", { status: "waiting", mine: false, started_by: "Ravi K" }); // the person ran it again
    mine = [own, later];
    waiting = [own, later, brief("brk-5", { status: "waiting", mine: false, started_by: "Ravi K" })];
    open("/");
    const rows = within(await (await box("Waiting for an answer")).findByRole("list")).getAllByRole("listitem");
    expect(rows).toHaveLength(1);
    expect(rows[0].textContent).toMatch(/^BRK-5Bug brk-5Brakes · Ravi K · .+Answer$/);
  });

  it("is short for someone new", async () => {
    open("/");
    await (await box("My investigations")).findByText("No investigations started yet.");
    expect(screen.queryByRole("heading", { name: "Waiting for an answer" })).toBeNull();
    expect(screen.getAllByRole("link", { name: "+ New investigation" })).toHaveLength(2); // here and in the sidebar
    const menu = within(screen.getByRole("navigation", { name: "Main" })).getAllByRole("link").map((a) => a.textContent);
    expect(menu).toEqual(["Home", "Investigations", "Skill builder"]);
  });

  it("says that there are no projects", async () => {
    projects = [];
    open("/");
    expect((await screen.findByText(/No projects yet\. A LUMINA Admin/)).textContent).toContain("LUMINA Admin");
  });

  it("leads to parts of the guides that are there", async () => {
    open("/");
    const links = (await box("Guides")).getAllByRole("link").map((a) => a.getAttribute("href")!);
    const parts = readGuide(guideText).sections.map((s) => `/guide#${s.id}`);
    expect(links).toHaveLength(6);
    for (const to of links) expect([...parts, "/guide/mcp"]).toContain(to);
  });

  it("leads to all of them when there are more than it shows", async () => {
    mine = [brief("brk-1")];
    total = 31;
    open("/");
    const all = await (await box("My investigations")).findByRole("link", { name: "Show all 31" });
    expect(all.getAttribute("href")).toBe("/investigations?started_by=Ana+M");
  });
});

describe("Investigations", () => {
  it("begins with the filters in its address, also where Active runs was", async () => {
    open("/active");
    expect(await screen.findByRole("heading", { level: 1, name: "Investigations" })).toBeTruthy();
    expect(window.location.search).toBe("?status=active");
    expect(screen.getByRole<HTMLSelectElement>("combobox", { name: "Status" }).value).toBe("active");
    await waitFor(() => expect(searched.at(-1)?.get("status")).toBe("active"));
    cleanup();
    open("/investigations?started_by=Ana+M");
    expect((await screen.findByRole<HTMLInputElement>("textbox", { name: "Started by" })).value).toBe("Ana M");
    await waitFor(() => expect(searched.at(-1)?.get("started_by")).toBe("Ana M"));
  });
});
