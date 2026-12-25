import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, type Investigation, type Report, type ReportBrief, type TicketComment, type TicketPost } from "./api";
import { PostToTicket } from "./components/PostToTicket";
import { setUserName } from "./identity";
import { ReportPage } from "./pages/ReportPage";

beforeEach(() => setUserName("Ana"));
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const done: TicketPost = {
  state: "posted", tracker: "Jira", ticket_key: "IVI-342", url: "https://jira.example.com/browse/IVI-342?focusedCommentId=7",
  posted_by: "Ana", posted_at: new Date().toISOString(),
};
const brief = (over: Partial<ReportBrief> = {}): ReportBrief => ({
  version: 1, created_at: "2026-12-25T08:00:00Z", turn_number: 1, requested_by: "Ana", agent: "rca", model_name: "Model A",
  label: "hypothesis", root_cause: "Too early", summary: "The call ends.", views: 1, graph_label: "", post_to: "Jira",
  posted: null, ...over,
});
const draft = (over: Partial<TicketComment> = {}): TicketComment => ({
  tracker: "Jira", ticket_key: "IVI-342", by: "Ana", label: "hypothesis", replaces: null, posted: null,
  blocks: [
    { part: "main", kind: "text", lines: [[{ text: "Possible root cause", bold: true }]] },
    { part: "next_steps", kind: "text", lines: [[{ text: "Next steps", bold: true }]] },
    { part: "next_steps", kind: "list", lines: [[{ text: "Wait for the switch." }], [{ text: "Repeat the test." }]] },
    { part: "ask_for_logs", kind: "list", lines: [[{ text: "A log of a good call" }]] },
    { part: "main", kind: "text", lines: [[{ text: "Open the full report", href: "https://lumina.example.com/r" }, { text: " (v1)" }]] },
  ],
  ...over,
});

const onPosted = vi.fn();
function card(report: ReportBrief, made: TicketComment = draft()) {
  onPosted.mockClear();
  vi.spyOn(api, "ticketComment").mockResolvedValue(made);
  render(
    <PostToTicket id="i1" report={report} onPosted={onPosted}>
      <a href="/r">Open report v1</a>
    </PostToTicket>,
  );
}
const comment = () => screen.getByRole("region", { name: "The comment" });

describe("Post the summary to the ticket", () => {
  it("shows the comment first, and posts what was chosen", async () => {
    const post = vi.spyOn(api, "postTicketComment").mockResolvedValue(done);
    card(brief());
    fireEvent.click(screen.getByRole("button", { name: "Post to Jira" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Post the summary to Jira" }));
    expect(comment().textContent).toContain("Wait for the switch.");
    expect(within(comment()).getByRole("link").getAttribute("href")).toBe("https://lumina.example.com/r");
    fireEvent.click(dialog.getByLabelText("Next steps"));
    expect(comment().textContent).not.toContain("Wait for the switch.");
    fireEvent.change(dialog.getByLabelText(/^Your note/), { target: { value: " Seen on bench 3. " } });
    expect(comment().firstChild!.textContent!.startsWith("Ana: Seen on bench 3.")).toBe(true);
    expect(post).not.toHaveBeenCalled();
    fireEvent.click(dialog.getByRole("button", { name: "Post to IVI-342" }));
    await waitFor(() => expect(onPosted).toHaveBeenCalled());
    expect(post).toHaveBeenCalledWith("i1", 1, {
      note: "Seen on bench 3.", next_steps: false, ask_for_logs: true, again: false,
    });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("copies the same text", async () => {
    const write = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: write } });
    card(brief());
    fireEvent.click(screen.getByRole("button", { name: "Post to Jira" }));
    await screen.findByRole("region", { name: "The comment" });
    fireEvent.click(screen.getByRole("button", { name: "Copy text" }));
    expect(write.mock.calls[0][0]).toBe(
      "Possible root cause\n\nNext steps\n- Wait for the switch.\n- Repeat the test.\n- A log of a good call\n\n" +
        "Open the full report: https://lumina.example.com/r (v1)",
    );
    vi.unstubAllGlobals();
  });

  it("says that nothing was posted when the tracker refuses, and lets one try again", async () => {
    const post = vi.spyOn(api, "postTicketComment").mockRejectedValue(new ApiError(502, "No permission."));
    card(brief());
    fireEvent.click(screen.getByRole("button", { name: "Post to Jira" }));
    fireEvent.click(await screen.findByRole("button", { name: "Post to IVI-342" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/^Jira did not take the comment\. No permission\. Nothing was posted\./);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
    expect(onPosted).not.toHaveBeenCalled();
  });

  it("shows when somebody else has posted it in the meantime", async () => {
    vi.spyOn(api, "postTicketComment").mockRejectedValue(new ApiError(409, "Ben has posted this report to Jira already."));
    card(brief());
    fireEvent.click(screen.getByRole("button", { name: "Post to Jira" }));
    const go = await screen.findByRole("button", { name: "Post to IVI-342" });
    vi.mocked(api.ticketComment).mockResolvedValue(draft({ posted: { ...done, posted_by: "Ben" } }));
    fireEvent.click(go);
    expect(await screen.findByRole("button", { name: "Post again" })).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe("Ben has posted this report to Jira already.");
    expect(screen.getByText(/Already posted by Ben/)).toBeTruthy();
  });

  it("says who posted it, instead of the button", () => {
    card(brief({ posted: done }));
    expect(screen.queryByRole("button", { name: "Post to Jira" })).toBeNull();
    expect(screen.getByText(/by Ana, Today/).textContent).toMatch(/^Posted to IVI-342 by Ana/);
    expect(screen.getByRole("link", { name: "See it in Jira" }).getAttribute("href")).toBe(done.url);
  });

  it("keeps the button when nobody knows if the comment arrived", async () => {
    const post = vi.spyOn(api, "postTicketComment").mockResolvedValue(done);
    const unsure = { ...done, state: "unsure" as const };
    card(brief({ posted: unsure }), draft({ posted: unsure }));
    expect(screen.getByText(/gave no clear answer/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Post to Jira" }));
    fireEvent.click(await screen.findByRole("button", { name: "Post again" }));
    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][2].again).toBe(true);
  });

  it("has no button where a report can't be posted", () => {
    card(brief({ post_to: "" }));
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByRole("link", { name: "Open report v1" })).toBeTruthy();
  });
});

describe("The report page", () => {
  const show = async (over: Partial<ReportBrief>) => {
    const report = { ...brief(over), content: {}, items: [], scripts: false, graph_replaced: "" } as unknown as Report;
    vi.spyOn(api, "investigation").mockResolvedValue({
      id: "i1", title: "No sound", ticket_key: "IVI-342", project_key: "IVI", project_name: "Infotainment", reports: [report],
    } as unknown as Investigation);
    vi.spyOn(api, "report").mockResolvedValue(report);
    vi.spyOn(api, "reportHtml").mockResolvedValue("<!doctype html><p>r</p>");
    vi.spyOn(api, "reportViews").mockResolvedValue([]);
    vi.spyOn(api, "ticketComment").mockResolvedValue(draft({ posted: over.posted ?? null }));
    render(
      <MemoryRouter initialEntries={["/investigations/i1/report/1"]}>
        <Routes>
          <Route path="/investigations/:id/report/:version" element={<ReportPage />} />
        </Routes>
      </MemoryRouter>,
    );
    await screen.findByRole("button", { name: "Review" });
  };

  it("offers it next to Review", async () => {
    await show({});
    fireEvent.click(screen.getByRole("button", { name: "Post to Jira" }));
    expect(await screen.findByRole("dialog", { name: "Post the summary to Jira" })).toBeTruthy();
  });

  it("can post it once more", async () => {
    await show({ posted: done });
    fireEvent.click(screen.getByRole("button", { name: "Posted to Jira" }));
    expect(await screen.findByRole("button", { name: "Post again" })).toBeTruthy();
  });

  it("leads to the comment of an older version", async () => {
    await show({ posted: done, post_to: "" });
    expect(screen.getByRole("link", { name: "Posted to Jira" }).getAttribute("href")).toBe(done.url);
  });

  it("shows nothing where there is no ticket", async () => {
    await show({ post_to: "" });
    expect(screen.queryByText(/Post/)).toBeNull();
  });
});
