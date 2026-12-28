import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  api,
  reportLayoutsApi,
  type Investigation,
  type Report,
  type ReportBrief,
  type ReportLayout,
  type ReportLayouts,
} from "./api";
import { reportFileName } from "./components/DownloadReport";
import { ReportFrame } from "./components/ReportFrame";
import { ReportLink } from "./components/ReportLink";
import { setUserName } from "./identity";
import { ReportPage } from "./pages/ReportPage";
import { AdminReportTemplate } from "./pages/admin/AdminReportTemplate";
import { savedFile } from "./testing";

beforeEach(() => setUserName("Asha Rao"));
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("A link to a report", () => {
  const link = () => {
    render(
      <ReportLink id="i1" version={2}>
        Open report v2
      </ReportLink>,
    );
    return screen.getByRole("link", { name: "Open report v2" });
  };

  it("opens the report in a new tab, never in a window of its own", () => {
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    const a = link();
    expect(a.getAttribute("href")).toBe("/investigations/i1/report/2");
    expect(a.getAttribute("target")).toBe("_blank");
    expect(a.getAttribute("rel")).toBe("noopener");
    expect(a.getAttribute("title")).toBe("Opens in a new tab");
    // fireEvent returns false when something prevented the click's default: here the browser opens the tab.
    expect(fireEvent.click(a)).toBe(true);
    expect(open).not.toHaveBeenCalled();
  });
});

describe("The report's frame", () => {
  it("runs scripts only for a template that has them, and never as LUMINA itself", () => {
    const html = '<!doctype html><html><head class="x"><title>r</title></head><body></body></html>';
    const { container, rerender } = render(<ReportFrame title="r" html={html} scripts={false} />);
    const frame = () => container.querySelector("iframe")!;
    expect(frame().getAttribute("sandbox")).not.toMatch(/allow-scripts/);
    expect(frame().getAttribute("srcdoc")).toContain('<head class="x"><base href="about:srcdoc">');
    rerender(<ReportFrame title="r" html={html} scripts />);
    expect(frame().getAttribute("sandbox")).toMatch(/allow-scripts/);
    expect(frame().getAttribute("sandbox")).not.toMatch(/allow-same-origin/);
  });
});

describe("The name of a downloaded report", () => {
  it("says which run it is from, since each run begins at v1", () => {
    const inv = investigation(1);
    expect(reportFileName(inv, 2)).toBe("lumina-PHO-7-v2");
    expect(reportFileName({ ...inv, run_number: 2 }, 1)).toBe("lumina-PHO-7-run2-v1");
    expect(reportFileName({ ...inv, ticket_key: null }, 1)).toBe(`lumina-${inv.project_key}-v1`);
  });
});

const version = (n: number): ReportBrief => ({
  version: n,
  created_at: "2026-12-22T08:00:00Z",
  turn_number: n,
  requested_by: "Asha Rao",
  agent: "rca",
  model_name: "Demo",
  label: "hypothesis",
  root_cause: "The token is too old",
  summary: "The upload stops.",
  views: 1,
  graph_label: "",
});

const report: Report = {
  ...version(1),
  template_id: "lumina-rca",
  template_version: "3",
  content: {},
  items: [{ item: "alternative:A1", title: "Alternative A1: no connection", label: "hypothesis" }],
  graph_replaced: "",
  layout_label: "template 1 (house.html)",
  scripts: true,
};

const investigation = (...versions: number[]) =>
  ({
    id: "i1",
    title: "Upload stops",
    ticket_key: "PHO-7",
    project_key: "PHO",
    project_name: "Photo backup",
    reports: versions.map(version),
    question: null,
    files_deleted_at: null,
  }) as unknown as Investigation;

describe("The report page", () => {
  const show = () =>
    render(
      <MemoryRouter initialEntries={["/investigations/i1/report/1"]}>
        <Routes>
          <Route path="investigations/:id/report/:version" element={<ReportPage />} />
        </Routes>
      </MemoryRouter>,
    );

  beforeEach(() => {
    vi.spyOn(api, "report").mockResolvedValue(report);
    vi.spyOn(api, "reportHtml").mockResolvedValue("<html><head></head><body>House style</body></html>");
    vi.spyOn(api, "reportViews").mockResolvedValue([]);
  });

  it("shows only the report until someone presses Review", async () => {
    vi.spyOn(api, "investigation").mockResolvedValue(investigation(1));
    show();
    const frame = await screen.findByTitle("Report v1");
    expect(frame.getAttribute("sandbox")).toMatch(/allow-scripts/);
    expect(document.title).toBe("PHO-7 · Report v1");
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(screen.queryByRole("button", { name: "Send to agent" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Review" }));
    expect(screen.getByRole("button", { name: "Send to agent" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Copy link" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Review" })).toBeNull();
  });

  it("has a Download button next to Review that saves the report as a file", async () => {
    vi.spyOn(api, "investigation").mockResolvedValue(investigation(1));
    const get = vi.mocked(api.reportHtml);
    const file = savedFile();
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Download" }));
    await waitFor(() => expect(file.names).toEqual(["lumina-PHO-7-v1.html"]));
    expect(get).toHaveBeenLastCalledWith("i1", 1, true);
    expect(await file.text()).toContain("House style");
    // The list of who opened it is asked for again: a download is in it.
    await waitFor(() => expect(api.reportViews).toHaveBeenCalledTimes(3));
    // The review has its own button for it, and the row over the report is gone then.
    fireEvent.click(screen.getByRole("button", { name: "Review" }));
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
    expect(screen.getByRole("button", { name: "Download HTML" })).toBeTruthy();
  });

  it("says why a report was not downloaded", async () => {
    vi.spyOn(api, "investigation").mockResolvedValue(investigation(1));
    const file = savedFile();
    show();
    const button = await screen.findByRole("button", { name: "Download" });
    await screen.findByTitle("Report v1");
    vi.mocked(api.reportHtml).mockRejectedValue(new Error("The report file is missing from the central folder."));
    fireEvent.click(button);
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Not downloaded: The report file is missing from the central folder.",
    );
    expect(file.names).toEqual([]);
    expect((button as HTMLButtonElement).disabled).toBe(false);
  });

  it("sends a review and offers the version that comes from it", async () => {
    const load = vi.spyOn(api, "investigation").mockResolvedValue(investigation(1));
    const send = vi.spyOn(api, "review").mockResolvedValue({} as never);
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Review" }));
    const row = screen.getByRole("radiogroup", { name: /Alternative A1/ });
    fireEvent.click(within(row).getByRole("radio", { name: "Ruled out" }));
    vi.useFakeTimers({ shouldAdvanceTime: true });
    fireEvent.click(screen.getByRole("button", { name: "Send to agent (1 item)" }));
    await screen.findByText("Sent to the agent");
    expect(send).toHaveBeenCalledWith("i1", 1, [{ item: "alternative:A1", label: "ruled_out", why: "" }], "");
    load.mockResolvedValue(investigation(1, 2));
    await vi.advanceTimersByTimeAsync(10_500);
    expect((await screen.findByRole("link", { name: "Open v2" })).getAttribute("href")).toBe(
      "/investigations/i1/report/2",
    );
  });
});

const layout = (over: Partial<ReportLayout> = {}): ReportLayout => ({
  number: 1,
  filename: "house.html",
  size: 12_000,
  scripts: true,
  warnings: [],
  shows: ["Root cause"],
  leaves_out: ["Gaps"],
  uploaded_by: "Asha Rao",
  created_at: "2026-12-22T08:00:00Z",
  live_for: [],
  reports: 0,
  ...over,
});

describe("LUMINA Admin, Report template", () => {
  const page = (over: Partial<ReportLayouts> = {}): ReportLayouts => ({
    live: { rca: null, rca_fta: null, fta: null },
    layouts: [layout()],
    ...over,
  });

  it("says why a file was not saved", async () => {
    vi.spyOn(reportLayoutsApi, "list").mockResolvedValue(page({ layouts: [] }));
    vi.spyOn(reportLayoutsApi, "upload").mockResolvedValue({ layout: null, errors: ["line 3: Unknown names: nope"] });
    render(<AdminReportTemplate />);
    const file = new File(["<html>"], "house.html", { type: "text/html" });
    fireEvent.change(await screen.findByLabelText("Template file"), { target: { files: [file] } });
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/house\.html was not saved.*line 3: Unknown names: nope/);
  });

  it("makes a template live for one kind of report, and keeps a live one from being deleted", async () => {
    vi.spyOn(reportLayoutsApi, "list").mockResolvedValue(page());
    const live = vi
      .spyOn(reportLayoutsApi, "setLive")
      .mockResolvedValue(page({ live: { rca: null, rca_fta: 1, fta: null }, layouts: [layout({ live_for: ["rca_fta"] })] }));
    render(<AdminReportTemplate />);
    expect(await screen.findByText("Doesn't show: Gaps")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Delete" })).toBeTruthy();
    const button = screen.getByRole("button", { name: "Make live for: Reports with logs" }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Reports with logs"), { target: { value: "1" } });
    fireEvent.click(button);
    expect(live).toHaveBeenCalledWith("rca_fta", 1);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Delete" })).toBeNull());
  });

  it("previews a made-up report in the template", async () => {
    vi.spyOn(reportLayoutsApi, "list").mockResolvedValue(page());
    const preview = vi
      .spyOn(reportLayoutsApi, "preview")
      .mockResolvedValue({ html: "<html><head></head></html>", scripts: true, label: "template 1" });
    render(<AdminReportTemplate />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Preview" }))[0]);
    expect(await screen.findByTitle("Preview")).toBeTruthy();
    expect(preview).toHaveBeenLastCalledWith(1, "rca_fta", false);
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByTitle("Preview")).toBeNull();
  });
});
