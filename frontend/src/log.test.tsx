import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, logApi, type Investigation, type LogPart, type Report } from "./api";
import { Md } from "./components/Md";
import { ReportFrame } from "./components/ReportFrame";
import { setUserName } from "./identity";
import { askPage, logPage, parseCitation, parsePlace, splitCitations } from "./logPlace";
import { LogPage } from "./pages/LogPage";
import { ReportPage } from "./pages/ReportPage";
import { inFrame, readClick, withLogLinks } from "./reportLinks";

beforeEach(() => setUserName("Asha Rao"));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

const cited = (text: string) =>
  splitCitations(text)
    .filter((p) => p.place)
    .map((p) => [p.text, p.place!.path, p.place!.first, p.place!.last]);

describe("A citation", () => {
  it("is one or more lines of an input file", () => {
    expect(parseCitation("/inputs/a b/app.log:12-14")).toEqual({ path: "/inputs/a b/app.log", first: 12, last: 14 });
    expect(parseCitation("/inputs/tombstone_10:14.txt:5")).toEqual({ path: "/inputs/tombstone_10:14.txt", first: 5, last: 5 });
    for (const other of ["#12", "graph:abc", "/inputs/app.log", "/notes/findings.md:3", "/inputs/app.log:0", ""]) {
      expect(parseCitation(other), other).toBeNull();
    }
    // The log view also opens a whole file, and notes.
    expect(parsePlace("/inputs/app.log")).toEqual({ path: "/inputs/app.log", first: 0, last: 0 });
  });

  it("is found in a sentence, without what follows it", () => {
    const text = "It stops at /inputs/up/app.log:303. See (/inputs/up/app.log:10-12), and /inputs/ticket.md.";
    expect(cited(text)).toEqual([
      ["/inputs/up/app.log:303", "/inputs/up/app.log", 303, 303],
      ["/inputs/up/app.log:10-12", "/inputs/up/app.log", 10, 12],
    ]);
    expect(
      splitCitations(text)
        .map((p) => p.text)
        .join(""),
    ).toBe(text);
    const only = (sentence: string) => cited(sentence).map((c) => c[0]);
    expect(only("/inputs/tombstone_10:14.txt:5 crashed")).toEqual(["/inputs/tombstone_10:14.txt:5"]);
    expect(only("About /inputs/up/app.log:10-12: why?")).toEqual(["/inputs/up/app.log:10-12"]);
    expect(only("/inputs/up/app.log:303:12-10 08:00:00 E")).toEqual(["/inputs/up/app.log:303"]);
    expect(only('["/inputs/kmsg:7","/inputs/up/app.log:8"]')).toEqual(["/inputs/kmsg:7", "/inputs/up/app.log:8"]);
  });

  it("is also a line number below the name of its file, as the tools print log lines", () => {
    const text = "2 matching lines\n/inputs/app.log:\n  302- before\n  303: E token expired\n--\n  410: E again\nEnd\n  9: not a line";
    expect(cited(text)).toEqual([
      ["302", "/inputs/app.log", 302, 302],
      ["303", "/inputs/app.log", 303, 303],
      ["410", "/inputs/app.log", 410, 410],
    ]);
    expect(
      splitCitations(text)
        .map((p) => p.text)
        .join(""),
    ).toBe(text);
  });

  it("has an address that people can read, whatever is in the file name", () => {
    expect(logPage("i1", "/inputs/up/app.log:303")).toBe("/investigations/i1/log?at=/inputs/up/app.log:303");
    const odd = "/inputs/a&b #1+2?.log:3";
    const at = new URL(logPage("i1", odd), "http://x").searchParams.get("at");
    expect(at).toBe(odd);
    expect(askPage("i1", { path: "/inputs/app.log", first: 3, last: 4 })).toBe(
      "/investigations/i1?ask=/inputs/app.log:3-4",
    );
  });

  it("opens the log from chat and notes, also inside code, and stays text without an investigation", () => {
    const text = "Stops at **/inputs/app.log:3**, `/inputs/my logs/app.log:4`\n\n```\n/inputs/app.log:\n  5: E\n```";
    const { container, rerender } = render(<Md text={text} log="i1" />);
    const links = () => [...container.querySelectorAll("a")];
    expect(links().map((a) => [a.textContent, new URL(a.href).searchParams.get("at")])).toEqual([
      ["/inputs/app.log:3", "/inputs/app.log:3"],
      ["/inputs/my logs/app.log:4", "/inputs/my logs/app.log:4"],
      ["5", "/inputs/app.log:5"],
    ]);
    expect(links()[0].target).toBe("_blank");
    rerender(<Md text={text} />);
    expect(links()).toHaveLength(0);
  });
});

describe("A report with links to the log", () => {
  const links = { page: "http://localhost:3000/investigations/i1/log?at=", gone: false };
  const own =
    `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" ` +
    `content="default-src 'none'; style-src 'unsafe-inline'"><title>r</title></head><body></body></html>`;

  it("may run only LUMINA's script when it has none of its own", () => {
    const page = withLogLinks(own, false, links);
    const once = /<script nonce="([0-9a-f]{32})">/.exec(page)![1];
    expect(page).toContain(`style-src 'unsafe-inline'; script-src 'nonce-${once}'">`);
    expect(page.indexOf("Content-Security-Policy")).toBeLessThan(page.indexOf("<script"));
    expect(page.match(/<script/g)).toHaveLength(1);
    expect(withLogLinks(own, false, links)).not.toContain(once);
    // A page without a policy gets one.
    const bare = withLogLinks("<html><head><title>r</title></head><body></body></html>", false, links);
    expect(bare).toMatch(/content="default-src 'none';[^"]*script-src 'nonce-/);
    expect(bare.match(/<script/g)).toHaveLength(1);
  });

  it("keeps the policy of a template that has scripts", () => {
    const html = own.replace("style-src", "script-src 'unsafe-inline'; style-src");
    const page = withLogLinks(html, true, links);
    expect(page).toContain("content=\"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'\"");
    expect(page).not.toContain("nonce");
  });

  it("can't be left by what is in the settings", () => {
    const page = withLogLinks(own, true, { ...links, page: "http://x/</script><b>" });
    expect(page.match(/<\/script>/g)).toHaveLength(1);
  });

  it("is never shown as a part of LUMINA", () => {
    const { container } = render(<ReportFrame title="r" html={own} scripts={false} logPage={links.page} />);
    const frame = container.querySelector("iframe")!;
    expect(frame.getAttribute("sandbox")).toMatch(/allow-scripts/);
    expect(frame.getAttribute("sandbox")).not.toMatch(/allow-same-origin/);
  });

  it("is believed only when it names a line of an input file", () => {
    expect(readClick({ lumina: "log", ref: "/inputs/app.log:3", here: true })).toEqual({
      place: { path: "/inputs/app.log", first: 3, last: 3 },
      here: true,
    });
    for (const bad of [null, "log", {}, { lumina: "log" }, { lumina: "log", ref: "https://x" }, { ref: "/inputs/a:1" }]) {
      expect(readClick(bad)).toBeNull();
    }
  });
});

describe("The script in a report", () => {
  const ref = "/inputs/up/app.log";
  const body = `
    <p>Stops at ${ref}:303: why? <a id="cite" href="#ev-1" data-ref="${ref}:303">app.log:303</a></p>
    <svg><a id="drawn" href="#ev-2"><text>event</text></a></svg>
    <a id="node" href="#ev-3" data-ref="graph:n1">node</a>
    <details id="ev-1" data-ref="${ref}:303"><summary>[1] ${ref}:303</summary>
      <table><tr><td class="ln">303</td><td id="line">token expired</td></tr></table></details>
    <details id="ev-2"><summary>[2] ${ref}:310-312</summary>
      <table><tr><td class="ln">310</td><td>a</td></tr><tr><td class="ln">311</td><td id="old">b</td></tr></table></details>
    <details id="ev-3" data-ref="graph:n1"><summary>[3] node</summary></details>
    <div><span class="ln">311</span><b id="again"> b</b></div>
    <div><span class="ln">311</span><b id="other">another line 311</b></div>`;

  function run(gone: boolean) {
    document.body.innerHTML = body;
    const sent: unknown[] = [];
    vi.spyOn(window, "postMessage").mockImplementation(((data: unknown) => void sent.push(data)) as never);
    inFrame({ page: "http://localhost:3000/investigations/i1/log?at=", gone });
    return { sent, $: (id: string) => document.getElementById(id)! };
  }
  afterEach(() => {
    document.body.innerHTML = "";
    document.head.innerHTML = "";
  });

  it("sends the cited line, from links, drawings, sentences and the lines themselves", () => {
    const { sent, $ } = run(false);
    expect($("cite").getAttribute("href")).toBe(
      `http://localhost:3000/investigations/i1/log?at=${encodeURIComponent(`${ref}:303`)}`,
    );
    expect(fireEvent.click($("cite"))).toBe(false); // it doesn't also jump
    fireEvent.click($("drawn").firstElementChild!);
    fireEvent.click(document.querySelector('p a[target="_blank"]:not(#cite)')!);
    fireEvent.click($("line"));
    fireEvent.click($("old")); // a report from before 0.11.0: no data-ref
    fireEvent.click($("again")); // the same line, shown again by a template
    expect(sent).toEqual(
      ["303", "310-312", "303", "303", "311", "311"].map((n) => ({ lumina: "log", ref: `${ref}:${n}`, here: true })),
    );
    expect(screen.getAllByText("Open in the log")).toHaveLength(2);
  });

  it("leaves alone what isn't a log line, a new tab, and text that someone marks", () => {
    const { sent, $ } = run(false);
    expect($("node").getAttribute("href")).toBe("#ev-3");
    expect(fireEvent.click($("node"))).toBe(true);
    expect(fireEvent.click($("cite"), { ctrlKey: true })).toBe(true);
    fireEvent.click($("other"));
    getSelection()!.selectAllChildren($("line"));
    fireEvent.click($("line"));
    getSelection()!.removeAllRanges();
    expect(sent).toEqual([]);
  });

  it("goes to the copy in the report when the log files are deleted", () => {
    const { sent, $ } = run(true);
    expect($("cite").getAttribute("href")).toBe("#ev-1");
    expect(fireEvent.click($("cite"))).toBe(true);
    expect(sent).toEqual([{ lumina: "log", ref: `${ref}:303`, here: false }]);
    fireEvent.click($("line"));
    fireEvent.click($("again"));
    expect(sent).toHaveLength(1);
    expect(screen.queryByText("Open in the log")).toBeNull();
  });
});

/** A made-up log of any length: line n says "line n". */
function madeUp(total: number) {
  return vi.spyOn(logApi, "lines").mockImplementation(async (_, path, first, count): Promise<LogPart> => {
    const n = Math.max(0, Math.min(count, total - first + 1));
    return {
      path,
      size: total * 10,
      total,
      first,
      lines: Array.from({ length: n }, (_, i) => ({
        text: `line ${first + i}`,
        level: first + i === 303 ? "E" : "I",
        cut: false,
      })),
      starts: "12-10 08:00:00.000",
      ends: "12-10 09:00:00.000",
    };
  });
}

const marked = () => [...document.querySelectorAll(".lv-l.on .lv-n")].map((e) => Number(e.textContent));
const lineNo = (n: number) => screen.getByRole("button", { name: `Line ${n}` });

describe("The log view", () => {
  const show = (at = "/inputs/app.log:5303") => {
    vi.spyOn(api, "investigation").mockResolvedValue({ title: "Upload stops", ticket_key: "PHO-7" } as Investigation);
    return render(
      <MemoryRouter initialEntries={[logPage("i1", at)]}>
        <Routes>
          <Route path="investigations/:id/log" element={<LogPage />} />
        </Routes>
      </MemoryRouter>,
    );
  };
  const find = (text: string) => {
    fireEvent.change(screen.getByLabelText("Find in this log"), { target: { value: text } });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
  };
  const go = (where: string) => {
    fireEvent.change(screen.getByLabelText("Go to a line or a time"), { target: { value: where } });
    fireEvent.click(screen.getByRole("button", { name: "Go" }));
  };

  it("opens at the cited line and loads only what is near it", async () => {
    const load = madeUp(2_000_000);
    show("/inputs/app.log:1234567-1234569");
    await screen.findByText("line 1234567");
    expect(marked()).toEqual([1234567, 1234568, 1234569]);
    expect(screen.getByText(/2,000,000 lines/)).toBeTruthy();
    expect(document.title).toBe("app.log:1234567-1234569 · PHO-7");
    await waitFor(() => expect(load.mock.calls.length).toBeLessThan(5));
    expect(document.querySelectorAll(".lv-l").length).toBeLessThan(200);
  });

  it("marks lines, links to them and asks about them", async () => {
    madeUp(10_000);
    const copy = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { clipboard: { writeText: copy } }));
    show();
    await screen.findByText("line 5303");
    fireEvent.click(lineNo(5300));
    fireEvent.click(lineNo(5302), { shiftKey: true });
    expect(marked()).toEqual([5300, 5301, 5302]);
    expect(screen.getByRole("link", { name: "Ask about these lines" }).getAttribute("href")).toBe(
      "/investigations/i1?ask=/inputs/app.log:5300-5302",
    );
    fireEvent.click(screen.getByRole("button", { name: "Copy link" }));
    expect(await screen.findByText("Link copied")).toBeTruthy();
    expect(copy).toHaveBeenCalledWith(`${location.origin}/investigations/i1/log?at=/inputs/app.log:5300-5302`);
    fireEvent.click(screen.getByRole("button", { name: "Back to 5303" }));
    expect(marked()).toEqual([5303]);
    vi.unstubAllGlobals();
  });

  it("finds text after the cited line, then from the start again", async () => {
    madeUp(10_000);
    const ask = vi
      .spyOn(logApi, "find")
      .mockResolvedValue({ lines: [40, 5310, 5400], skipped: 0, total: 3, more: false });
    show();
    await screen.findByText("line 5303");
    find("retry");
    await waitFor(() => expect(marked()).toEqual([5310]));
    expect(ask).toHaveBeenCalledWith("i1", "/inputs/app.log", "retry", 5303);
    expect(screen.getByText("2 of 3")).toBeTruthy();
    find("retry");
    expect(marked()).toEqual([5400]);
    find("retry");
    await waitFor(() => expect(marked()).toEqual([40]));
    ask.mockResolvedValue({ lines: [], skipped: 0, total: 0, more: false });
    find("nowhere");
    expect(await screen.findByText("Not found")).toBeTruthy();
    expect(marked()).toEqual([40]);
  });

  it("goes to a line and to a time, and says when there is none", async () => {
    madeUp(10_000);
    const time = vi.spyOn(logApi, "time").mockResolvedValue({ line: 77 });
    show();
    await screen.findByText("line 5303");
    go("1,200");
    expect(marked()).toEqual([1200]);
    go("20000");
    expect(marked()).toEqual([10_000]);
    expect(screen.getByRole("alert").textContent).toBe("This log has only 10,000 lines.");
    go("08:12");
    await waitFor(() => expect(marked()).toEqual([77]));
    expect(time.mock.calls[0].slice(0, 3)).toEqual(["i1", "/inputs/app.log", "08:12"]);
    time.mockRejectedValue(new Error("The log ends at 12-10 09:00:00.000."));
    go("23:00");
    expect((await screen.findByRole("alert")).textContent).toBe("The log ends at 12-10 09:00:00.000.");
    expect(marked()).toEqual([77]);
  });

  it("says why it can't open a log", async () => {
    vi.spyOn(logApi, "lines").mockRejectedValue(new Error("The log files of this investigation were deleted."));
    show();
    expect((await screen.findByRole("alert")).textContent).toBe("The log files of this investigation were deleted.");
    expect(screen.queryByLabelText("Find in this log")).toBeNull();
    cleanup();
    show("nonsense");
    expect(screen.getByText("This link doesn't say which log to open.")).toBeTruthy();
  });
});

describe("A click on a cited line in the report", () => {
  const brief = { version: 1, created_at: "2026-12-22T08:00:00Z", label: "hypothesis", agent: "rca" };
  const open = async (over: Partial<Investigation> = {}) => {
    vi.spyOn(api, "report").mockResolvedValue({ ...brief, content: {}, items: [], scripts: false } as unknown as Report);
    vi.spyOn(api, "reportHtml").mockResolvedValue("<html><head></head><body>Report</body></html>");
    vi.spyOn(api, "reportViews").mockResolvedValue([]);
    vi.spyOn(api, "investigation").mockResolvedValue({
      id: "i1", title: "Upload stops", ticket_key: "PHO-7", reports: [brief], question: null, files_deleted_at: null, ...over,
    } as unknown as Investigation);
    render(
      <MemoryRouter initialEntries={["/investigations/i1/report/1"]}>
        <Routes>
          <Route path="investigations/:id/report/:version" element={<ReportPage />} />
        </Routes>
      </MemoryRouter>,
    );
    return (await screen.findByTitle<HTMLIFrameElement>("Report v1")).contentWindow!;
  };
  const say = (source: Window, here: boolean, line = 303) =>
    fireEvent(
      window,
      new MessageEvent("message", { source, data: { lumina: "log", ref: `/inputs/app.log:${line}`, here } }),
    );

  it("opens the log below the report, at that line", async () => {
    madeUp(1000);
    const frame = await open();
    say(window, true); // not from the report
    expect(screen.queryByRole("region", { name: "Log app.log" })).toBeNull();
    say(frame, true);
    await screen.findByText("line 303");
    expect(marked()).toEqual([303]);
    say(frame, true, 410);
    await waitFor(() => expect(marked()).toEqual([410]));
    expect(screen.getByRole("link", { name: "Open in a tab" }).getAttribute("href")).toBe(
      "/investigations/i1/log?at=/inputs/app.log:410",
    );
    const grip = screen.getByRole("separator", { name: "Height of the log" });
    fireEvent.keyDown(grip, { key: "ArrowUp" });
    expect(grip.getAttribute("aria-valuenow")).toBe("55");
    expect(localStorage.getItem("lumina.logPanel")).toBe("55");
    fireEvent.keyDown(grip, { key: "Escape" });
    expect(screen.queryByText("line 410")).toBeNull();
    expect(screen.getByTitle("Report v1")).toBeTruthy();
  });

  it("says that the log files are deleted, and by whom", async () => {
    const load = madeUp(1000);
    const frame = await open({ files_deleted_at: "2026-12-24T08:00:00Z", files_deleted_by: "Ravi" });
    say(frame, false);
    expect(await screen.findByText(/log files of this investigation were deleted on 24 Dec 2026 by Ravi/)).toBeTruthy();
    expect(load).not.toHaveBeenCalled();
  });
});
