// The skill builder: the start page, the chat with one skill, its files and numbers, and what an
// admin sees and decides (F-49, F-51).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  SkillBuilderHome, SkillChat, SkillCheck, SkillDocument, SkillNumbers, SkillProjectPage, SkillRow, SkillSource, SkillSum,
  SkillVersion, SkillsPage,
} from "./api";
import { AppShell } from "./components/AppShell";
import { lookText } from "./components/skills/SkillCheck";
import { cantRead, moreOf, shortCount, stateText, statusOf } from "./components/skills/words";
import { setUserName } from "./identity";
import { AdminAllSkills, AdminSkillCost } from "./pages/admin/AdminAllSkills";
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
  name, also: [], folders: [`${name.toLowerCase()}/`], tags: [name.toUpperCase()], chapters: [], skill: "", ...over,
});
const doc = (over: Partial<SkillDocument> = {}): SkillDocument => ({
  id: "d1", name: "D1", label: "SWAD", filename: "Camera_SWAD.docx", kind: "docx", size: 2048, status: "ready", error: "",
  facts: { pages: 12, chapters: 5, pictures: 1, lost: 0, from_pictures: 0, unread: 0 }, added_by: "Asha", created_at: AT, mine: true, ...over,
});
const OPUS = { id: "m1", name: "Claude Opus" };
const SONNET = { id: "m2", name: "Claude Sonnet" };
const sum = (over: Partial<SkillSum> = {}): SkillSum => ({
  calls: 0, input_tokens: 0, cached_tokens: 0, output_tokens: 0, cost: 0, cost_missing: false, ...over,
});
const chat = (over: Partial<SkillChat> = {}): SkillChat => ({
  id: "chat-1", project_key: "CAM", project_name: "Camera", why_not: "", skill_name: "", component: "", status: "idle",
  stopping: false, started_by: "Asha", mine: true, news: false, in_use: null, skill_status: "", change: "",
  items: [{ id: 1, kind: "say", data: { text: "Which one do you mean?" }, by: "", created_at: AT }],
  graph: { number: 1, code_date: "2026-12-12" }, documents: [], skill: null, model: OPUS,
  usage: { total: sum(), steps: [], models: [] }, created_at: AT, ...over,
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
    "GET /models": () => [OPUS, SONNET],
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    const at = new URL(String(url), "http://lumina.test");
    const what = `${init?.method ?? "GET"} ${at.pathname.replace("/api/v1", "")}`;
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : init?.body;
    calls.push({ what, body });
    const said = await server[what]?.(body);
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
        <Route path="admin/all-skills/cost" element={<AdminSkillCost />} />
        <Route path="admin/all-skills/:key/:name" element={<AdminAllSkills />} />
        <Route path="*" element={null} />
      </Routes>
      <Where />
    </MemoryRouter>,
  );
}
const where = () => screen.getByTestId("at").textContent;

/** Files as someone chooses them, all at once. */
const choose = (...names: string[]) =>
  fireEvent.change(screen.getByLabelText("Files"), { target: { files: names.map((n) => new File(["x"], n)) } });

describe("the start page", () => {
  const home = (over: Partial<SkillBuilderHome> = {}): SkillBuilderHome => ({
    on: true,
    projects: [{ key: "CAM", name: "Camera", why_not: "" }, { key: "OLD", name: "Old", why_not: "An admin locked this project." }],
    skills: [
      row({ news: true }),
      row({ name: "tracking", status: "waiting", in_use: false, chat_id: "chat-2" }),
      row({ name: "uplink", project_key: "OLD", project_name: "Old" }),
    ],
    unfinished: [],
    ...over,
  });
  const page = (over: Partial<SkillProjectPage> = {}): SkillProjectPage => ({
    key: "CAM", name: "Camera", why_not: "", graph: { number: 1, code_date: "2026-12-12" }, documents: [], model: OPUS,
    components: [component("Detection", { skill: "detection", chapters: [{ ref: "doc:D1/5", label: "SWAD 5" }] }), component("Isp")], ...over,
  });

  it("shows the skills of all projects until someone chooses one", async () => {
    server["GET /skill-builder"] = () => home();
    server["GET /projects/OLD/skill-builder"] = () => page({ key: "OLD", name: "Old", why_not: "An admin locked this project." });
    show("/skill-builder");
    expect(await screen.findByText("Waits for admin approval")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Build the skill" })).toBeNull();
    fireEvent.change(screen.getByLabelText("Build a skill for"), { target: { value: "OLD" } });
    expect(await screen.findByText("An admin locked this project.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Build the skill" })).toBeNull();
    expect(screen.queryByText("Waits for admin approval")).toBeNull(); // only the skills of this project are left
  });

  it("takes several files and the model along, and leaves out what can't be read", async () => {
    let n = 0;
    server["GET /skill-builder"] = () => home();
    server["GET /projects/CAM/skill-builder"] = () => page();
    server["POST /projects/CAM/documents"] = () => doc({ id: `d${++n}` });
    server["POST /projects/CAM/skill-chats"] = () => ({ id: "chat-1" });
    server["GET /projects/CAM/skill-chats/chat-1"] = () => chat();
    show("/skill-builder?project=CAM");
    const build = await screen.findByRole("button", { name: "Build the skill" });
    expect(build).toHaveProperty("disabled", true);
    choose("Camera_SWAD.docx", "Notes.doc", "NPU.pdf");
    expect(screen.getByText("Old Word format. Save it as .docx and add it again.")).toBeTruthy();
    await waitFor(() => expect(screen.getAllByText("12 pages, 5 chapters, 1 picture")).toHaveLength(2));
    fireEvent.change(screen.getByLabelText("Which skill do you need?"), { target: { value: "Create the detection skill" } });
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "m2" } });
    fireEvent.click(build);
    await waitFor(() => expect(where()).toBe("/skill-builder/CAM/chat-1"));
    expect(sent("POST /projects/CAM/skill-chats")).toEqual([
      { text: "Create the detection skill", documents: ["d1", "d2"], model_id: "m2", component: "" },
    ]);
  });

  it("takes a file away again when someone takes it out", async () => {
    server["GET /skill-builder"] = () => home();
    server["GET /projects/CAM/skill-builder"] = () => page();
    server["POST /projects/CAM/documents"] = () => doc();
    server["DELETE /projects/CAM/documents/d1"] = () => ({});
    show("/skill-builder?project=CAM");
    await screen.findByRole("button", { name: "Build the skill" });
    choose("Camera_SWAD.docx");
    await screen.findByText("12 pages, 5 chapters, 1 picture");
    fireEvent.click(screen.getByRole("button", { name: "Take out Camera_SWAD.docx" }));
    expect(screen.queryByText("Camera_SWAD.docx")).toBeNull();
    await waitFor(() => expect(sent("DELETE /projects/CAM/documents/d1")).toHaveLength(1));
  });

  it("starts from a component, or opens the skill it has", async () => {
    server["GET /skill-builder"] = () => home();
    server["GET /projects/CAM/skill-builder"] = () => page();
    server["POST /projects/CAM/skill-chats"] = () => ({ id: "chat-1" });
    show("/skill-builder?project=CAM");
    expect((await screen.findByRole("link", { name: "Open detection of Camera" })).getAttribute("href")).toBe("/skill-builder/CAM/chat-1");
    expect(screen.getByText("Only in the code")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open tracking of Camera" })).toBeTruthy(); // about no component of the list
    fireEvent.change(screen.getByLabelText("Find a component"), { target: { value: "isp" } });
    expect(screen.queryByRole("link", { name: "Open detection of Camera" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Build a skill for Isp" }));
    expect(screen.getByLabelText("Which skill do you need?")).toHaveProperty("value", "Create the skill for Isp.");
    fireEvent.click(screen.getByRole("button", { name: "Build the skill" }));
    await waitFor(() => expect(sent("POST /projects/CAM/skill-chats")).toHaveLength(1));
    expect(sent("POST /projects/CAM/skill-chats")[0]).toMatchObject({ component: "Isp", model_id: null, documents: [] });
  });

  it("says when an admin turned it off, and has no link in the menu then", async () => {
    server["GET /skill-builder"] = () => home({ on: false });
    server["GET /skill-builder/news"] = () => ({ on: false, news: 0 });
    show("/skill-builder");
    expect(await screen.findByText("The skill builder is turned off")).toBeTruthy();
    expect(screen.queryByRole("link", { name: /Skill builder/ })).toBeNull();
  });
});

describe("the chat", () => {
  const url = "/projects/CAM/skill-chats/chat-1";
  async function open(c: SkillChat) {
    server[`GET ${url}`] = () => c;
    show("/skill-builder/CAM/chat-1");
    await screen.findByText("Which one do you mean?");
  }

  it("sends with Enter, not with Shift and Enter", async () => {
    await open(chat());
    server[`POST ${url}/messages`] = () => chat({ status: "working" });
    const box = screen.getByLabelText("Message to LUMINA");
    fireEvent.change(box, { target: { value: "Create the detection skill" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(sent(`POST ${url}/messages`)).toEqual([]);
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByRole("button", { name: "Stop" })).toBeTruthy();
    expect(sent(`POST ${url}/messages`)).toEqual([{ text: "Create the detection skill" }]);
  });

  it("keeps the text when it could not be sent", async () => {
    await open(chat());
    const box = screen.getByLabelText("Message to LUMINA");
    fireEvent.change(box, { target: { value: "Hello" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect((await screen.findByRole("alert")).textContent).toContain("Not in the test");
    expect(box).toHaveProperty("value", "Hello");
  });

  it("sends more files without a word", async () => {
    await open(withSkill());
    server["POST /projects/CAM/documents"] = () => doc({ id: "d7" });
    server[`POST ${url}/messages`] = () => withSkill({ status: "working" });
    choose("Test_report.pdf");
    await screen.findByText("12 pages, 5 chapters, 1 picture");
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(sent(`POST ${url}/messages`)).toEqual([{ text: "", documents: ["d7"] }]));
  });

  it("asks one question after the other, and sends the answers after the last", async () => {
    const questions = [
      { title: "Which are harmless?", detail: "", options: ["`warmup slow`", "`first frame dropped`", "None"], several: true },
      { title: "Which limit counts?", detail: "They differ.", options: ["40 ms", "50 ms"] },
    ];
    const items = [...chat().items, { id: 7, kind: "ask" as const, data: { questions }, by: "", created_at: AT }];
    await open(chat({ items }));
    server[`POST ${url}/messages`] = () => chat();
    expect(screen.getByText("Question 1 of 2")).toBeTruthy();
    expect(screen.queryByText("Which limit counts?")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "warmup slow" }));
    fireEvent.click(screen.getByRole("button", { name: "first frame dropped" }));
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    fireEvent.click(screen.getByRole("button", { name: "Skip, I don't know" }));
    await waitFor(() =>
      expect(sent(`POST ${url}/messages`)).toEqual([
        { text: "", answers: { item: 7, picks: ["`warmup slow`, `first frame dropped`", null] } },
      ]),
    );
  });

  it("shows what a line comes from, and changes that line in the chat", async () => {
    await open(withSkill());
    fireEvent.click(await screen.findByRole("button", { name: /Detection finds cars/ }));
    expect(screen.getByText("“Detection finds cars.”")).toBeTruthy();
    expect(screen.getByText("Detection · Camera_SWAD.docx")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Change this line" }));
    const box = screen.getByLabelText("Message to LUMINA");
    expect(document.activeElement).toBe(box);
    server[`POST ${url}/messages`] = () => withSkill();
    fireEvent.change(box, { target: { value: "It finds bicycles too" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() =>
      expect(sent(`POST ${url}/messages`)).toEqual([{ text: "It finds bicycles too", about: "Detection finds cars." }]),
    );
  });

  it("marks what nobody knows yet, and shows the file that the agent gets", async () => {
    const open1 = { title: "Harmless", numbered: false, lines: [{ text: "Not known yet.", sources: [], fresh: false }] };
    await open(withSkill({ skill: version({ sections: [open1] }) }));
    expect((await screen.findByRole("button", { name: /Not known yet/ })).textContent).toContain("Open");
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("button", { name: "See the file the agent gets" }));
    expect(screen.getByLabelText("The skill as the agent gets it").textContent).toContain("name: detection");
  });

  it("shows calls, tokens and cost, and goes on with another model", async () => {
    const step = { ...sum({ calls: 6, input_tokens: 90_000, output_tokens: 4_000, cost: 0.42 }), said: "", model_name: "Claude Opus" };
    const usage = {
      total: sum({ calls: 28, input_tokens: 380_000, cached_tokens: 200_000, output_tokens: 17_000, cost: 1.55 }),
      steps: [{ ...step, step: "build" as const }, { ...step, step: "message" as const, said: "Look at the heat", model_name: "Claude Sonnet" }],
      models: [{ ...step }, { ...step, model_name: "Claude Sonnet" }],
    };
    await open(withSkill({ usage }));
    const button = screen.getByRole("button", { name: /28 calls/ });
    expect(button.textContent).toBe("28 calls397k tokensCost 1.55");
    fireEvent.click(button);
    const drawer = within(screen.getByRole("dialog", { name: "Calls, tokens and cost" }));
    expect(drawer.getByText("200,000 from the cache")).toBeTruthy();
    expect(drawer.getByText("“Look at the heat”")).toBeTruthy();
    expect(drawer.getAllByRole("table")).toHaveLength(2);
    fireEvent.click(drawer.getByRole("button", { name: "Close" }));
    server[`PUT ${url}/model`] = () => withSkill({ model: SONNET });
    const select = screen.getByLabelText("Model for the next answers");
    fireEvent.change(select, { target: { value: "m2" } });
    await waitFor(() => expect(select).toHaveProperty("value", "m2"));
    expect(sent(`PUT ${url}/model`)).toEqual([{ model_id: "m2" }]);
  });

  it("does what the admin wrote, with one click", async () => {
    const no = { id: 9, kind: "state" as const, data: { what: "rejected", text: "Add the heat." }, by: "Ravi", created_at: AT };
    await open(withSkill({ items: [...chat().items, no], skill_status: "rejected", skill: version({ status: "rejected", reason: "Add the heat." }) }));
    server[`POST ${url}/messages`] = () => withSkill({ status: "working" });
    fireEvent.click(screen.getByRole("button", { name: "Do what Ravi says" }));
    await waitFor(() => expect(sent(`POST ${url}/messages`)).toEqual([{ text: "Do what Ravi says." }]));
  });

  it("lists the files of the project, and removes one", async () => {
    server["GET /projects/CAM/documents"] = () => [doc(), doc({ id: "d2", filename: "Old.pdf", label: "Old", mine: false })];
    server["DELETE /projects/CAM/documents/d1"] = () => ({});
    await open(withSkill({ documents: [doc()] }));
    fireEvent.click(screen.getByRole("button", { name: /^Files/ }));
    const drawer = within(screen.getByRole("dialog", { name: "Files of Camera" }));
    expect(await drawer.findByText("Old.pdf")).toBeTruthy();
    expect(drawer.queryByRole("button", { name: "Remove Old.pdf" })).toBeNull(); // someone else's
    fireEvent.click(drawer.getByRole("button", { name: "Remove Camera_SWAD.docx" }));
    fireEvent.click(drawer.getByRole("button", { name: "Remove it" }));
    await waitFor(() => expect(drawer.queryByText("Camera_SWAD.docx")).toBeNull());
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

  it("says that it opens the skill, or why it can't", async () => {
    let answer = (_: unknown) => {};
    server["GET /projects/CAM/skills/tracking"] = () => new Promise((done) => (answer = done));
    show("/admin/all-skills/CAM/tracking");
    expect(screen.getByText("Opening the skill…")).toBeTruthy();
    expect(screen.getByRole("link", { name: "All skills" })).toBeTruthy();
    await waitFor(() => expect(calls.length).toBeGreaterThan(0));
    answer(check());
    expect(await screen.findByRole("button", { name: "Approve" })).toBeTruthy();
    expect(screen.queryByText("Opening the skill…")).toBeNull();
    cleanup();
    show("/admin/all-skills/CAM/gone");
    expect((await screen.findByRole("alert")).textContent).toContain("Not in the test");
    expect(screen.getByRole("link", { name: "All skills" }).getAttribute("href")).toBe("/admin/all-skills");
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

describe("Models and cost, for an admin", () => {
  it("shows what each project, model and skill used, and sets the first model", async () => {
    const used = sum({ calls: 12, input_tokens: 80_000, output_tokens: 3_000, cost: 0.61, cost_missing: true });
    const numbers = (over: Partial<SkillNumbers["projects"][number]> = {}): SkillNumbers => ({
      total: used,
      projects: [{ ...used, key: "CAM", name: "Camera", skills: 2, skill_model: null, default_model: OPUS, ...over }],
      models: [{ ...used, model_name: "Claude Opus", skills: 2 }],
      skills: [
        { ...used, project_key: "CAM", project_name: "Camera", name: "detection", started_by: "Asha", status: "approved", models: ["Claude Opus"] },
        { ...used, project_key: "CAM", project_name: "Camera", name: "", started_by: "Ben", status: "thrown_away", models: ["Claude Opus", "Claude Sonnet"] },
      ],
    });
    server["GET /admin/projects"] = () => [{ id: "1", key: "CAM", name: "Camera", status: "active" }];
    server["GET /admin/skills/usage"] = () => numbers();
    show("/admin/all-skills/cost");
    expect(await screen.findByText("Thrown away, by Ben")).toBeTruthy();
    expect(screen.getAllByText("0.6100 *").length).toBeGreaterThan(3);
    const select = await screen.findByLabelText("Model for new skills of Camera");
    await within(select).findByRole("option", { name: "Claude Sonnet" });
    expect(select.textContent).toContain("Project default (Claude Opus)");
    server["PUT /admin/projects/CAM/skill-model"] = () => ({});
    server["GET /admin/skills/usage"] = () => numbers({ skill_model: SONNET });
    fireEvent.change(select, { target: { value: "m2" } });
    await waitFor(() => expect(screen.getByLabelText("Model for new skills of Camera")).toHaveProperty("value", "m2"));
    expect(sent("PUT /admin/projects/CAM/skill-model")).toEqual([{ model_id: "m2" }]);
  });
});

describe("the words", () => {
  it("say the status the same way everywhere", () => {
    expect(moreOf(row({ change: "waiting" }))).toBe("A change waits for admin approval");
    expect(statusOf(withSkill({ skill_status: "approved", change: "rejected" }))).toEqual(["Rejected", "fail"]);
    expect(statusOf(chat())).toBeNull();
  });

  it("say what happened to a skill", () => {
    const state = (what: string, more = {}) =>
      stateText({ id: 1, kind: "state", by: "Ben", created_at: AT, data: { what, text: "", ...more } })?.title;
    expect(state("sent", { change: true })).toBe("Ben sent the change to the admin");
    expect(state("approved")).toBe("Ben approved the skill");
    expect(state("model", { text: "Claude Sonnet" })).toBe("From now on LUMINA works with Claude Sonnet");
    expect(state("something new")).toBeUndefined();
  });

  it("say what can't be read, and big numbers in short", () => {
    expect([cantRead("a.docx"), cantRead("B.PDF"), cantRead("a.pptx"), cantRead("folder")]).toEqual([
      "", "", "LUMINA can't read this kind of file.", "LUMINA can't read this kind of file.",
    ]);
    expect([999, 1_499, 397_200, 999_600, 1_240_000].map(shortCount)).toEqual(["999", "1k", "397k", "1.0M", "1.2M"]);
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
    expect(look("not_compared")[0]).toBe("LUMINA couldn't look up the names");
  });
});
