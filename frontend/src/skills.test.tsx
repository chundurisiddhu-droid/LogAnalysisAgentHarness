// The skill builder: choosing a project, the chat with one skill, and what an admin decides (F-49).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SkillBuilderHome, SkillChat, SkillCheck, SkillRow, SkillSource, SkillVersion, SkillsPage } from "./api";
import { AppShell } from "./components/AppShell";
import { lookText } from "./components/skills/SkillCheck";
import { moreOf, stateText, tabState } from "./components/skills/words";
import { setUserName } from "./identity";
import { AdminAllSkills } from "./pages/admin/AdminAllSkills";
import { SkillBuilder } from "./pages/SkillBuilder";
import { SkillChatPage } from "./pages/SkillChatPage";

const AT = "2026-12-27T10:00:00Z";
const row = (over: Partial<SkillRow> = {}): SkillRow => ({
  project_key: "CAM", project_name: "Camera", name: "detection", use_when: "Objects are missing.", status: "approved",
  change: "", in_use: true, on: true, chat_id: "chat-1", started_by: "Asha", sent_by: "Asha", sent_at: AT,
  decided_by: "Ben", decided_at: AT, reason: "", note: "", news: false, ...over,
});
const source = (over: Partial<SkillSource> = {}): SkillSource => ({
  ref: "doc:D1/3.4", kind: "doc", label: "SWAD 3.4", text: "Detection finds cars.", place: "Detection · Camera_SWAD.docx", ...over,
});
const version = (over: Partial<SkillVersion> = {}): SkillVersion => ({
  number: 1, status: "draft", use_when: "Objects are missing.", use_when_changed: false,
  sections: [
    { title: "What it does", numbered: false, lines: [{ text: "Detection finds cars.", sources: [source()], fresh: false }] },
    {
      title: "What to check", numbered: true,
      lines: [{ text: "Look at `NPU` first.", sources: [source({ ref: "said:3", kind: "person", label: "Asha", text: "NPU first", place: "" })], fresh: true }],
    },
  ],
  text: "---\nname: detection\n---\n\n## What it does", body: "## What it does\n- Detection finds cars.",
  changed_by: "Asha", changed_at: AT, note: "", sent_by: "", sent_at: null, decided_by: "", decided_at: null, reason: "", ...over,
});
const component = (name: string, over = {}) => ({
  id: name, name, also: [], folders: [`${name.toLowerCase()}/`], tags: [name.toUpperCase()], chapters: [], what: "",
  gets_from: [], gives_to: [], decided: true, changed_by: "LUMINA", skill: "", skill_status: "" as const, ...over,
});
const chat = (over: Partial<SkillChat> = {}): SkillChat => ({
  id: "chat-1", project_key: "CAM", project_name: "Camera", why_not: "", skill_name: "", component: "", status: "idle",
  stopping: false, started_by: "Asha", mine: true, news: false, in_use: null, skill_status: "", change: "",
  items: [{ id: 1, kind: "say", data: { text: "These are the components." }, by: "", created_at: AT }],
  components: [component("Detection"), component("Tracking")], graph: { number: 1, code_date: "2026-12-12" }, documents: [],
  skill: null, created_at: AT, ...over,
});
const withSkill = (over: Partial<SkillChat> = {}) =>
  chat({ skill: version(), skill_name: "detection", skill_status: "draft", component: "Detection", ...over });

/** What the server answers, by "METHOD path" without the query. */
let server: Record<string, (body: unknown) => unknown> = {};
let calls: { what: string; body: unknown }[] = [];
const sent = (what: string) => calls.filter((c) => c.what === what).map((c) => c.body);

beforeEach(() => {
  setUserName("Asha");
  calls = [];
  server = {
    "GET /projects": () => [{ key: "CAM", name: "Camera" }],
    "GET /investigations": () => [],
    "GET /skill-builder/news": () => ({ on: true, news: 0 }),
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    const at = new URL(String(url), "http://lumina.test");
    const what = `${init?.method ?? "GET"} ${at.pathname.replace("/api/v1", "")}`;
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : init?.body;
    calls.push({ what, body });
    const said = server[what]?.(body);
    return new Response(JSON.stringify(said ?? { detail: `Not in the test: ${what}` }), { status: said ? 200 : 404 });
  });
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

function Where() {
  return <output data-testid="at">{useLocation().pathname}</output>;
}
function show(at: string) {
  render(
    <MemoryRouter initialEntries={[at]}>
      <Routes>
        <Route element={<AppShell />}>
          <Route path="skill-builder" element={<SkillBuilder />} />
          <Route path="skill-builder/:key/:id" element={<SkillChatPage />} />
        </Route>
        <Route path="admin/all-skills" element={<AdminAllSkills />} />
        <Route path="admin/all-skills/:key/:name" element={<AdminAllSkills />} />
        <Route path="*" element={null} />
      </Routes>
      <Where />
    </MemoryRouter>,
  );
}
const where = () => screen.getByTestId("at").textContent;

describe("the start page", () => {
  const home = (over: Partial<SkillBuilderHome> = {}): SkillBuilderHome => ({
    on: true,
    projects: [
      { key: "CAM", name: "Camera", why_not: "", graph: { number: 1, code_date: "2026-12-12" }, components: 0, documents: [] },
      { key: "OLD", name: "Old", why_not: "An admin locked this project.", graph: null, components: 0, documents: [] },
    ],
    skills: [row({ news: true }), row({ name: "uplink", project_key: "OLD", project_name: "Old", status: "waiting", in_use: false })],
    unfinished: [],
    ...over,
  });

  it("asks for the project first, then starts the chat", async () => {
    server["GET /skill-builder"] = () => home();
    server["POST /projects/CAM/skill-chats"] = () => ({ id: "chat-1" });
    server["GET /projects/CAM/skill-chats/chat-1"] = () => chat();
    show("/skill-builder");
    const button = await screen.findByRole("button", { name: "Start the chat" });
    expect(button).toHaveProperty("disabled", true);
    expect(screen.getByText("Waits for admin approval")).toBeTruthy();
    const choose = screen.getByLabelText("Which project is the skill for?");
    fireEvent.change(choose, { target: { value: "OLD" } });
    expect(button).toHaveProperty("disabled", true);
    expect(screen.getByText("An admin locked this project.")).toBeTruthy();
    fireEvent.change(choose, { target: { value: "CAM" } });
    // Only the skills of this project are left.
    expect(screen.queryByText("Waits for admin approval")).toBeNull();
    fireEvent.click(button);
    await waitFor(() => expect(where()).toBe("/skill-builder/CAM/chat-1"));
  });

  it("says when an admin turned it off, and has no link in the menu then", async () => {
    server["GET /skill-builder"] = () => home({ on: false });
    server["GET /skill-builder/news"] = () => ({ on: false, news: 0 });
    show("/skill-builder");
    expect(await screen.findByText("The skill builder is turned off")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Start the chat" })).toBeNull();
    expect(screen.queryByRole("link", { name: /Skill builder/ })).toBeNull();
  });
});

describe("the chat", () => {
  const url = "/projects/CAM/skill-chats/chat-1";
  async function open(c: SkillChat) {
    server[`GET ${url}`] = () => c;
    show("/skill-builder/CAM/chat-1");
    await screen.findByText("These are the components.");
  }

  it("lists the components, and asks for one skill", async () => {
    await open(chat());
    server[`POST ${url}/messages`] = () => withSkill();
    expect(screen.getByRole("button", { name: "Detection" })).toBeTruthy();
    expect(screen.getByText("Add the SWAD of this project")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Create the skill for Detection" }));
    await screen.findByText("Detection finds cars.");
    expect(sent(`POST ${url}/messages`)).toEqual([{ text: "Create the skill for Detection.", answers: null }]);
    expect(screen.getByText("Not sent yet")).toBeTruthy();
  });

  it("sends with Enter, not with Shift and Enter", async () => {
    await open(chat());
    server[`POST ${url}/messages`] = () => chat({ status: "working" });
    const box = screen.getByLabelText("Message to LUMINA");
    fireEvent.change(box, { target: { value: "Create the detection skill" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(sent(`POST ${url}/messages`)).toEqual([]);
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByRole("button", { name: "Stop" })).toBeTruthy();
    expect(sent(`POST ${url}/messages`)).toHaveLength(1);
    expect(box).toHaveProperty("value", "");
  });

  it("keeps the text when it could not be sent", async () => {
    await open(chat());
    const box = screen.getByLabelText("Message to LUMINA");
    fireEvent.change(box, { target: { value: "Hello" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect((await screen.findByRole("alert")).textContent).toContain("Not in the test");
    expect(box).toHaveProperty("value", "Hello");
  });

  it("answers questions with a click", async () => {
    const questions = [
      { title: "Isp is only in the code.", detail: "", options: ["Keep it", "Leave it out"] },
      { title: "Heat is only in the SWAD.", detail: "", options: ["Keep it", "Leave it out"] },
    ];
    const items = [...chat().items, { id: 7, kind: "ask" as const, data: { questions }, by: "", created_at: AT }];
    await open(chat({ items }));
    server[`POST ${url}/messages`] = () => chat();
    const first = screen.getByRole("region", { name: "Isp is only in the code." });
    fireEvent.click(within(first).getByRole("button", { name: "Leave it out" }));
    fireEvent.click(screen.getByRole("button", { name: "Send my answers" }));
    await waitFor(() =>
      expect(sent(`POST ${url}/messages`)).toEqual([{ text: "", answers: { item: 7, picks: ["Leave it out", null] } }]),
    );
  });

  it("shows what a source says, and the file as the agent gets it", async () => {
    await open(withSkill());
    fireEvent.click(await screen.findByRole("button", { name: "SWAD 3.4" }));
    const box = screen.getByRole("complementary", { name: "Where it comes from" });
    expect(box.textContent).toContain("“Detection finds cars.”");
    expect(box.textContent).toContain("Camera_SWAD.docx");
    fireEvent.click(screen.getByRole("button", { name: "Asha said it" }));
    expect(screen.getByRole("complementary", { name: "Where it comes from" }).textContent).toContain("NPU first");
    fireEvent.click(screen.getByRole("button", { name: "As the agent gets it" }));
    expect(screen.getByLabelText("The skill as the agent gets it").textContent).toContain("name: detection");
  });

  it("goes to the admin with a note, and then waits", async () => {
    await open(withSkill());
    server[`POST ${url}/send`] = () =>
      withSkill({ skill_status: "waiting", skill: version({ status: "waiting", sent_by: "Asha", sent_at: AT }) });
    fireEvent.click(await screen.findByRole("button", { name: "Send to the admin" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "It would have helped." } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Send to the admin" }));
    expect(await screen.findByText("Waits for admin approval")).toBeTruthy();
    expect(sent(`POST ${url}/send`)).toEqual([{ note: "It would have helped." }]);
    expect(screen.queryByLabelText("Message to LUMINA")).toBeNull();
    expect(screen.getByRole("button", { name: "Take it back" })).toBeTruthy();
  });

  it("tells who started it what the admin decided, once", async () => {
    server[`POST ${url}/seen`] = () => ({});
    await open(withSkill({ news: true, skill_status: "approved", in_use: 1, skill: version({ status: "approved" }) }));
    await waitFor(() => expect(sent(`POST ${url}/seen`)).toHaveLength(1));
    expect(screen.getByText("The agent uses version 1 in investigations of Camera.")).toBeTruthy();
  });

  it("can only be read when the project is locked", async () => {
    await open(chat({ why_not: "An admin locked this project." }));
    expect(screen.getByText("An admin locked this project.")).toBeTruthy();
    expect(screen.queryByLabelText("Message to LUMINA")).toBeNull();
    expect(screen.queryByRole("button", { name: "Create the skill for Detection" })).toBeNull();
  });
});

describe("All skills, for an admin", () => {
  const list = (skills: SkillRow[], over: Partial<SkillsPage> = {}): SkillsPage => ({
    on: true, can_switch: true, projects: [{ id: "1", key: "CAM", name: "Camera" }, { id: "2", key: "RDR", name: "Radar" }], skills, ...over,
  });
  const waits = row({ name: "tracking", status: "waiting", in_use: false, on: false, note: "Two days on one ticket." });
  const check = (over: Partial<SkillCheck> = {}): SkillCheck => ({
    row: waits, component: "Tracking", skill: version({ status: "waiting", sent_by: "Asha", sent_at: AT }), in_use: null,
    versions: [{ number: 1, status: "waiting", sent_by: "Asha", decided_by: "", decided_at: null }],
    look: [{ kind: "person", text: "Look at `NPU` first.", detail: "", count: 0, names: ["Asha"] }], sources: ["SWAD", "person"], documents: [], ...over,
  });

  it("shows what waits, and turns a skill off", async () => {
    server["GET /admin/skills"] = () => list([row(), waits, row({ project_key: "RDR", project_name: "Radar", name: "heat", chat_id: null })]);
    server["PUT /projects/CAM/skills/detection/on"] = () => ({});
    show("/admin/all-skills");
    expect(await screen.findByText("1 skill waits for your approval")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Check tracking of Camera" }).getAttribute("href")).toBe("/admin/all-skills/CAM/tracking");
    expect(screen.getByText("2 skills, 2 turned on")).toBeTruthy();
    fireEvent.click(screen.getByRole("switch", { name: "detection of Camera" }));
    expect(await screen.findByText("2 skills, 1 turned on")).toBeTruthy();
    expect(sent("PUT /projects/CAM/skills/detection/on")).toEqual([{ on: false }]);
    fireEvent.change(screen.getByLabelText("Project"), { target: { value: "RDR" } });
    expect(screen.getByText("1 skill, 1 turned on")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Upload or write one" }).getAttribute("href")).toBe("/admin/projects/RDR/skills");
  });

  it("approves a skill, turned off if the admin wants", async () => {
    server["GET /projects/CAM/skills/tracking"] = () => check();
    server["POST /projects/CAM/skills/tracking/approve"] = () => check();
    server["GET /admin/skills"] = () => list([]);
    show("/admin/all-skills/CAM/tracking");
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("checkbox"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Approve" }));
    await screen.findByText("You approved tracking. It is one of the skills of Camera now, turned off.");
    expect(sent("POST /projects/CAM/skills/tracking/approve")).toEqual([{ number: 1, read: AT, on: false }]);
  });

  it("rejects only with a reason", async () => {
    server["GET /projects/CAM/skills/tracking"] = () => check();
    server["POST /projects/CAM/skills/tracking/reject"] = () => check();
    server["GET /admin/skills"] = () => list([]);
    show("/admin/all-skills/CAM/tracking");
    fireEvent.click(await screen.findByRole("button", { name: "Reject" }));
    const dialog = screen.getByRole("dialog");
    const reject = within(dialog).getByRole("button", { name: "Reject" });
    expect(reject).toHaveProperty("disabled", true);
    fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "Heat first." } });
    fireEvent.click(reject);
    await screen.findByText("You rejected tracking. Asha sees why in the chat.");
    expect(sent("POST /projects/CAM/skills/tracking/reject")).toEqual([{ number: 1, read: AT, reason: "Heat first." }]);
  });

  it("says that a change replaces the version in use", async () => {
    const changed = check({
      row: row({ name: "tracking", change: "waiting" }), in_use: 1,
      skill: version({ number: 2, status: "waiting", sent_by: "Asha", sent_at: AT }),
    });
    server["GET /projects/CAM/skills/tracking"] = () => changed;
    show("/admin/all-skills/CAM/tracking");
    expect(await screen.findByText("Change: waits for admin approval")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Approve the change" }));
    expect(screen.getByRole("dialog").textContent).toContain("Version 2 replaces version 1.");
    expect(screen.queryByRole("checkbox")).toBeNull(); // it stays on or off as it is
  });

  it("goes back to an earlier version", async () => {
    const versions = [1, 2].map((number) => ({ number, status: "approved" as const, sent_by: "Asha", decided_by: "Ben", decided_at: AT }));
    const used = check({ row: row({ name: "tracking" }), in_use: 2, versions, skill: version({ number: 2, status: "approved" }) });
    server["GET /projects/CAM/skills/tracking"] = () => used;
    server["POST /projects/CAM/skills/tracking/use/1"] = () => ({ ...used, in_use: 1, skill: version({ status: "approved" }) });
    show("/admin/all-skills/CAM/tracking");
    fireEvent.click(await screen.findByRole("button", { name: "Use version 1 again" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Use version 1" }));
    expect(await screen.findByRole("button", { name: "Use version 2 again" })).toBeTruthy();
  });
});

describe("the words", () => {
  it("say the status the same way everywhere", () => {
    expect(moreOf(row({ change: "waiting" }))).toBe("A change waits for admin approval");
    expect(tabState(withSkill({ skill_status: "approved", change: "rejected" }))).toEqual(["Rejected", "fail"]);
    expect(tabState(chat())).toBeNull();
  });

  it("say what happened to a skill", () => {
    const state = (what: string, more = {}) =>
      stateText({ id: 1, kind: "state", by: "Ben", created_at: AT, data: { what, text: "", ...more } })?.title;
    expect(state("sent", { change: true })).toBe("Ben sent the change to the admin");
    expect(state("approved")).toBe("Ben approved the skill");
    expect(state("something new")).toBeUndefined();
  });

  it("say what an admin should look at twice", () => {
    const look = (kind: string, over = {}) => lookText({ kind, text: "", detail: "", count: 0, names: [], ...over });
    expect(look("person", { text: "Heat first.", names: ["Asha", "Ben"] })[1]).toBe(
      "Only Asha and Ben said it. Neither the code nor a document has it.",
    );
    expect(look("unknown", { count: 1, names: ["DETEKT"] })).toEqual([
      "1 name that LUMINA can't find",
      "Not in the code graph, not in a document: DETEKT. Check the spelling.",
    ]);
  });
});
