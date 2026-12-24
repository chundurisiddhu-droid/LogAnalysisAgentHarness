import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, askApi, type CodeAnswer, type CodeEntry, type CodeQuestion } from "./api";
import { BOX, firstDrawn, firstTicked, layout, linksByRef, logTexts, sentenceParts } from "./codeAnswer";
import { setUserName } from "./identity";
import { CodeAnswerPage } from "./pages/CodeAnswerPage";

const entry = (n: number, name: string, over: Partial<CodeEntry> = {}): CodeEntry => ({
  n,
  ref: `graph:${name}`,
  name,
  full_name: name,
  kind: "function",
  file: "src/Uplink.java",
  line: n * 10,
  lang: "java",
  cited: false,
  signature: "",
  comments: [],
  prints: [],
  calls: 0,
  callers: 0,
  ...over,
});
const print = (text: string) => ({ line: 5, level: "I", text: `Log.i(TAG, "${text}" + x)`, pieces: [text] });
const link = (from: number, to: number, relation = "calls", inferred = false) => ({ from, to, relation, line: 7, inferred });

const answer = (over: Partial<CodeAnswer> = {}): CodeAnswer => ({
  outcome: "answered",
  answer: ["onWake() calls refresh() [1][2]."],
  code: [
    entry(1, "Uplink.onWake()", { cited: true, prints: [print("wake received"), print("check skipped")], calls: 2, callers: 40 }),
    entry(2, "Token.refresh()", { cited: true }),
    entry(3, "Uplink.send()", { prints: [print("sending")] }),
  ],
  links: [link(1, 2), link(1, 3, "calls", true)],
  no_link: [],
  choices: [],
  notes: [],
  searched: [{ words: "wake", hits: 4, all_words: true }],
  found: 250,
  more: false,
  ...over,
});

const question = (over: Partial<CodeQuestion> = {}): CodeQuestion =>
  ({
    id: "q1",
    project: { key: "SUZ", name: "Suzuki" },
    question: "What happens when the car wakes up?",
    status: "done",
    progress: "",
    error: "",
    outcome: "answered",
    answer: answer(),
    asked_by: "Asha",
    asked_via: "ui",
    mine: true,
    model: "Model A",
    graph: "v1",
    created_at: "2026-12-24T10:00:00Z",
    model_calls: 2,
    cost: 0.02,
    cost_missing: false,
    investigation_id: null,
    investigation_title: null,
    investigation_ticket: null,
    files_deleted: false,
    logs: null,
    ...over,
  }) as CodeQuestion;

const logs = {
  status: "done",
  error: "",
  files: [{ path: "/inputs/main.log", lines: 900 }],
  not_searched: ["trace.bin"],
  searched_lines: 900,
  found_lines: 12,
  texts: [{ count: 9 }, { count: 0 }, { count: 3 }],
} as unknown as CodeQuestion["logs"];

function open(q: CodeQuestion) {
  vi.spyOn(askApi, "get").mockResolvedValue(q);
  render(
    <MemoryRouter initialEntries={["/projects/SUZ/ask/q1"]}>
      <Routes>
        <Route path="/projects/:key/ask/:id" element={<CodeAnswerPage />} />
        <Route path="/projects/:key/ask" element={<p>The questions</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  setUserName("Asha");
  vi.spyOn(api, "search").mockResolvedValue({ items: [], total: 0 });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setUserName(null);
});

describe("the drawing of an answer", () => {
  it("puts callers left of what they call, also with a loop, and unlinked boxes last", () => {
    const code = [entry(1, "alone"), entry(2, "b"), entry(3, "a"), entry(4, "c")];
    const l = (from: string, to: string) => ({ from: `graph:${from}`, to: `graph:${to}`, relation: "calls", line: 1, inferred: false });
    const { placed, height } = layout(code, [l("a", "b"), l("b", "c"), l("c", "a")]);
    const x = Object.fromEntries(placed.map((p) => [p.entry.name, p.x]));
    expect(x.b! < x.c! || x.a! < x.b!).toBe(true);
    expect(new Set(placed.map((p) => `${p.x} ${p.y}`)).size).toBe(4);
    expect(Math.max(...placed.map((p) => p.y + BOX.height))).toBeLessThanOrEqual(height);
    const line = layout(code, [l("a", "b"), l("a", "c")]).placed;
    const at = (n: string) => line.find((p) => p.entry.name === n)!;
    expect(at("a").x).toBeLessThan(at("b").x);
    expect(at("a").y).toBeLessThan(at("alone").y);
  });

  it("starts with all code the answer names, up to 30, and numbers the log texts as the search does", () => {
    const many = answer({ code: Array.from({ length: 80 }, (_, i) => entry(i + 1, `f${i}`, { cited: i < 20 })) });
    expect(firstDrawn(many)).toBe(20);
    expect(firstDrawn(answer({ code: many.code.map((c) => ({ ...c, cited: true })) }))).toBe(30);
    expect(firstDrawn(answer())).toBe(3);
    const texts = logTexts(answer());
    expect(texts.map((t) => [t.i, t.text])).toEqual([[0, "wake received"], [1, "check skipped"], [2, "sending"]]);
    expect([...firstTicked(texts, [9, 0, 3])]).toEqual([0]);
    expect([...firstTicked(texts, [0, 0, 3])]).toEqual([2]);
    expect(linksByRef(answer())[0]).toMatchObject({ from: "graph:Uplink.onWake()", to: "graph:Token.refresh()" });
    expect(sentenceParts("a [1][23] b.")).toEqual(["a ", 1, 23, " b."]);
  });
});

describe("the page of an answer", () => {
  it("opens the callers of a box, says what is left, and never repeats a box", async () => {
    const around = vi
      .spyOn(askApi, "around")
      .mockResolvedValue({ code: [entry(0, "Main.loop()")], links: [], left_out: 39 });
    open(question());
    fireEvent.click(await screen.findByRole("button", { name: /^Uplink.onWake\(\), / }));
    fireEvent.click(screen.getByRole("button", { name: "Callers 0 of 40" }));
    expect(await screen.findByText("Added 1. 39 are left: click again.")).toBeTruthy();
    expect(around.mock.calls[0]).toEqual([
      "q1",
      "graph:Uplink.onWake()",
      "callers",
      ["graph:Uplink.onWake()", "graph:Token.refresh()", "graph:Uplink.send()"],
    ]);
    expect(screen.getByRole("button", { name: /^Main.loop\(\), / })).toBeTruthy();
  });

  it("goes from a number in the answer to the code, and says how much is left out", async () => {
    open(question());
    const text = await screen.findByRole("region", { name: "Answer" });
    fireEvent.click(screen.getByRole("tab", { name: /^Code/ }));
    fireEvent.click(within(text).getByRole("button", { name: "2" }));
    expect(document.querySelector(".ans-list li.on")?.textContent).toContain("Token.refresh()");
    expect(screen.getByText(/The look-ups found 250 functions, classes and files.*247 are left out/)).toBeTruthy();
    expect(screen.getByText(/calls Uplink.send\(\) \[3\] in line 7 \(inferred\)/)).toBeTruthy();
  });

  it("shows the filtered log lines of the ticked log texts", async () => {
    const lines = vi.spyOn(askApi, "lines").mockResolvedValue({
      lines: [{ path: "/inputs/main.log", line_no: 41, level: "I", text: "I UPLINK: wake received (CAN)", texts: [0] }],
      total: 9,
    } as Awaited<ReturnType<typeof askApi.lines>>);
    open(question({ investigation_id: "i1", investigation_title: "Upload stops", logs }));
    fireEvent.click(await screen.findByRole("tab", { name: /^Log lines/ }));
    expect(await screen.findByText("I UPLINK: wake received (CAN)")).toBeTruthy();
    expect(lines).toHaveBeenLastCalledWith("q1", [0], 0, 200);
    expect(screen.getByText(/doesn't show that this code didn't run/)).toBeTruthy();
    expect(screen.getByText(/Not searched, because they aren't text: trace.bin/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Download 9 lines" }).getAttribute("href")).toContain("texts=0");
    fireEvent.click(screen.getByRole("checkbox", { name: /sending/ }));
    await waitFor(() => expect(lines).toHaveBeenLastCalledWith("q1", [0, 2], 0, 200));
  });

  it("shows a path that isn't there, choices, and a failure with a way to ask again", async () => {
    open(question({ answer: answer({ outcome: "no_link", no_link: [{ from: 1, to: 3 }] }) }));
    expect(await screen.findByText("No connection found")).toBeTruthy();
    expect(document.querySelector(".ans-gap")?.textContent).toBe(
      "No way from Uplink.onWake() to Uplink.send(), or back, within 10 steps.",
    );
    cleanup();
    open(question({ answer: answer({ outcome: "unclear", answer: [], choices: [{ question: "Who sends?", n: 3 }] }) }));
    expect((await screen.findByRole("link", { name: "Who sends?" })).getAttribute("href")).toBe(
      "/projects/SUZ/ask?q=Who+sends%3F",
    );
    cleanup();
    open(question({ status: "failed", answer: null, error: "The model could not be reached.", mine: false }));
    expect(await screen.findByText(/The model could not be reached/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Ask again" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  });

  it("deletes only after a second click", async () => {
    const remove = vi.spyOn(askApi, "remove").mockResolvedValue(undefined as never);
    open(question());
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(remove).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("The questions")).toBeTruthy();
    expect(remove).toHaveBeenCalledWith("q1");
  });
});
