// Skills and instructions: the lists, adding one thing, and what is not live yet (F-42).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SetupFound, SetupItem, SetupPage } from "./api";
import { nameFor } from "./components/setup/Files";
import { SetupView } from "./components/setup/SetupView";
import { bodyOf, changesText, cleanName, finalName, placeOf, stateTag } from "./components/setup/words";

const item = (name: string, over: Partial<SetupItem> = {}): SetupItem => ({
  kind: "skill", name, description: "The logs show UPLINK errors.", state: "live", files: [`skills/${name}/SKILL.md`],
  pinned: false, problems: 0, approval: null, overrides_global: false, ...over,
});
const uplink = item("uplink", { state: "changed", problems: 1 });
const count = item("count", { kind: "script", description: "Counts lines.", state: "new", approval: "pending", files: ["scripts/count/count.py"] });

const page = (over: Partial<SetupPage> = {}): SetupPage => ({
  scope: "project",
  project_key: "SUZ",
  project_name: "Suzuka",
  access: { role: "project_admin", actor: "Bench tester", project_key: "SUZ", expires_at: "", can_approve: false, by_password: true },
  signed_in_as: null,
  shared_ids: [],
  live_number: 1,
  has_draft: true,
  draft_base: 1,
  draft_by: "Bench tester",
  draft_at: "2026-12-21T08:00:00Z",
  draft_changed: true,
  contents: {
    files: [
      { path: "AGENTS.md", bytes: 40, sha256: "a", change: "same", approval: null },
      { path: "scripts/count/count.py", bytes: 90, sha256: "b", change: "added", approval: "pending" },
      { path: "skills/uplink/SKILL.md", bytes: 70, sha256: "c", change: "changed", approval: null },
    ],
    problems: [{ path: "skills/uplink/SKILL.md", message: "The header needs a description.", level: "error" }],
    bytes: 200,
    agents_md: true,
    skills: [],
    subagents: [],
    scripts: [],
    docs: 0,
  },
  items: [item("", { kind: "instructions", files: ["AGENTS.md"] }), uplink, count],
  global_items: [item("can-traces", { description: "There is a CAN trace." }), item("uplink")],
  versions: [
    {
      number: 1,
      note: "First",
      created_by: "Bench tester",
      created_role: "project_admin",
      created_at: "2026-12-20T08:00:00Z",
      live: true,
      files: 1,
      bytes: 40,
      added: ["AGENTS.md"],
      removed: [],
      changed: [],
    },
  ],
  test_runs: [],
  tools: [],
  models: [],
  global_skills: [],
  sandbox_on: false,
  max_file_bytes: 1_000_000,
  max_bundle_bytes: 20_000_000,
  ...over,
});
const calm = (over: Partial<SetupPage> = {}) =>
  page({ has_draft: false, draft_changed: false, draft_by: "", items: [item("uplink")], ...over });

/** What the server answers, by "METHOD path" without the query. */
let server: Record<string, (body: unknown, query: URLSearchParams) => unknown> = {};
let calls: { what: string; query: Record<string, string>; body: unknown }[] = [];
const sent = (what: string) => calls.filter((c) => c.what === what);

beforeEach(() => {
  calls = [];
  server = {};
  vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
    const at = new URL(String(url), "http://lumina.test");
    const what = `${init?.method ?? "GET"} ${at.pathname.replace("/api/v1", "")}`;
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : init?.body;
    calls.push({ what, query: Object.fromEntries(at.searchParams), body });
    const said = server[what]?.(body, at.searchParams);
    return new Response(JSON.stringify(said ?? { detail: `Not in the test: ${what}` }), { status: said ? 200 : 404 });
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const setPage = vi.fn();
function show(p: SetupPage, { at = "/skills", projects }: { at?: string; projects?: { key: string; name: string }[] } = {}) {
  setPage.mockReset();
  return render(
    <MemoryRouter initialEntries={[at]}>
      <Routes>
        <Route
          path="/skills"
          element={<SetupView scope={p.project_key ?? "global"} page={p} setPage={setPage} reload={() => undefined} projects={projects} />}
        />
        <Route path="/admin/skills" element={<p>The skills of all projects</p>} />
        <Route path="/admin/projects/:key/skills" element={<p>The skills of another project</p>} />
      </Routes>
    </MemoryRouter>,
  );
}
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const dialog = () => within(screen.getByRole("dialog"));

describe("the words", () => {
  it("turn a typed name into one that the setup accepts", () => {
    expect(nameFor("skill", "  Uplink Sessions! ")).toBe("uplink-sessions");
    expect(nameFor("script", "Decode DLT")).toBe("decode_dlt");
    expect(nameFor("doc", "uplink spec?.md")).toBe("uplink spec-.md");
    // While someone types, a space at the end becomes the start of the next word.
    expect(cleanName("skill", "Uplink ")).toBe("uplink-");
    expect(finalName("skill", "Uplink ")).toBe("uplink");
    expect(finalName("doc", "codes")).toBe("codes.md");
    expect(finalName("doc", "codes.csv")).toBe("codes.csv");
  });

  it("say what is not live yet", () => {
    const gone = item("old", { state: "removed" });
    expect(changesText([uplink, count, gone], 2)).toBe("Changed the skill uplink, added the Python script count and 1 more");
    expect(changesText([item("", { kind: "instructions", state: "new" })], 6)).toBe("Added the instructions");
    expect([uplink, count, gone, item("a"), item("a", { state: "new" })].map((i) => stateTag(i).text)).toEqual([
      "1 thing to fix", "Waits for approval", "Deleted, not live yet", "Live", "Not live yet",
    ]);
  });

  it("leave the header out of a file's text, and know where each list is", () => {
    expect(bodyOf("---\nname: a\n---\n\n1. Look.\n")).toBe("1. Look.\n");
    expect(bodyOf("1. Look.\n---\n")).toBe("1. Look.\n---\n");
    expect(placeOf("global", "doc")).toBe("/admin/skills?show=doc");
    expect(placeOf("SUZ", "skill")).toBe("/admin/projects/SUZ/skills");
  });
});

describe("the lists", () => {
  it("have what is the project's own and what all projects get, with the state of each", () => {
    show(page());
    const rows = screen.getAllByRole("row").slice(1).map((r) => r.textContent);
    expect(rows).toHaveLength(2); // its own uplink takes the place of the one for all
    expect(rows[0]).toMatch(/^uplink.*Only Suzuka.*1 thing to fix/);
    expect(rows[1]).toMatch(/^can-traces.*All projects.*Live/);
    press(/^Python scripts/);
    expect(screen.getAllByRole("row")[1].textContent).toMatch(/^count.*Waits for approval/);
  });

  it("say what waits, and make it live with a note that LUMINA writes", async () => {
    server["POST /agent-setup/SUZ/publish"] = () => calm({ live_number: 2 });
    const fine = item("uplink", { state: "changed" });
    show(page({ items: [fine], contents: { ...page().contents!, problems: [] } }));
    const bar = screen.getByRole("status");
    expect(bar.textContent).toMatch(/^1 change is not live yet\. Changed the skill uplink, by Bench tester/);
    fireEvent.click(within(bar).getByRole("button", { name: "Make live" }));
    fireEvent.click(dialog().getByRole("button", { name: "Make live" }));
    await waitFor(() => expect(setPage).toHaveBeenCalled());
    expect(sent("POST /agent-setup/SUZ/publish")[0].body).toEqual({ note: "Changed the skill uplink" });
    expect(await screen.findByText("Version 2 is live. New investigations use it.")).toBeTruthy();
  });

  it("don't let something go live that needs a fix, and throw changes away only after asking", async () => {
    server["POST /agent-setup/SUZ/draft/discard"] = () => calm();
    show(page());
    press("Make live");
    expect(dialog().getByText("The header needs a description.", { exact: false })).toBeTruthy();
    expect(dialog().getByRole("button", { name: "Make live" })).toHaveProperty("disabled", true);
    fireEvent.click(dialog().getByRole("button", { name: "Not yet" }));
    press("Throw away");
    expect(sent("POST /agent-setup/SUZ/draft/discard")).toHaveLength(0);
    fireEvent.click(dialog().getByRole("button", { name: "Throw away" }));
    expect(await screen.findByText("The changes are thrown away.")).toBeTruthy();
  });

  it("open one that all projects have, for a Project Admin only to read", async () => {
    server["GET /agent-setup/SUZ/file"] = () => ({ path: "x", content: "---\nname: can-traces\n---\nLook at the IDs.", sha256: "a", approval: null });
    show(calm());
    press("can-traces");
    const text = (await dialog().findByDisplayValue("Look at the IDs.")) as HTMLTextAreaElement;
    expect(text.readOnly).toBe(true);
    expect(sent("GET /agent-setup/SUZ/file")[0].query).toMatchObject({ which: "global" });
    expect(dialog().getByText(/Only a LUMINA Admin changes it/)).toBeTruthy();
    expect(dialog().queryByRole("button", { name: "Save" })).toBeNull();
  });

  it("change one of the project's own, and only that", async () => {
    server["GET /agent-setup/SUZ/file"] = () => ({ path: "x", content: "---\nname: uplink\n---\nOne.", sha256: "a", approval: null });
    server["PUT /agent-setup/SUZ/item"] = () => calm();
    show(calm());
    press("uplink");
    fireEvent.change(await dialog().findByDisplayValue("One."), { target: { value: "Two." } });
    fireEvent.click(dialog().getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent("PUT /agent-setup/SUZ/item")).toHaveLength(1));
    expect(sent("PUT /agent-setup/SUZ/item")[0].body).toEqual({ kind: "skill", name: "uplink", live: true, text: "Two." });
    expect(await screen.findByText("uplink is live. New investigations use it like this.")).toBeTruthy();
  });
});

describe("adding something", () => {
  const text = "---\nname: keep-alive-gaps\ndescription: Gaps between keep-alives.\n---\nLook at the times.\n";
  const found = (over: Partial<SetupFound> = {}): SetupFound => ({
    kind: "skill", sure: true, name: "keep-alive-gaps", description: "Gaps between keep-alives.",
    text: "Look at the times.\n", files: { "SKILL.md": text }, args: [], note: "", items: [], ...over,
  });
  const projects = [{ key: "SUZ", name: "Suzuka" }, { key: "TCU", name: "Telematics" }];
  const choose = async (file: File) => {
    fireEvent.change(await waitFor(() => document.querySelector("input[type=file]")!), { target: { files: [file] } });
  };

  it("needs only the file: LUMINA knows what it is, and it is live at once", async () => {
    server["POST /agent-setup/SUZ/recognize"] = () => found();
    server["GET /agent-setup/SUZ"] = () => calm();
    server["PUT /agent-setup/SUZ/item"] = () => calm({ items: [item("uplink"), item("keep-alive-gaps")] });
    show(calm());
    press("Upload skill");
    await choose(new File([text], "SKILL.md"));
    expect(await screen.findByText("This is a skill")).toBeTruthy();
    expect(sent("POST /agent-setup/SUZ/recognize")[0].query).toEqual({ filename: "SKILL.md", hint: "skill" });
    expect(dialog().queryByText("Which projects get it")).toBeNull(); // a Project Admin has no choice
    fireEvent.click(dialog().getByRole("button", { name: "Add" }));
    expect(await screen.findByText("keep-alive-gaps is live for Suzuka. New investigations use it.")).toBeTruthy();
    // The file goes as it was, so that nothing in it is lost.
    expect(sent("PUT /agent-setup/SUZ/item")[0].body).toEqual({
      kind: "skill", name: "keep-alive-gaps", live: true, files: { "SKILL.md": text }, description: "Gaps between keep-alives.",
    });
  });

  it("goes to another project when a LUMINA Admin says so, and shows it there", async () => {
    server["POST /agent-setup/SUZ/recognize"] = () => found();
    server["GET /agent-setup/SUZ"] = () => calm();
    server["GET /agent-setup/TCU"] = () => calm({ project_key: "TCU", items: [item("keep-alive-gaps")] });
    server["PUT /agent-setup/TCU/item"] = () => calm({ project_key: "TCU", items: [item("keep-alive-gaps")] });
    show(calm(), { projects });
    press("Upload skill");
    await choose(new File([text], "SKILL.md"));
    fireEvent.change(await screen.findByLabelText("Project"), { target: { value: "TCU" } });
    expect(await screen.findByText(/There is a skill with this name already/)).toBeTruthy();
    fireEvent.click(dialog().getByRole("button", { name: "Add" }));
    expect(await screen.findByText("The skills of another project")).toBeTruthy();
    expect(setPage).not.toHaveBeenCalled();
  });

  it("asks what a file is when it doesn't say so, and can leave it waiting", async () => {
    server["POST /agent-setup/SUZ/recognize"] = () =>
      found({ sure: false, name: "notes", description: "", text: "Up 1, down 2.\n", files: { "SKILL.md": "Up 1, down 2.\n" } });
    server["GET /agent-setup/SUZ"] = () => page();
    server["PUT /agent-setup/SUZ/item"] = () => page();
    show(page());
    press("Upload skill");
    await choose(new File(["Up 1, down 2.\n"], "notes.md"));
    expect(await screen.findByText("The file doesn't say what it is, so please look")).toBeTruthy();
    const add = dialog().getByRole("button", { name: "Add" });
    expect(add).toHaveProperty("disabled", true); // the agent has to know when to use it
    press("document");
    expect(dialog().getByLabelText("Name")).toHaveProperty("value", "notes.md");
    expect(add).toHaveProperty("disabled", false);
    expect(await dialog().findByText(/The other changes that are not live yet go on waiting/)).toBeTruthy();
    fireEvent.click(dialog().getByRole("checkbox", { name: /Make it live right away/ }));
    fireEvent.click(add);
    await waitFor(() =>
      expect(sent("PUT /agent-setup/SUZ/item")[0]?.body).toEqual({ kind: "doc", name: "notes.md", live: false, text: "Up 1, down 2.\n" }),
    );
    expect(await screen.findByText("notes.md is saved, and not live yet.")).toBeTruthy();
  });

  it("says that a script waits for approval, and why a file can't be used", async () => {
    server["GET /agent-setup/SUZ"] = () => calm();
    server["POST /agent-setup/SUZ/recognize"] = () =>
      found({ kind: "script", name: "decode_dlt", text: "import argparse\n", files: { "decode_dlt.py": "import argparse\n" }, args: [{ name: "file", type: "path", required: true, description: "" }] as never });
    server["PUT /agent-setup/SUZ/item"] = () =>
      calm({ items: [item("decode_dlt", { kind: "script", approval: "pending" })] });
    show(calm(), { at: "/skills?show=script" });
    press("Upload Python script");
    await choose(new File(["import argparse\n"], "decode_dlt.py"));
    expect(await screen.findByText(/The agent can give it: file \(path, needed\)\./)).toBeTruthy();
    fireEvent.click(dialog().getByRole("button", { name: "Add" }));
    expect(await screen.findByText("decode_dlt is added. A LUMINA Admin has to approve it before it runs.")).toBeTruthy();

    delete server["POST /agent-setup/SUZ/recognize"];
    press("Upload Python script");
    await choose(new File([""], "empty.py"));
    expect((await screen.findByRole("alert")).textContent).toMatch(/Not in the test/);
    expect(dialog().getByText("Drop the file here")).toBeTruthy();
  });
});

describe("instructions, versions and files", () => {
  it("shows the instructions of all projects first, and saves only the project's own", async () => {
    server["GET /agent-setup/SUZ/file"] = (_, q) =>
      ({ path: "AGENTS.md", content: q.get("which") === "global" ? "Times are UTC." : "CAN 2 is the body bus.", sha256: "a", approval: null });
    server["PUT /agent-setup/SUZ/item"] = () => calm();
    const instructions = item("", { kind: "instructions", files: ["AGENTS.md"] });
    show(calm({ items: [instructions], global_items: [instructions] }), { at: "/skills?show=instructions" });
    expect(await screen.findByText("Times are UTC.")).toBeTruthy();
    const box = await screen.findByDisplayValue("CAN 2 is the body bus.");
    fireEvent.change(box, { target: { value: "CAN 1 is the body bus." } });
    press("Save");
    expect(await screen.findByText("The instructions are live. New investigations use them.")).toBeTruthy();
    expect(sent("PUT /agent-setup/SUZ/item")[0].body).toEqual({ kind: "instructions", text: "CAN 1 is the body bus.", live: true });
  });

  it("goes back to an earlier version", async () => {
    const [v1] = page().versions;
    server["POST /agent-setup/SUZ/versions/1/live"] = () => calm();
    show(calm({ live_number: 2, versions: [{ ...v1, number: 2 }, { ...v1, live: false }] }), { at: "/skills?show=versions" });
    expect(screen.getAllByRole("button", { name: "Go back to it" })).toHaveLength(1);
    press("Go back to it");
    expect(await screen.findByText("Version 1 is live again. New investigations use it.")).toBeTruthy();
  });

  it("still has every file, to change by hand", async () => {
    server["GET /agent-setup/SUZ/file"] = () => ({ path: "AGENTS.md", content: "# Rules\n", sha256: "a", approval: null });
    server["PUT /agent-setup/SUZ/draft/file"] = () => page();
    show(page(), { at: "/skills?show=files" });
    const box = (await screen.findByLabelText("Contents of AGENTS.md")) as HTMLTextAreaElement;
    await waitFor(() => expect(box.value).toBe("# Rules\n"));
    fireEvent.change(box, { target: { value: "# Rules\n- UTC\n" } });
    press("Save");
    await waitFor(() => expect(setPage).toHaveBeenCalled());
    const [put] = sent("PUT /agent-setup/SUZ/draft/file");
    expect(put.query).toEqual({ path: "AGENTS.md" });
    expect(put.body).toEqual({ content: "# Rules\n- UTC\n" });
  });
});
