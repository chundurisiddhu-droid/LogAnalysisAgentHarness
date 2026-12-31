import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  api,
  ApiError,
  feedbackApi,
  type FeedbackAnswer,
  type FeedbackDetail,
  type FeedbackItem,
  type FeedbackPage as Page,
  type FeedbackQuestion,
  type FeedbackResults as Results,
} from "./api";
import { find } from "./adminPages";
import { AskFeedback, ReportFeedback } from "./components/Feedback";
import { FeedbackResults } from "./components/FeedbackResults";
import { agoText, longMonthText, monthText } from "./feedback";
import { getLogin, setLogin, setUserName } from "./identity";
import { FeedbackPage } from "./pages/FeedbackPage";
import { aLogin } from "./testing";

beforeEach(() => setUserName("Asha Rao"));
afterEach(() => {
  cleanup();
  setLogin(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const button = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;

describe("The words", () => {
  it("says how long ago, by days of the calendar", () => {
    const now = new Date(2026, 11, 25, 8, 0);
    expect(agoText(new Date(2026, 11, 16, 23, 30).toISOString(), now)).toBe("9 days ago, on 16 December");
    expect(agoText(new Date(2025, 11, 25, 8, 0).toISOString(), now)).toBe("365 days ago, on 25 December 2025");
    expect([monthText("2026-01"), longMonthText("2026-12")]).toEqual(["Jan", "December 2026"]);
  });
});

const QUESTION: FeedbackQuestion = {
  investigation_id: "i1",
  ticket_key: "GW-1180",
  title: "Uplink drops in a tunnel",
  started_at: "2026-12-16T10:00:00Z",
  version: 2,
  agent: "rca",
  label: "hypothesis",
  cause: "Root cause",
  root_cause: "The keep-alive timer is not restarted.",
};
const saved = (over: Partial<FeedbackAnswer> = {}): FeedbackAnswer => ({
  version: 2,
  verdict: "wrong",
  comment: "",
  answered_at: "2026-12-25T10:00:00Z",
  ...over,
});

describe("The question before a new investigation", () => {
  const show = async (question: FeedbackQuestion | null, busy = false) => {
    const reply = vi.spyOn(feedbackApi, "reply").mockResolvedValue(undefined);
    const answer = vi.spyOn(feedbackApi, "answer").mockResolvedValue(saved());
    vi.spyOn(feedbackApi, "question").mockResolvedValue(question);
    render(<AskFeedback busy={busy} />);
    await act(async () => undefined);
    return { reply, answer };
  };

  it("asks once, and Yes is saved with one click", async () => {
    const { reply, answer } = await show(QUESTION);
    const dialog = screen.getByRole("dialog", { name: "Was the root cause right?" });
    expect(within(dialog).getByText("The keep-alive timer is not restarted.")).toBeTruthy();
    expect(within(dialog).getByRole("link", { name: "Open the report" }).getAttribute("href")).toBe(
      "/investigations/i1/report/2",
    );
    expect(reply.mock.calls).toEqual([["i1", "shown"]]);
    // Whoever is typing at that moment must not answer with the next key.
    expect(document.activeElement).toBe(dialog);
    fireEvent.click(button("Yes"));
    await screen.findByText("Thank you. Saved for GW-1180: the root cause was right.");
    expect(answer).toHaveBeenCalledWith("i1", 2, "right", "", "question");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("asks for the real cause after No, and Change brings the answer back", async () => {
    const { answer } = await show(QUESTION);
    fireEvent.click(button("Partly"));
    expect(screen.getByLabelText(/What was wrong or missing/)).toBeTruthy();
    fireEvent.click(button("No"));
    const box = screen.getByLabelText(/What was the real cause/);
    fireEvent.change(box, { target: { value: " The server closes the session. " } });
    expect(answer).not.toHaveBeenCalled();
    fireEvent.click(button("Save"));
    await screen.findByText(/the root cause was wrong/);
    expect(answer).toHaveBeenCalledWith("i1", 2, "wrong", "The server closes the session.", "question");
    fireEvent.click(button("Change"));
    expect(button("No").getAttribute("aria-pressed")).toBe("true");
    expect((screen.getByLabelText(/What was the real cause/) as HTMLTextAreaElement).value).toBe(
      "The server closes the session.",
    );
  });

  it("keeps what was typed when saving fails", async () => {
    const { answer } = await show(QUESTION);
    answer.mockRejectedValue(new ApiError(500, "The server is restarting."));
    fireEvent.click(button("No"));
    fireEvent.change(screen.getByLabelText(/real cause/), { target: { value: "The server." } });
    fireEvent.click(button("Save"));
    await screen.findByText("The server is restarting.");
    expect((screen.getByLabelText(/real cause/) as HTMLTextAreaElement).value).toBe("The server.");
    expect(button("Save").disabled).toBe(false);
  });

  it.each([
    ["Don't know yet", "later", "Okay. LUMINA asks you about GW-1180 again in a week."],
    ["Skip", "skip", /LUMINA does not ask about GW-1180 again/],
  ])("%s puts it off", async (name, said, text) => {
    const { reply, answer } = await show(QUESTION);
    fireEvent.click(button(name));
    expect(reply).toHaveBeenLastCalledWith("i1", said);
    expect(screen.getByText(text)).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(answer).not.toHaveBeenCalled();
  });

  it("asks an FTA about its fault tree", async () => {
    await show({ ...QUESTION, cause: "Leading cause", ticket_key: null });
    expect(screen.getByRole("dialog", { name: "Was the real cause in the fault tree?" })).toBeTruthy();
    expect(screen.getByText(/The leading cause in the report/)).toBeTruthy();
    fireEvent.click(button("Skip"));
    expect(screen.getByText(/does not ask about Uplink drops in a tunnel again/)).toBeTruthy();
  });

  it("stays away when there is nothing to ask, or someone has started to fill in the form", async () => {
    const first = await show(null);
    expect(screen.queryByRole("dialog")).toBeNull();
    cleanup();
    const second = await show(QUESTION, true);
    expect(screen.queryByRole("dialog")).toBeNull();
    // Not shown, so it isn't counted as asked.
    expect([...first.reply.mock.calls, ...second.reply.mock.calls]).toEqual([]);
  });
});

describe("The button in a report", () => {
  const show = async (own: FeedbackAnswer[], version = 2) => {
    vi.spyOn(feedbackApi, "own").mockResolvedValue(own);
    const answer = vi.spyOn(feedbackApi, "answer").mockResolvedValue(saved({ verdict: "partly", comment: "Half." }));
    render(<ReportFeedback id="i1" name="GW-1180" version={version} cause="Root cause" />);
    await act(async () => undefined);
    return answer;
  };

  it("asks at any time and shows the person's own answer afterwards", async () => {
    const answer = await show([saved({ version: 1 })]); // that one is about version 1
    fireEvent.click(button("Was this right?"));
    fireEvent.keyDown(button("Was this right?"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(button("Was this right?"));
    const box = screen.getByRole("dialog", { name: "Was the root cause right?" });
    expect(within(box).queryByRole("button", { name: "Don't know yet" })).toBeNull();
    fireEvent.click(button("Partly"));
    fireEvent.change(screen.getByLabelText(/wrong or missing/), { target: { value: "Half." } });
    fireEvent.click(button("Save"));
    await screen.findByRole("button", { name: "You said: Partly right" });
    expect(answer).toHaveBeenCalledWith("i1", 2, "partly", "Half.", "report");
    fireEvent.click(button("You said: Partly right"));
    expect((screen.getByLabelText(/wrong or missing/) as HTMLTextAreaElement).value).toBe("Half.");
    fireEvent.keyDown(screen.getByLabelText(/wrong or missing/), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("knows an answer from before", async () => {
    await show([saved({ version: 1 })], 1);
    expect(button("You said: Wrong")).toBeTruthy();
  });
});

const group = (value: string, right: number, partly: number, wrong: number, name = value) => ({
  value, name, right, partly, wrong,
});
const RESULTS: Results = {
  reports: 9, right: 2, partly: 1, wrong: 60, later: 1, skipped: 2, no_reply: 0, not_asked: 3,
  months: [group("2026-11", 0, 0, 0), group("2026-12", 2, 1, 60)],
  months_before: true,
  by: {
    project: [group("GW", 2, 1, 60, "Gateway")],
    model: [group("Model A", 2, 0, 60), group("Model B", 0, 1, 0)],
    label: [group("confirmed", 2, 0, 0), group("hypothesis", 0, 1, 60)],
    agent: [group("rca", 2, 1, 60)],
  },
};
const page = (over: Partial<Page> = {}): Page => ({
  project_key: null, project_name: null, access: { role: "lumina_admin", actor: "Sam", by_password: true },
  signed_in_as: null, results: RESULTS, ...over,
});
const item = (n: number, over: Partial<FeedbackItem> = {}): FeedbackItem => ({
  investigation_id: `i${n}`, ticket_key: `GW-${n}`, title: "Uplink drops", project_key: "GW", project_name: "Gateway",
  agent: "rca", model_name: "Model A", version: 2, reported_at: "2026-12-16T10:00:00Z", label: "hypothesis",
  root_cause: "The timer.", verdict: "wrong", comment: "", answered_by: "Ben", answered_at: "2026-12-20T10:00:00Z", ...over,
});

describe("The results", () => {
  const show = (results: Results | null = RESULTS, project?: string) => {
    vi.spyOn(api, "projects").mockResolvedValue([{ key: "GW", name: "Gateway" }] as never);
    const load = vi.spyOn(feedbackApi, "results").mockResolvedValue(page({ results }));
    const answers = vi
      .spyOn(feedbackApi, "answers")
      .mockImplementation(async (_p, _d, _v, _o, limit, offset) =>
        Array.from({ length: Math.min(limit, 61 - offset) }, (_, n) => item(offset + n)),
      );
    render(
      <MemoryRouter>
        <FeedbackResults project={project} />
      </MemoryRouter>,
    );
    return { load, answers };
  };

  it("counts and never gives a percentage", async () => {
    show();
    const all = await screen.findByRole("region", { name: "All answers" });
    expect(all.textContent).toContain("2 of 63 were right");
    expect(all.textContent).toContain(
      "63 of 9 reports have an answer. For the others: 1 doesn't know yet, 2 skipped, 3 not asked yet.",
    );
    expect(button("December 2026: 2 right, 1 partly right, 60 wrong")).toBeTruthy();
    expect(screen.getByRole("region", { name: "By month of the report" }).textContent).toContain("last 2 months");
    expect(document.body.textContent).not.toContain("%");
  });

  it("lists what was not right first, more on request, and only one model's after a click on it", async () => {
    const { answers } = show();
    await screen.findByText("GW-0");
    expect(answers).toHaveBeenLastCalledWith("", null, ["wrong", "partly"], null, 50, 0);
    fireEvent.click(button("Show more (11)"));
    await screen.findByText("GW-60");
    expect(screen.queryByRole("button", { name: /Show more/ })).toBeNull();
    expect(screen.getAllByText("Nobody wrote it down")).toHaveLength(61);

    fireEvent.click(button("Model"));
    fireEvent.click(button(/^Model B/));
    await waitFor(() =>
      expect(answers).toHaveBeenLastCalledWith(
        "", null, ["wrong", "partly"], { by: "model", value: "Model B", name: "Model B" }, 50, 0,
      ),
    );
    expect(button("Not right 1")).toBeTruthy();
    fireEvent.click(button("Only Model B"));
    fireEvent.click(button("Right 2"));
    await waitFor(() => expect(answers).toHaveBeenLastCalledWith("", null, ["right"], null, 50, 0));
  });

  it("asks for another project or period", async () => {
    const { load } = show();
    await screen.findByText("GW-0");
    fireEvent.change(screen.getByLabelText("Project"), { target: { value: "GW" } });
    fireEvent.change(screen.getByLabelText("Reports from"), { target: { value: "30" } });
    await waitFor(() => expect(load).toHaveBeenLastCalledWith("GW", 30));
  });

  it("shows everything about one of them", async () => {
    show();
    const detail: FeedbackDetail = {
      ...item(0),
      answers: [
        { verdict: "wrong", comment: "", answered_by: "Ben", answered_at: "2026-12-20T10:00:00Z", version: 2 },
        { verdict: "right", comment: "", answered_by: "Ana", answered_at: "2026-12-18T10:00:00Z", version: 1 },
      ],
      setup: { global: 3, project: null },
      graph_label: "Graph v2",
    };
    const one = vi.spyOn(feedbackApi, "one").mockResolvedValue(detail);
    fireEvent.click(await screen.findByRole("button", { name: "GW-0 Uplink drops" }));
    const dialog = screen.getByRole("dialog");
    await within(dialog).findByText("Gateway: none, for all projects: version 3");
    expect(one).toHaveBeenCalledWith("", "i0");
    expect(dialog.textContent).toContain("Wrong, Ben, 20 Dec 2026 (the last answer counts)");
    expect(dialog.textContent).toContain("Right, Ana, 18 Dec 2026, about version 1");
    expect(dialog.textContent).toContain("You can ask Ben.");
  });

  it("says what happens when nobody has answered yet", async () => {
    show({ ...RESULTS, right: 0, partly: 0, wrong: 0, months: [] });
    expect(await screen.findByRole("heading", { name: "No answers yet" })).toBeTruthy();
  });

  it("has no choice of a project on a project's own page, but its agents", async () => {
    show(RESULTS, "GW");
    await screen.findByText("GW-0");
    expect(screen.queryByLabelText("Project")).toBeNull();
    expect(button("Agent")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Project" })).toBeNull();
  });
});

describe("In LUMINA Admin", () => {
  it("is found by what people would type", () => {
    const projects = [{ key: "GW", name: "Gateway" }] as never;
    expect(find("feedback", projects).map((f) => f.to)).toEqual(["/admin/feedback", "/admin/projects/GW/feedback"]);
    expect(find("wrong", []).map((f) => f.to)).toEqual(["/admin/feedback"]);
  });
});

const LoginRoute = () => <p>Admin login, then {new URLSearchParams(useLocation().search).get("to")}</p>;

describe("A project's own page", () => {
  const show = (p: Page) => {
    vi.spyOn(feedbackApi, "results").mockResolvedValue(p);
    vi.spyOn(feedbackApi, "answers").mockResolvedValue([]);
    render(
      <MemoryRouter initialEntries={["/feedback/GW"]}>
        <Routes>
          <Route path="feedback/:key" element={<FeedbackPage />} />
          <Route path="login" element={<LoginRoute />} />
          <Route path="admin/projects/:key/feedback" element={<p>The tab in LUMINA Admin</p>} />
        </Routes>
      </MemoryRouter>,
    );
  };

  it("opens for its Project Admins, with their other pages", async () => {
    setLogin(aLogin({ admin: false }));
    show(
      page({ project_key: "GW", project_name: "Gateway", access: { role: "project_admin", actor: "Pia", by_password: true } }),
    );
    const tabs = await screen.findByRole("navigation", { name: "Parts of the project" });
    expect(await screen.findByText("2 of 63", { selector: "b" })).toBeTruthy();
    const tab = (name: string) => within(tabs).getByRole("link", { name }).getAttribute("href");
    expect([tab("Skills and instructions"), tab("Code graph")]).toEqual(["/manage/GW", "/graphs/GW"]);
  });

  it("sends a LUMINA Admin to the project's page", async () => {
    setLogin(aLogin());
    show(page({ project_key: "GW", project_name: "Gateway" }));
    await screen.findByText("The tab in LUMINA Admin");
  });

  it("sends everyone else to the page Admin login", async () => {
    setLogin(aLogin());
    show(page({ project_key: "GW", project_name: "Gateway", access: null, results: null }));
    await screen.findByText("Admin login, then /feedback/GW");
    expect(screen.queryByText(/were right/)).toBeNull();
    expect(getLogin()).toBeNull(); // the server doesn't know it any more
  });
});
