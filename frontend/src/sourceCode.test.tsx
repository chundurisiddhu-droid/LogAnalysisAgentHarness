import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { graphApi, sourceApi, type GraphPage, type GraphVersion, type SourceCopy, type SourceFound, type SourcePage, type TraceEvent } from "./api";
import { cited, codeBlocks, codeWay, lineIn, type CodeStep } from "./codeWay";
import { CodeGraph } from "./components/CodeGraph";
import { CodeResult, CodeTab } from "./components/CodeTab";
import { SourceCode } from "./pages/admin/project/SourceCode";
import { alwaysOut, flip, fmtLines, folders, openAtFirst, rightsCommand, totals } from "./sourceTree";
import { buildFeed, stepArgs, type ToolStep } from "./trace";

const tree: SourceFound["tree"] = {
  "": [2, 20, 200],
  "vendor/": [9, 900, 4500],
  "vendor/hal/": [4, 400, 2000],
  "vendor/maps/": [3, 300, 1500],
  "vendor/maps/tiles/": [1, 100, 500],
  "audio/": [10, 1000, 5000], // the database keeps no order
};
const found: SourceFound = {
  files: 21, lines: 1920, size: 9700, all_files: 30, statements: 40, on_line: 39, what: "log statements",
  graph_files: 12, graph_files_here: 12, commit: "7c1e0d2aa", commit_day: "2026-12-19", graph_commit: "7c1e0d2aa",
  same_commit: true, fits: true, hint: "", tree, left: { not_text: 7, key: 1, certificate: 1 },
  left_names: [["vendor/maps/a.jks", "key", 10]],
};
const copy = (over: Partial<SourceCopy> = {}, more: Partial<SourceFound> = {}): SourceCopy => ({
  id: "c1", status: "ready", folder: "/data/src/ivi", left_out: [], fits: more.fits ?? true, progress: {}, error_kind: "",
  error: "", reason: "", asked_by: "Sam", created_at: "2026-12-29T10:00:00Z", copied_at: "2026-12-29T10:01:00Z",
  found: { ...found, ...more }, ...over,
});
const graph = {
  id: "v12", number: 12, status: "live" as const, code_date: "2026-12-19", software_version: "24.50.1",
  built_at_commit: "7c1e0d2aa", graphify_version: "", live_at: null, deleted_at: null, label: "v12",
};
const page = (over: Partial<SourcePage> = {}): SourcePage => ({
  on: false, can_change: true, folder: "", left_out: [], changed_by: "", changed_at: null, graph, used: null,
  check: null, copies: [], runs_as: "lumina", ...over,
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("the ticks of the folders", () => {
  const seen = (out: string[]) => Object.fromEntries(folders(tree, out).map((f) => [f.path, f.seen]));

  it("say how much of a folder the agent sees", () => {
    expect(seen([])).toEqual({ "audio/": 10, "vendor/": 9 });
    expect(seen(["vendor/maps/"])).toEqual({ "audio/": 10, "vendor/": 6 });
    expect(seen(["vendor/"])["vendor/"]).toBe(0);
    expect(folders(tree, ["vendor/"])[1].folders[0].seen).toBe(0);
  });

  it("take a folder out with all in it, and bring it back", () => {
    expect(flip(tree, ["vendor/hal/"], "vendor/")).toEqual([]); // partly ticked becomes ticked
    expect(flip(tree, [], "vendor/")).toEqual(["vendor/"]);
    expect(flip(tree, ["vendor/"], "vendor/")).toEqual([]);
  });

  it("bring back only the folder that was ticked, not the ones next to it", () => {
    expect(flip(tree, ["vendor/"], "vendor/hal/")).toEqual(["vendor/maps/"]);
    expect(flip(tree, ["vendor/"], "vendor/maps/tiles/")).toEqual(["vendor/hal/"]);
  });

  it("keep a folder on the list that is not there now", () => {
    expect(flip(tree, ["old/"], "audio/")).toEqual(["audio/", "old/"]);
  });

  it("add up what is left", () => {
    expect(totals(found, [], ["vendor/"])).toEqual({ files: 12, lines: 1020, bytes: 5200, outFiles: 9, outFolders: 1 });
    expect(totals(found, ["audio/"], []).bytes).toBe(14700);
    expect(openAtFirst(tree, ["vendor/maps/tiles/"]).sort()).toEqual(["vendor/", "vendor/maps/"]);
    expect(openAtFirst({ "src/": [3, 3, 3], "src/a/": [1, 1, 1], "src/b/": [2, 2, 2] }, [])).toEqual(["src/"]);
  });

  it("come with words", () => {
    expect([812, 43_120, 999_900, 3_204_000].map(fmtLines)).toEqual(["812", "43,000", "1.0 million", "3.2 million"]);
    expect(alwaysOut({ not_text: 1, key: 2, certificate: 3, too_big: 1, no_right: 4 })).toBe(
      "1 file that is not text, 5 keys and certificates, 1 file over 2 MB, 4 that LUMINA has no right to read",
    );
    expect(rightsCommand("/data/my src/ivi", "lumina")).toBe(
      "sudo setfacl -m u:lumina:x /data '/data/my src'\n" +
        "sudo setfacl -R -m u:lumina:rX,d:u:lumina:rX '/data/my src/ivi'",
    );
    expect(rightsCommand("/src", "lumina").split("\n")).toHaveLength(1);
  });
});

describe("the tab Source code", () => {
  const changed = vi.fn();
  const show = () =>
    render(
      <MemoryRouter>
        <SourceCode projectKey="IVI" name="Infotainment" onChanged={changed} />
      </MemoryRouter>,
    );
  const given = (p: SourcePage) => vi.spyOn(sourceApi, "page").mockResolvedValue(p);
  const right = () => within(screen.getByRole("region", { name: "What LUMINA found" }));
  beforeEach(() => changed.mockClear());

  it("is off at first, checks a folder and turns on without the unticked folders", async () => {
    given(page());
    const check = vi.spyOn(sourceApi, "check").mockResolvedValue(page({ folder: "/data/src/ivi", check: copy() }));
    const on = vi
      .spyOn(sourceApi, "turnOn")
      .mockResolvedValue(page({ on: true, folder: "/data/src/ivi", left_out: ["vendor/"], used: copy({ status: "used" }) }));
    show();
    expect(await screen.findByText("Source code is off")).toBeTruthy();
    expect(screen.queryByLabelText(/Folder with the source code/)).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: /The code graph and the source code/ }));
    expect(screen.queryByRole("button", { name: "Turn on" })).toBeNull();
    fireEvent.change(screen.getByLabelText(/Folder with the source code/), { target: { value: "/data/src/ivi/" } });
    fireEvent.click(screen.getByRole("button", { name: "Check the folder" }));
    expect(await screen.findByText("Same code as graph v12")).toBeTruthy();
    expect(check).toHaveBeenCalledWith("IVI", "/data/src/ivi");
    expect(right().getByText(/39 of the 40 log statements in the graph are on their line here/)).toBeTruthy();
    fireEvent.click(right().getByRole("checkbox", { name: "vendor/" }));
    expect(right().queryByText("The change is not saved yet.")).toBeNull(); // nothing to save: it isn't on
    fireEvent.click(screen.getByRole("button", { name: "Turn on" }));
    expect(await screen.findByText("Source code is on")).toBeTruthy();
    expect(on).toHaveBeenCalledWith("IVI", "c1", ["vendor/"], "");
    expect(changed).toHaveBeenCalled();
  });

  it("says what is wrong with the folder, and how LUMINA gets the right to read it", async () => {
    given(page());
    const check = vi.spyOn(sourceApi, "check").mockRejectedValueOnce(new Error("Write the whole path. It starts with /"));
    show();
    fireEvent.click(await screen.findByRole("radio", { name: /The code graph and the source code/ }));
    fireEvent.click(screen.getByRole("button", { name: "Check the folder" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Write the whole path");
    const failed = { status: "failed", fits: null, found: null } as const;
    check.mockResolvedValueOnce(
      page({ folder: "/data/src/ivi", check: copy({ ...failed, error_kind: "rights", error: "No right" }) }),
    );
    fireEvent.change(screen.getByLabelText(/Folder with the source code/), { target: { value: "/data/src/ivi" } });
    fireEvent.click(screen.getByRole("button", { name: "Check the folder" }));
    expect(await right().findByText("LUMINA can't read this folder")).toBeTruthy();
    expect(right().getByText(/setfacl -R -m u:lumina:rX,d:u:lumina:rX \/data\/src\/ivi/)).toBeTruthy();
  });

  it("asks for a reason when the folder has other code than the graph", async () => {
    const other = copy({}, { fits: false, same_commit: false, commit: "9e02b4a11", commit_day: "2026-12-28", on_line: 11 });
    given(page({ folder: "/data/src/ivi", check: other }));
    const on = vi
      .spyOn(sourceApi, "turnOn")
      .mockResolvedValue(page({ on: true, folder: "/data/src/ivi", used: { ...other, status: "used", reason: "Same branch" } }));
    show();
    expect(await screen.findByText("The folder has other code than the graph")).toBeTruthy();
    expect(right().getByText("9e02b4a")).toBeTruthy();
    expect(right().getByText(/git -C \/data\/src\/ivi checkout 7c1e0d2aa/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Turn on" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Turn on anyway…" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Turn on anyway" })).toHaveProperty("disabled", true);
    fireEvent.change(dialog.getByRole("textbox"), { target: { value: " Same branch " } });
    fireEvent.click(dialog.getByRole("button", { name: "Turn on anyway" }));
    expect(await screen.findByText("Other code than graph v12")).toBeTruthy();
    expect(on).toHaveBeenCalledWith("IVI", "c1", [], "Same branch");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(right().getByText("Reason: Same branch")).toBeTruthy();
  });

  it("offers the folder that fits better", async () => {
    given(page({ folder: "/data/src", check: copy({ folder: "/data/src" }, { fits: false, graph_files_here: 0, hint: "/data/src/ivi" }) }));
    const check = vi.spyOn(sourceApi, "check").mockResolvedValue(page({ check: copy({ status: "checking", found: null }) }));
    show();
    expect(await screen.findByText("None of the 12 files in graph v12 are in this folder.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Check this one" }));
    await waitFor(() => expect(check).toHaveBeenCalledWith("IVI", "/data/src/ivi"));
    expect(await screen.findByText("LUMINA looks at the folder")).toBeTruthy();
  });

  it("saves other ticks while it is on, or takes them back", async () => {
    const on = page({ on: true, folder: "/data/src/ivi", used: copy({ status: "used" }) });
    given(on);
    const save = vi.spyOn(sourceApi, "setFolders").mockResolvedValue({ ...on, left_out: ["audio/"] });
    show();
    fireEvent.click(await screen.findByRole("checkbox", { name: "audio/" }));
    expect(screen.getByText("The change is not saved yet.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(screen.queryByText("The change is not saved yet.")).toBeNull();
    fireEvent.click(screen.getByRole("checkbox", { name: "audio/" }));
    fireEvent.click(screen.getByRole("button", { name: "Save the folders" }));
    expect(await screen.findByText("Saved. It counts from the agent's next step on.")).toBeTruthy();
    expect(save).toHaveBeenCalledWith("IVI", ["audio/"]);
    expect(screen.queryByText("The change is not saved yet.")).toBeNull();
  });

  it("turns off after a question, and can delete the copies", async () => {
    given(page({ on: true, folder: "/data/src/ivi", used: copy({ status: "used" }), copies: [[12, 2 ** 20], [11, 2 ** 20]] }));
    const off = vi.spyOn(sourceApi, "turnOff").mockResolvedValue(page({ folder: "/data/src/ivi" }));
    show();
    fireEvent.click(await screen.findByRole("radio", { name: /Only the code graph/ }));
    fireEvent.click(screen.getByRole("button", { name: "Turn off…" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("checkbox", { name: /v11 and v12, 2\.0 MB/ }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Turn off" }));
    expect(await screen.findByText("Off. LUMINA deleted its copies.")).toBeTruthy();
    expect(off).toHaveBeenCalledWith("IVI", true);
    expect(screen.getByText("Source code is off")).toBeTruthy();
  });

  it("needs a code graph first", async () => {
    given(page({ graph: null }));
    show();
    fireEvent.click(await screen.findByRole("radio", { name: /The code graph and the source code/ }));
    expect(screen.getByText(/Infotainment needs a code graph first/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Check the folder" })).toBeNull();
  });
});

describe("the code graph page", () => {
  const version = (number: number, over: Partial<GraphVersion> = {}): GraphVersion => ({
    ...graph, id: `v${number}`, number, status: "retired", filename: "graph.json", upload_size: 1, received: 1,
    json_size: 1, sha256: "", notes: "", make_live_if_pass: false, uploaded_by: "Ana", uploaded_role: "graph_manager",
    created_at: "2026-12-28T03:00:00Z", checked_at: null, result: "pass", checks: [], stats: {}, diff: null,
    progress: {}, error: "", override_reason: "", live_by: "", retired_at: null, deleted_by: "", investigations: 0, ...over,
  });
  const v13 = version(13, {
    status: "checked", result: "warn", source_state: "waits",
    checks: [{ area: "Source code", name: "Same code as the graph", result: "warn", detail: "Only 6 of the 9" }],
  });
  const graphs = (role: "lumina_admin" | "graph_manager", on = true): GraphPage => ({
    project_key: "IVI", project_name: "Infotainment", signed_in_as: null, shared_ids: [], source_on: on, updates: null,
    access: { role, actor: "Ana", project_key: "IVI", expires_at: "", can_delete: true, can_override: true, by_password: true },
    versions: [v13, version(12, { status: "live", source_state: "yes" })],
  });
  const show = (p: GraphPage) => render(<CodeGraph page={p} reload={() => undefined} />);

  it("has a column for the source code, only while it is on", () => {
    show(graphs("lumina_admin"));
    expect(screen.getByRole("columnheader", { name: "Source code" })).toBeTruthy();
    expect(screen.getByText("Doesn't fit")).toBeTruthy();
    cleanup();
    show(graphs("lumina_admin", false));
    expect(screen.queryByRole("columnheader", { name: "Source code" })).toBeNull();
  });

  it("asks what the agent should get when the source code doesn't fit", async () => {
    const live = vi.spyOn(graphApi, "makeLive").mockResolvedValue(v13);
    show(graphs("lumina_admin"));
    fireEvent.click(screen.getByRole("button", { name: "v13" }));
    fireEvent.click(screen.getByRole("button", { name: "Make live…" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.queryByText(/have read the warnings/)).toBeNull(); // the choice is the answer
    fireEvent.click(dialog.getByRole("radio", { name: /The source code too, although it doesn't fit/ }));
    fireEvent.click(dialog.getByRole("button", { name: "Make live" }));
    await waitFor(() => expect(live).toHaveBeenCalledWith("IVI", "v13", true, "", undefined, "with"));
  });

  it("lets a Graph Manager take the source code again, but not choose code that doesn't fit", async () => {
    const take = vi.spyOn(graphApi, "takeSource").mockResolvedValue(v13);
    show(graphs("graph_manager"));
    fireEvent.click(screen.getByRole("button", { name: "v13" }));
    fireEvent.click(screen.getByRole("button", { name: "Take the source code again" }));
    await waitFor(() => expect(take).toHaveBeenCalledWith("IVI", "v13"));
    fireEvent.click(screen.getByRole("button", { name: "Make live…" }));
    const choice = within(screen.getByRole("dialog")).getByRole("radio", { name: /although it doesn't fit/ });
    expect(choice).toHaveProperty("disabled", true);
  });
});

const CTRL = "audio/CallAudioController.java", ROUTER = "audio/SpeakerRouter.java";
const place = (id: string, name: string, at: string) => ({ id, name, place: at });
const located: CodeStep = {
  n: 2, what: "located", by: "line", text: "I CallAudio: Music gets its sound back", ids: ["end"],
  places: [place("end", "CallAudioController.onCallEnded()", "CallAudioController.java:212")],
};
const followed: CodeStep = {
  n: 3, what: "followed", start: "CallAudioController.onCallEnded()", direction: "out", ids: ["to", "idle", "mute"],
  places: [place("to", "SpeakerRouter.switchTo()", "SpeakerRouter.java:101")],
};
const read = (n: number, path: string, first: number, last: number, name = "", node = ""): CodeStep => ({
  n, what: "read", path, first, last, name, node,
});
const search: ToolStep = {
  n: 1, name: "log_search", args: {}, at: "",
  result: { preview: "/inputs/logs/main.log:\n  18869: 10:42 I X: a\n  18871: 10:42 I CallAudio: Music gets its sound back" },
};

describe("how the agent came to the code", () => {
  it("goes from the log line to the few functions that were read", () => {
    const way = codeWay(
      [
        located, followed,
        read(4, CTRL, 204, 213, "CallAudioController.onCallEnded()", "end"),
        read(5, ROUTER, 117, 123, "SpeakerRouter.awaitIdle()", "idle"),
        read(6, CTRL, 204, 213, "CallAudioController.onCallEnded()", "end"), // a sub-agent looks again
      ],
      [search],
    );
    expect(way.read).toBe(17);
    expect(way.steps.map((s) => s.title)).toEqual([
      "From the log", "Code graph: who prints this line?", "Code graph: what does it call?", "Source code: only these places",
    ]);
    expect(way.steps[0].lines[0]).toEqual({
      text: "main.log:18871", title: "/inputs/logs/main.log:18871", log: "/inputs/logs/main.log:18871",
    });
    expect(way.steps[1].lines.map((l) => l.text)).toEqual(["onCallEnded()", "CallAudioController.java:212"]);
    expect(way.steps[2].lines.map((l) => l.text)).toEqual(["awaitIdle()"]);
    expect(way.steps[2].text).toBe("3 places are close to it. The agent read this one.");
    expect(way.steps[3].lines.map((l) => l.text)).toEqual(["CallAudioController.java:204-213", "SpeakerRouter.java:117-123"]);
    expect(way.steps[3].text).toBe("The agent opened 2 functions, not the whole code.");
  });

  it("leaves out look-ups that led nowhere, and names a search that led there", () => {
    const hits: CodeStep = { n: 3, what: "searched", pattern: "TIMEOUT_MS\\s*=", inside: "audio/", hits: 1, files: 1, searched: 40 };
    const way = codeWay([located, hits, read(4, ROUTER, 20, 40), read(5, ROUTER, 25, 30)]);
    expect(way.steps.map((s) => s.title)).toEqual(["Search in audio/", "Source code: only these places"]);
    expect(way.read).toBe(21);
    expect(way.steps[1].lines).toHaveLength(1); // lines 25-30 are part of the first place
    expect(codeWay([located, followed])).toEqual({ read: 0, steps: [] });
  });

  it("finds the line in the log only when a tool showed it before", () => {
    expect(lineIn([search], 1, "Music gets its sound back")).toBe("");
    expect(lineIn([search], 2, "short")).toBe("");
    expect(lineIn([{ ...search, name: "code_search" }], 2, "Music gets its sound back")).toBe("");
  });

  const at = (id: number, kind: string, data: Record<string, unknown>, turn = 1) =>
    ({ id, kind, data, turn_id: turn, created_at: "2026-12-29T10:00:00Z" }) as unknown as TraceEvent;
  const events = [
    at(1, "turn_queued", { number: 1 }),
    at(2, "turn_started", { number: 1, model: "A" }),
    at(3, "source", { graph: 12, fits: true, lines: 3_200_000 }),
    at(4, "tool_call", { n: 4, name: "code_read", args: { where: "graph:audio_ctrl.onCallEnded" } }),
    at(5, "code", { ...read(4, CTRL, 204, 213, "CallAudioController.onCallEnded()", "end") }),
  ];

  it("is in the feed, with what the source code is", () => {
    const feed = buildFeed(events);
    expect(feed.sourceAtStart).toBe(true);
    const rows = feed.items.flatMap((i) => (i.type === "activity" ? i.rows : []));
    expect(rows).toHaveLength(1); // nothing to say about it: the start says so
    const row = rows[0];
    expect(row.kind === "tool" && stepArgs(row.step)).toBe(`${CTRL}, CallAudioController.onCallEnded()`);
    const off = buildFeed([
      ...events,
      at(6, "turn_finished", { number: 1, status: "done" }),
      at(7, "turn_queued", { number: 2 }, 2),
      at(8, "turn_started", { number: 2, model: "A" }, 2),
      at(9, "source", { off: "A LUMINA Admin decided so" }, 2),
    ]);
    expect(off.source?.off).toBeTruthy();
    expect(JSON.stringify(off.items)).toContain("The agent has no source code any more. A LUMINA Admin decided so.");
  });

  it("is not there in investigations from before", () => {
    const feed = buildFeed([events[0], events[1], at(3, "model_call", { model: "A" })]);
    expect([feed.source, feed.sourceAtStart, feed.code]).toEqual([null, false, []]);
  });

  it("shows in the tab Code, with the gap and the way to it in the report", () => {
    const gaps = [{ id: "G1", statement: "The wait can give up.", label: "confirmed" as const, refs: [] }];
    const { container } = render(<CodeTab id="i1" feed={buildFeed(events)} report={{ version: 2, gaps } as never} />);
    expect(container.textContent).toContain("10 lines read of 3.2 million");
    expect(screen.getByText("The wait can give up.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "See it in the report" }).getAttribute("href")).toBe(
      "/investigations/i1/report/2#s-implementation_gap",
    );
  });
});

describe("lines of code under a step", () => {
  const text = `[tool result #6]\nSource code of graph v12\nfunction onCallEnded()\ncode:${CTRL}:\n  208: \n  209: boolean ready = x;\nNOT ALL: more`;

  it("have their numbers, and those that the report cites are marked", () => {
    expect(codeBlocks(text).map((b) => [b.path, b.rows.length, b.text])).toEqual([
      ["", 0, "Source code of graph v12\nfunction onCallEnded()"], [CTRL, 2, ""], ["", 0, "NOT ALL: more"],
    ]);
    expect(cited([`code:${CTRL}:209-211`], CTRL, 210)).toBe(true);
    expect(cited([`code:${CTRL}:209`], ROUTER, 209)).toBe(false);
    const { container } = render(<CodeResult text={text} refs={[`code:${CTRL}:209`]} />);
    expect(container.querySelectorAll(".src-code > div")).toHaveLength(2);
    expect(container.querySelector(".hit")?.textContent).toBe("209boolean ready = x;");
  });
});
