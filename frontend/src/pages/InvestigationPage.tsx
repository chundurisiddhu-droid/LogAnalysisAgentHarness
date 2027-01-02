import { useEffect, useMemo, useRef, useState, type DragEvent, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { CAUSE_LABELS, api, type Investigation, type ReportBrief, type TraceEvent } from "../api";
import {
  AddButton,
  CameWithFiles,
  FilesToSend,
  MissingList,
  WaitingFiles,
  knownFiles,
  type Known,
} from "../components/AddedFiles";
import { useShell } from "../components/AppShell";
import { CodeResult, showsCode } from "../components/CodeTab";
import { DownloadReport } from "../components/DownloadReport";
import { ComparedCard, filesText, GoodRunChip, GoodRunFiles, nameOf, NotComparedCard } from "../components/GoodRun";
import { InvestigationHeader } from "../components/InvestigationHeader";
import { LabelChip } from "../components/LabelChip";
import { LogText } from "../components/LogLink";
import { Md } from "../components/Md";
import { PostToTicket } from "../components/PostToTicket";
import { QuestionForm } from "../components/QuestionForm";
import {
  Clock,
  Cross,
  RedirectHint,
  RedirectMessage,
  Since,
  StopIcon,
  useCancel,
  useMayRedirect,
  type Cancel,
} from "../components/Redirect";
import { ReportLink } from "../components/ReportLink";
import { RunNote, SameAs } from "../components/Runs";
import { money, RunPanels, type PanelTab } from "../components/RunPanels";
import { ShellHeader } from "../components/ShellHeader";
import { useTicketTag } from "../components/TicketTag";
import { count, fmtBytes, fmtDate, fmtWhen } from "../format";
import { comparePage, isAtWork, reported } from "../runs";
import { useAddFiles, type AddFiles } from "../useAddFiles";
import { getUserName } from "../identity";
import { parseCitation, placeText } from "../logPlace";
import { softwareOf, softwareText } from "../software";
import { StartScreen } from "../starting/StartScreen";
import { useStartScreen } from "../starting/useStartScreen";
import {
  buildFeed,
  checkChip,
  checkText,
  compactionText,
  stepArgs,
  type ActivityBlock,
  type FeedItem,
  type Run,
} from "../trace";
import { useAsync } from "../useAsync";
import { useStoredFlag } from "../useStoredFlag";
import { useTrace } from "../useTrace";

const ACTIVE = new Set(["queued", "running", "waiting"]);
const RELOAD_ON = new Set([
  "turn_queued",
  "turn_started",
  "turn_finished",
  "question",
  "answer",
  "cancel_requested",
  "report",
  "agent_changed",
  "files_deleted",
  "files_added",
  "run_started",
  "run_used",
  "good_run_marked",
]);
/** How many missing items the report's card in the conversation shows. */
const MISSING_SHOWN = 3;

/** The model of the turn at work, or of the next one that waits; null when nothing runs. The model of the
 * investigation is the one of its last message, which can wait behind this turn. */
function modelNow(inv: Investigation): string | null {
  if (!ACTIVE.has(inv.status)) return null;
  const turn =
    inv.turns.find((t) => t.status === "running" || t.status === "waiting") ?? inv.turns.find((t) => t.status === "queued");
  return turn?.model_name ?? inv.model_name;
}

/** One investigation: the conversation with the agent, its activity, and its panels. */
export function InvestigationPage() {
  const { id = "" } = useParams();
  const { projects, reloadInvestigations, deletions, sidebar, toggleSidebar } = useShell();
  const inv = useAsync(() => api.investigation(id), [id, deletions]);
  const models = useAsync(api.models);
  const add = useAddFiles(inv.data, projects.data?.find((p) => p.key === inv.data?.project_key));
  const navigate = useNavigate();
  const [notesVersion, setNotesVersion] = useState(0);
  const [usageVersion, setUsageVersion] = useState(0);
  const [treeVersion, setTreeVersion] = useState(0);
  const [filesVersion, setFilesVersion] = useState(0);
  const [tab, setTab] = useState<PanelTab>("plan");
  const [openFile, setOpenFile] = useState<string | null>(null);
  const [panel, setPanel] = useStoredFlag("lumina.sidePanel", true);

  const onEvent = (e: TraceEvent) => {
    if (RELOAD_ON.has(e.kind)) {
      inv.reload();
      if (e.kind === "turn_finished" || e.kind === "turn_started") reloadInvestigations();
    }
    if (e.kind === "notes") setNotesVersion((v) => v + 1);
    if (e.kind === "model_call") setUsageVersion((v) => v + 1);
    if (e.kind === "fault_tree") setTreeVersion((v) => v + 1);
    if (e.kind === "files_added") setFilesVersion((v) => v + 1);
    // What is new is shown, unless someone looks at something else than the plan.
    if (e.kind === "good_run" && !e.data.skipped) setTab((t) => (t === "plan" ? "good" : t));
  };
  const trace = useTrace(id, onEvent);
  const feed = useMemo(() => buildFeed(trace.events), [trace.events]);

  // While preparing, nothing is in the trace yet: poll until the first turn is queued.
  // The start screen asks by itself.
  const start = useStartScreen(inv.data);
  const preparing = inv.data?.status === "preparing" && !start.on;
  useEffect(() => {
    if (!preparing) return;
    const timer = window.setInterval(inv.reload, 1500);
    return () => window.clearInterval(timer);
  }, [preparing, inv.reload]);

  // Another run has a conversation of its own: ask how far it is.
  const othersWork = inv.data?.runs?.some((r) => r.id !== inv.data?.id && isAtWork(r.status)) ?? false;
  useEffect(() => {
    if (!othersWork) return;
    const timer = window.setInterval(inv.reload, 5000);
    return () => window.clearInterval(timer);
  }, [othersWork, inv.reload]);

  // LUMINA puts the tag on the ticket just after the turn: ask what became of it.
  const tagging = inv.data?.reports.some((r) => r.ticket_tag?.state === "adding") ?? false;
  useEffect(() => {
    if (!tagging) return;
    const timer = window.setInterval(inv.reload, 2000);
    return () => window.clearInterval(timer);
  }, [tagging, inv.reload]);

  if (!inv.data) {
    return (
      <>
        <ShellHeader sidebar={sidebar} toggleSidebar={toggleSidebar} slim>
          <div className="ph-h">
            <h1 className="ph-t">Investigation</h1>
          </div>
        </ShellHeader>
        <main className="page">
          {inv.error ? <div className="notice">{inv.error}</div> : <p className="muted">Loading…</p>}
        </main>
      </>
    );
  }
  const i = inv.data;
  const totals = feed.totals ?? {
    cost: i.cost,
    cost_missing: i.cost_missing,
    input_tokens: i.input_tokens,
    output_tokens: i.output_tokens,
  };
  /** Opens a tab of the side panel, also when the panel is hidden. */
  const showTab = (next: PanelTab, file: string | null = null) => {
    setOpenFile(file);
    setTab(next);
    setPanel(true);
  };
  const showFile = (path: string) => showTab("files", path);
  const model = modelNow(i);

  return (
    <>
      <InvestigationHeader
        inv={i}
        reload={inv.reload}
        starting={start.on && !start.leaving}
        panel={panel}
        togglePanel={() => setPanel(!panel)}
        onDeleted={(mode, onlyRun) => {
          reloadInvestigations();
          const left = onlyRun ? i.runs?.filter((r) => r.id !== i.id) : [];
          const next = left?.find((r) => r.stands) ?? left?.[0];
          if (mode === "all") navigate(next ? `/investigations/${next.id}` : "/investigations");
          else inv.reload();
        }}
      />
      <main className={start.on ? "inv-page starting" : "inv-page"}>
        {add.ui}
        {start.on && (
          <StartScreen
            key={i.id}
            inv={i}
            leaving={start.leaving}
            leave={start.leave}
            end={start.end}
            reload={inv.reload}
          />
        )}
        {(!start.on || start.leaving) && (
          <>
            {i.files_deleted_at && (
              <div className="banner-old" role="note">
                The log files of this investigation were deleted on {fmtDate(i.files_deleted_at)} by {i.files_deleted_by}.
                {i.report_version ? " The report, the conversation" : " The conversation"} and the notes are still here.
              </div>
            )}
            {i.test_run && (
              <div className="banner-old banner-test" role="note">
                Test run on a copy of{" "}
                {i.test_of_id ? (
                  <Link to={`/investigations/${i.test_of_id}`}>{i.test_of_title ?? "an investigation"}</Link>
                ) : (
                  "an investigation"
                )}
                , to try skills and instructions ({(i.test_setup ?? "draft").replace(/ \(test run\)$/, "")}). It isn't
                in the lists or the stats.
              </div>
            )}
            <div className={panel ? "run-grid" : "run-grid solo"}>
              <Conversation
                inv={i}
                items={feed.items}
                run={feed.run}
                traceError={trace.error}
                withSource={feed.sourceAtStart ?? (i.graph?.source === true && !i.turns.some((t) => t.status !== "queued"))}
                models={models.data ?? []}
                reload={inv.reload}
                showFile={showFile}
                add={add}
                showMissing={() => showTab("files")}
                footer={
                  <div className="dock-m">
                    {/* The picker above gives way to "Stop and write report" while LUMINA works. */}
                    {model && (
                      <span className="dock-model" title={`LUMINA works with ${model} in this turn. A sub-agent can have a model of its own.`}>
                        Model <b>{model}</b>
                      </span>
                    )}
                    {i.file_count > 0 && !i.files_deleted_at ? (
                      <button type="button" title="Show the files in the side panel" onClick={() => showTab("files")}>
                        <u>{filesText(i.file_count, i.files.filter((f) => f.good_run).length, "file")}</u>
                      </button>
                    ) : (
                      <span>{i.files_deleted_at ? "log files deleted" : "no log files"}</span>
                    )}
                    {i.missing.length > 0 && !i.files_deleted_at && (
                      <button
                        type="button"
                        title="What the report says is missing. Click to see it and to add files."
                        onClick={() => showTab("files")}
                      >
                        <u>{i.missing.length} missing</u>
                      </button>
                    )}
                    <button
                      type="button"
                      title="Cost and tokens so far, updated after every model call. Click for the cost of each turn, model and agent."
                      onClick={() => showTab("cost")}
                    >
                      <span>
                        Cost{" "}
                        <strong>
                          {money(totals.cost)}
                          {totals.cost_missing && " *"}
                        </strong>
                      </span>
                      <span>
                        {(totals.input_tokens / 1000).toFixed(1)}k in · {(totals.output_tokens / 1000).toFixed(1)}k out
                      </span>
                      <u>Details</u>
                    </button>
                    <span className="dock-who">as {getUserName()}</span>
                  </div>
                }
              />
              <RunPanels
                hidden={!panel}
                id={id}
                feed={feed}
                tab={tab}
                setTab={setTab}
                notesVersion={notesVersion}
                usageVersion={usageVersion}
                openFile={openFile}
                setOpenFile={setOpenFile}
                fta={i.agent !== "rca"}
                stages={i.stages}
                report={i.reports[i.reports.length - 1]}
                treeVersion={treeVersion}
                filesVersion={filesVersion}
                filesTop={
                  <>
                    <MissingList missing={i.missing} inv={i} add={add} />
                    <WaitingFiles inv={i} />
                    <GoodRunFiles inv={i} possible={add.possible} reload={inv.reload} />
                  </>
                }
              />
            </div>
          </>
        )}
      </main>
    </>
  );
}

const boxSize = (el: HTMLElement) => `${el.clientWidth}x${el.clientHeight}`;

function Conversation({
  inv,
  items,
  run,
  traceError,
  withSource,
  models,
  reload,
  showFile,
  add,
  showMissing,
  footer,
}: {
  inv: Investigation;
  items: FeedItem[];
  run: Run;
  traceError: string | null;
  /** The agent had the source code from the start. */
  withSource: boolean;
  models: { id: string; name: string }[];
  reload: () => void;
  showFile: (path: string) => void;
  add: AddFiles;
  showMissing: () => void;
  /** The line under the message box: files, cost and tokens. */
  footer: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const size = useRef("");
  const top = useRef(0);
  useEffect(() => {
    const el = box.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [items, inv.status, inv.question, inv.missing]);
  // Stay at the last message when the box changes size: a panel is hidden, the message box grows.
  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(() => {
      size.current = boxSize(el);
      if (stick.current) el.scrollTop = el.scrollHeight;
    });
    watch.observe(el);
    return () => watch.disconnect();
  }, []);

  const lastActivity = [...items].reverse().find((x) => x.type === "activity") as ActivityBlock | undefined;
  const mcpTurns = new Set(inv.turns.filter((t) => t.channel === "mcp").map((t) => t.number));
  const known = useMemo(() => knownFiles(inv), [inv]);
  const mayRedirect = useMayRedirect(inv);
  // The text of a message that was taken back goes into the box again.
  const [back, setBack] = useState<{ text: string } | null>(null);
  const { over, ...dropArea } = useDrop(add);
  // Someone who sent a message wants to see it, wherever they had scrolled to.
  const sent = () => {
    stick.current = true;
    reload();
  };
  const cancel = useCancel(inv, run, sent);
  return (
    <section className="ecard convo" aria-label="Conversation with LUMINA" {...dropArea}>
      {over && <div className="convo-drop">Drop log files or archives to add them to this investigation</div>}
      <div
        className="convo-feed"
        ref={box}
        onScroll={(e) => {
          const el = e.currentTarget;
          // The browser also moves it when the box changes size: that is nobody scrolling up.
          if (size.current && size.current !== boxSize(el)) return;
          // Nor is it when the text below grew before the browser told of its last move.
          if (el.scrollHeight - el.scrollTop - el.clientHeight < 60) stick.current = true;
          else if (el.scrollTop < top.current) stick.current = false;
          top.current = el.scrollTop;
        }}
        aria-live="polite"
      >
        <StartCard inv={inv} withSource={withSource} />
        {traceError && <div className="error">{traceError}</div>}
        {items.map((it) => (
          <FeedRow
            key={it.key}
            item={it}
            run={run}
            mayRedirect={mayRedirect}
            onTakenBack={(text) => setBack({ text })}
            open={it === lastActivity && !it.done}
            showFile={showFile}
            mcpTurns={mcpTurns}
            inv={inv}
            known={known}
            openAdded={inv.files_deleted_at ? undefined : showFile}
            addGoodRun={add.possible ? () => add.upload(undefined, true) : undefined}
            report={it.type === "report" ? inv.reports.find((r) => r.version === it.version) : undefined}
            onPosted={reload}
            missing={
              it.type === "report" && it.version === inv.report_version && !inv.files_deleted_at ? (
                <MissingList missing={inv.missing} inv={inv} add={add} limit={MISSING_SHOWN} showAll={showMissing} />
              ) : null
            }
          />
        ))}
        <Working inv={inv} run={run} />
      </div>
      {inv.question && !inv.files_deleted_at && (
        <QuestionForm investigationId={inv.id} card={inv.question} add={add} cancel={cancel} onDone={reload} />
      )}
      <div className="dock">
        {inv.files_deleted_at ? (
          <div className="composer-off">
            <span className="muted">This investigation can't be continued: its log files are deleted.</span>
            {!inv.test_run && (
              <Link className="ebtn sm" to={`/new?project=${inv.project_key}`}>
                New investigation
              </Link>
            )}
          </div>
        ) : (
          !inv.question && (
            <Composer
              inv={inv}
              models={models}
              add={add}
              sent={sent}
              run={run}
              mayRedirect={mayRedirect}
              cancel={cancel}
              back={back}
            />
          )
        )}
        {footer}
      </div>
      {cancel.dialog}
    </section>
  );
}

/** Files dragged over the conversation can be dropped there. */
function useDrop(add: AddFiles) {
  const [over, setOver] = useState(false);
  const withFiles = (e: DragEvent) => add.possible && e.dataTransfer.types.includes("Files");
  return {
    over,
    onDragOver: (e: DragEvent) => {
      if (!withFiles(e)) return;
      e.preventDefault();
      setOver(true);
    },
    onDragLeave: (e: DragEvent) => {
      // Moving over something inside the conversation isn't leaving it.
      if (!(e.currentTarget as Node).contains(e.relatedTarget as Node | null)) setOver(false);
    },
    onDrop: (e: DragEvent) => {
      if (!withFiles(e)) return;
      e.preventDefault();
      setOver(false);
      add.drop(e.dataTransfer.files);
    },
  };
}

/** "3 input files (1.2 MB, 2 ticket comments)", or that it started without logs (FTA). Files that were
 * added later stand with their message. */
function inputsText(inv: Investigation) {
  const files = inv.files.filter((f) => f.turn_number === null && !f.good_run);
  const size = files.reduce((s, f) => s + f.size, 0);
  const comments = inv.comment_ids.length ? count(inv.comment_ids.length, "ticket comment") : "";
  const extra = [files.length ? fmtBytes(size) : "", comments].filter(Boolean).join(", ");
  return `${files.length ? count(files.length, "input file") : "No log files"}${extra && ` (${extra})`}`;
}

function StartCard({ inv, withSource }: { inv: Investigation; withSource: boolean }) {
  const software = softwareText(inv);
  const run = inv.run_number ?? 1;
  const good = inv.files.filter((f) => f.turn_number === null && f.good_run).map((f) => f.input_path);
  return (
    <div className="msg user start">
      <div className="msg-h">
        <strong>{inv.started_by}</strong>
        <span className="muted">
          started {run > 1 ? `run ${run} with ${inv.model_name}` : "the investigation"}
          {inv.started_via === "mcp" ? " from an MCP client" : ""} ·{" "}
          {fmtWhen(inv.created_at)}
        </span>
      </div>
      <p className="msg-t">{inv.description}</p>
      {inv.additional_request && (
        <p className="msg-t">
          <span className="muted">Request: </span>
          {inv.additional_request}
        </p>
      )}
      <p className="muted msg-meta">
        {inputsText(inv)}
        {good.length > 0 && (
          <>
            {" · "}
            <GoodRunChip />{" "}
            <span className="mono" title={good.slice(0, 50).join("\n")}>
              {nameOf(good[0])}
            </span>
            {good.length > 1 && ` and ${good.length - 1} more`}
          </>
        )}
        {software ? (
          <>
            {" · "}
            <b className="src-with">{software}</b>, code graph v{inv.graph!.number}
            {withSource && " with source code"}
          </>
        ) : (
          withSource &&
          inv.graph && (
            <>
              {" · "}Code graph v{inv.graph.number} <b className="src-with">with source code</b>
            </>
          )
        )}
      </p>
      {inv.other_software && inv.graph && (
        <p className="ra-same">
          The problem was seen in {inv.other_software}, and the code is of {softwareOf(inv.graph)}. The agent knows that
          lines can be missing or different.
        </p>
      )}
      <SameAs inv={inv} />
    </div>
  );
}

function Working({ inv, run }: { inv: Investigation; run: Run }) {
  const text: Record<string, string> = {
    preparing: "Preparing the input files…",
    queued: "Waiting for a free agent slot…",
    running: run.cancelling
      ? "LUMINA ends after this step…"
      : run.stop === "waiting"
        ? "LUMINA stops after this step, then writes the report…"
        : run.stop === "read"
          ? "LUMINA is writing the report with what it has…"
          : run.step?.name === "compare_runs"
            ? "LUMINA is comparing with the good run…"
            : run.comparing
              ? "LUMINA is looking at the differences…"
              : "LUMINA is working…",
  };
  if (!text[inv.status]) return null;
  return (
    <div className="working" role="status">
      <span className="dots" aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      {text[inv.status]}
    </div>
  );
}

function FeedRow({
  item,
  run,
  mayRedirect,
  onTakenBack,
  open,
  showFile,
  mcpTurns,
  inv,
  known,
  openAdded,
  addGoodRun,
  missing,
  report,
  onPosted,
}: {
  item: FeedItem;
  run: Run;
  mayRedirect: boolean;
  onTakenBack: (text: string) => void;
  open: boolean;
  showFile: (path: string) => void;
  mcpTurns: Set<number>;
  inv: Investigation;
  known: Known;
  /** Opens a file that came with a message; nothing once the files are deleted. */
  openAdded?: (path: string) => void;
  /** Picks another good run; nothing when files can't be added. */
  addGoodRun?: () => void;
  /** For the card of the latest report: what it says is missing. */
  missing: ReactNode;
  /** For the card of a report: can it go to the ticket, or is it there? */
  report: ReportBrief | undefined;
  onPosted: () => void;
}) {
  const { id = "" } = useParams();
  const codeRefs = (inv.reports[inv.reports.length - 1]?.gaps ?? []).flatMap((g) => g.refs);
  switch (item.type) {
    case "user":
      return (
        <div className={`msg user${item.waits ? " rd-wait" : ""}`}>
          <div className="msg-h">
            <strong>{item.author}</strong>
            <span className="muted">{fmtWhen(item.at)}</span>
          </div>
          {item.text && (
            <p className="msg-t">
              <LogText id={id} text={item.text} />
            </p>
          )}
          <CameWithFiles files={item.files} known={known} open={openAdded} />
          {item.waits && (
            <div className="rd-st">
              <Clock />
              <span>
                <b>Not read yet.</b> LUMINA reads this when this turn is finished.
              </span>
            </div>
          )}
        </div>
      );
    case "redirect":
      return <RedirectMessage id={id} item={item} run={run} mine={mayRedirect} onTakenBack={onTakenBack} />;
    case "agent":
      return (
        <div className="msg agent">
          <div className="msg-h">
            <strong>LUMINA</strong>
            <span className="muted">{fmtWhen(item.at)}</span>
          </div>
          <Md text={item.text} log={id} />
        </div>
      );
    case "activity":
      return <Activity block={item} refs={codeRefs} open={open} showFile={showFile} viaMcp={mcpTurns.has(item.turnNumber)} />;
    case "question":
      return (
        <div className="msg agent q">
          <div className="msg-h">
            <strong>LUMINA asked</strong>
            <span className="muted">{fmtWhen(item.at)}</span>
          </div>
          <ul>
            {item.questions.map((q, i) => (
              <li key={i}>
                {q.text}
                {item.answer && !item.answer.skipped && (
                  <div className="ans">
                    → {[...(item.answer.answers?.[i]?.choices ?? []), item.answer.answers?.[i]?.text]
                      .filter(Boolean)
                      .join(" — ") || (item.answer.files?.length ? "(see the files)" : "(no answer)")}
                  </div>
                )}
              </li>
            ))}
          </ul>
          <CameWithFiles files={item.answer?.files ?? []} known={known} open={openAdded} />
          {item.answer && (
            <p className="muted msg-meta">
              {item.answer.skipped
                ? `${item.answer.by} skipped; LUMINA goes on with its assumptions.`
                : `Answered by ${item.answer.by}.`}
            </p>
          )}
        </div>
      );
    case "end":
      return (
        <div className={`endnote ${item.status}`} role="status">
          {item.status === "failed" ? "This turn failed: " : ""}
          {item.error || (item.status === "cancelled" ? "Cancelled." : "")}
        </div>
      );
    case "compared":
      return <ComparedCard id={id} found={item.found} />;
    case "not_compared":
      return <NotComparedCard item={item} onAdd={addGoodRun} />;
    case "note":
      return <div className="endnote">{item.text}</div>;
    case "run":
      return <RunNote inv={inv} item={item} />;
    case "no_report":
      return <NoReportCard inv={inv} item={item} sent={onPosted} />;
    case "report":
      return <ReportCard inv={inv} item={item} missing={missing} report={report} onPosted={onPosted} />;
  }
}

/** Someone asked for no report: the reply above is the result. The report can still follow. */
function NoReportCard({
  inv,
  item,
  sent,
}: {
  inv: Investigation;
  item: Extract<FeedItem, { type: "no_report" }>;
  sent: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const possible = !inv.report_version && !inv.files_deleted_at && !ACTIVE.has(inv.status);
  async function write() {
    setBusy(true);
    setError(null);
    try {
      await api.writeReport(inv.id);
      sent();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="msg agent rcard" aria-label="No report, as asked">
      <div className="msg-h">
        <strong>No report, as asked</strong>
        <span className="muted">{fmtWhen(item.at)}</span>
      </div>
      <p className="msg-t">
        {item.by} asked: “{item.words}”. LUMINA's answer above is the result.
      </p>
      {possible && (
        <button
          type="button"
          className="ebtn sm"
          title="LUMINA writes the report from what it has found"
          disabled={busy}
          onClick={write}
        >
          {busy ? "Asking…" : "Write the report now"}
        </button>
      )}
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
    </section>
  );
}

function ReportCard({
  inv,
  item,
  missing,
  report,
  onPosted,
}: {
  inv: Investigation;
  item: Extract<FeedItem, { type: "report" }>;
  missing: ReactNode;
  report: ReportBrief | undefined;
  onPosted: () => void;
}) {
  const { id, run_number: run = 1 } = inv;
  const earlier = reported(inv.runs ?? []).find((r) => r.number < run);
  const tag = useTicketTag(id, report, onPosted);
  return (
    <div className="msg agent rcard">
      <div className="msg-h">
        <strong>Report v{item.version}</strong>
        <span className="muted">{fmtWhen(item.at)}</span>
      </div>
      <div className="rcard-rc">
        <LabelChip label={item.label} prefix={report?.cause ?? CAUSE_LABELS[inv.agent]} />
        <span>{item.rootCause}</span>
      </div>
      <div className="rcard-sum">
        <Md text={item.summary} log={id} />
      </div>
      <PostToTicket id={id} report={report} onPosted={onPosted} after={tag.button}>
        <ReportLink className="ebtn sm" id={id} version={item.version}>
          Open report v{item.version}
        </ReportLink>
        <DownloadReport inv={inv} version={item.version} className="ebtn sm" />
        {earlier && (
          <Link className="ebtn sm dark" to={comparePage(id, earlier.number, `${run}.${item.version}`)}>
            Compare with run {earlier.number}
          </Link>
        )}
      </PostToTicket>
      {tag.line}
      {item.stoppedBy && item.notChecked.length > 0 && (
        <section className="miss rd-left" aria-label="Not checked">
          <h3>Not checked, because {item.stoppedBy} stopped the search</h3>
          <ul>
            {item.notChecked.map((what) => (
              <li key={what}>
                <span>{what}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {item.leftOut.length > 0 && (
        <section className="miss rd-left" aria-label="Left out on request">
          <h3>Not checked: left out on request</h3>
          <ul>
            {item.leftOut.map((what) => (
              <li key={what}>
                <span>{what}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {missing}
    </div>
  );
}

function Activity({
  block,
  refs,
  open: startOpen,
  showFile,
  viaMcp,
}: {
  block: ActivityBlock;
  /** The lines of source code that the latest report cites for a gap. */
  refs: string[];
  open: boolean;
  showFile: (path: string) => void;
  viaMcp: boolean;
}) {
  const { id = "" } = useParams();
  const [open, setOpen] = useState<boolean | null>(null);
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const isOpen = open ?? startOpen;
  const tools = block.rows.filter((r) => r.kind === "tool").length;
  const secs =
    block.ended && block.started ? Math.round((Date.parse(block.ended) - Date.parse(block.started)) / 1000) : null;
  return (
    <div className={`act${block.done ? "" : " live"}`}>
      <button className="act-h" aria-expanded={isOpen} onClick={() => setOpen(!isOpen)}>
        <svg width="12" height="12" viewBox="0 0 24 24" aria-hidden="true" style={{ transform: `rotate(${isOpen ? 90 : 0}deg)` }}>
          <path d="M9 5l7 7-7 7" fill="none" stroke="currentColor" strokeWidth="2.4" />
        </svg>
        <span>
          {block.done ? "Worked" : "Working"} · turn {block.turnNumber}
          {block.continued && ", continued"}
          {viaMcp && <span className="via-mcp">via MCP</span>}
        </span>
        <span className="muted">
          {tools} tool {tools === 1 ? "call" : "calls"} · {block.modelCalls} model{" "}
          {block.modelCalls === 1 ? "call" : "calls"}
          {secs !== null && ` · ${secs < 1 ? "under 1 s" : secs < 90 ? `${secs} s` : `${Math.round(secs / 60)} min`}`}
          {block.model && ` · ${block.model}`}
        </span>
      </button>
      {isOpen && (
        <ol className="act-rows">
          {block.rows.map((r) => {
            if (r.kind === "status") {
              return (
                <li key={`s${r.id}`} className="act-status">
                  {r.text}
                </li>
              );
            }
            if (r.kind === "compaction") {
              return (
                <li key={`c${r.id}`} className="act-status act-compact">
                  {compactionText(r.data)}.{" "}
                  <button className="lkr" onClick={() => showFile(r.data.file)}>
                    The context before it
                  </button>
                </li>
              );
            }
            if (r.kind === "think") {
              return (
                <li key={`t${r.id}`} className="act-think">
                  {r.text}
                </li>
              );
            }
            const s = r.step;
            const res = s.result;
            const ex = expanded.has(s.n);
            return (
              <li key={`n${s.n}`} className={`act-tool${res?.error ? " err" : ""}${res ? "" : " run"}${s.name.startsWith("compare_") ? " gr-tool" : ""}`}>
                <button
                  className="act-tool-h"
                  aria-expanded={ex}
                  onClick={(e) => {
                    const row = e.currentTarget.parentElement;
                    setExpanded((prev) => {
                      const next = new Set(prev);
                      if (next.has(s.n)) next.delete(s.n);
                      else next.add(s.n);
                      return next;
                    });
                    // The last step of the list opens below its edge.
                    if (!ex) requestAnimationFrame(() => row?.scrollIntoView?.({ block: "nearest" }));
                  }}
                >
                  <span className="mono act-n">#{s.n}</span>
                  {s.agent && <span className="act-agent">{s.agent}</span>}
                  <span className="mono act-name">{s.name}</span>
                  <span className="mono act-args" title={stepArgs(s)}>
                    {stepArgs(s)}
                  </span>
                  <span className="muted act-meta">
                    {checkChip(s) && <span className="act-chip">{checkChip(s)}</span>}
                    {res ? `${res.error ? "error · " : ""}${(res.tokens ?? 0).toLocaleString()} tok · ${res.ms} ms` : <>running…{!block.done && <Since at={s.at} before=" " />}</>}
                  </span>
                </button>
                {ex && res && (
                  <div className="act-res">
                    {typeof s.args.looking_for === "string" && (
                      <p className="muted">Looking for: {s.args.looking_for}</p>
                    )}
                    {res.check && (
                      <p className={res.check.answer === "nothing" ? "act-check" : "muted"}>{checkText(res.check)}</p>
                    )}
                    {showsCode(s) && res.preview ? (
                      <CodeResult text={res.preview} refs={refs} />
                    ) : (
                      <pre>{res.preview ? <LogText id={id} text={res.preview} /> : "(no output)"}</pre>
                    )}
                    {res.file && (
                      <button className="lkr" onClick={() => showFile(res.file)}>
                        Open the full result ({res.file})
                      </button>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}

function Composer({
  inv,
  models,
  add,
  sent,
  run,
  mayRedirect,
  cancel,
  back,
}: {
  inv: Investigation;
  models: { id: string; name: string }[];
  add: AddFiles;
  sent: () => void;
  run: Run;
  mayRedirect: boolean;
  cancel: Cancel;
  /** A message that was taken back: its text goes before what is in the box. */
  back: { text: string } | null;
}) {
  const [text, setText] = useState("");
  const [picked, setModel] = useState(inv.model_id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setModel(inv.model_id ?? ""), [inv.model_id]);
  // An admin may have switched off the model it used: what the box shows is what is sent.
  const standard = useShell().projects.data?.find((p) => p.key === inv.project_key)?.default_model?.id;
  const first = models.find((m) => m.id === standard) ?? models[0];
  const model = !models.length || models.some((m) => m.id === picked) ? picked : first.id;
  // One row, and more as the message grows; from the max-height in styles.css on it scrolls.
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "";
    if (text) el.style.height = `${el.scrollHeight}px`;
  }, [text]);
  // Files are there: say what they are.
  const withFiles = add.sources.length > 0;
  useEffect(() => {
    if (withFiles) box.current?.focus();
  }, [withFiles]);
  useEffect(() => {
    if (!back) return;
    setText((t) => [back.text, t].filter(Boolean).join("\n"));
    box.current?.focus();
  }, [back]);
  // While LUMINA works, whoever started it, or an admin, writes to it between two of its steps. Files
  // go with the next turn: they aren't put in place under the working agent.
  const working = inv.status === "running" && !run.cancelling;
  const live = working && mayRedirect && !withFiles;
  const blocked = inv.status === "preparing";
  const nothing = !text.trim() && !add.files.length;
  // One button, two actions (Siddhu, 2 Jan 2027): while LUMINA works it cancels the turn, and as soon as
  // there is something to send it sends. Whoever may not cancel always has Send.
  const cancels = cancel.can && !text.trim() && !withFiles;
  // "Ask about these lines" in a log comes here with the lines in the address.
  const [params, setParams] = useSearchParams();
  const asked = params.getAll("ask").join("\n");
  useEffect(() => {
    if (!asked) return;
    const places = asked.split("\n").map(parseCitation).filter((p) => p !== null);
    if (places.length) setText((t) => t || `About ${places.map(placeText).join(" and ")}: `);
    box.current?.focus();
    setParams({}, { replace: true });
  }, [asked, setParams]);

  async function send(e: FormEvent) {
    e.preventDefault();
    if (busy || nothing || add.wait) return;
    setBusy(true);
    setError(null);
    try {
      if (live) await api.redirect(inv.id, text.trim());
      else await api.sendMessage(inv.id, text.trim(), model || null, add.files);
      // What was typed in the meantime stays.
      setText((t) => (t.startsWith(text) ? t.slice(text.length).trimStart() : t));
      add.clear();
      sent();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function stop() {
    setBusy(true);
    setError(null);
    try {
      await api.stopAndReport(inv.id);
      sent();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="composer" onSubmit={send}>
      {working && !mayRedirect && <RedirectHint by={inv.started_by} />}
      {(error ?? cancel.error) && (
        <div className="error" role="alert">
          {error ?? cancel.error}
        </div>
      )}
      <FilesToSend add={add} />
      <div className="composer-box">
        <AddButton add={add} />
        <textarea
          ref={box}
          aria-label="Message to LUMINA"
          rows={1}
          value={text}
          disabled={blocked}
          placeholder={
            withFiles
              ? "What are these files, and what should LUMINA look for in them?"
              : live
              ? run.stop
                ? "Add something for the report…"
                : "Redirect LUMINA after this step…"
              : ACTIVE.has(inv.status)
              ? "Write to LUMINA. It reads your message after the current turn…"
              : "Ask a follow-up, add what you know, or correct a finding…"
          }
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send(e as unknown as FormEvent);
          }}
        />
        {live ? (
          <button
            type="button"
            className="ebtn rd-stop"
            title="LUMINA stops searching after its current step and writes the report with what it has"
            disabled={busy || run.stop !== ""}
            onClick={stop}
          >
            <StopIcon />
            {run.stop === "waiting" ? "Stopping…" : run.stop === "read" ? "Writing report…" : "Stop and write report"}
          </button>
        ) : (
          <select
            aria-label="Model for the next turn"
            title="Model for the next turn"
            value={model}
            onChange={(e) => setModel(e.target.value)}
          >
            {models.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        )}
        {cancels ? (
          <button
            type="button"
            className="btn-red cancels"
            aria-label={cancel.cancelling ? "Cancelling…" : "Cancel turn"}
            title="Ends this turn without a report. To send a message instead, write it in the box."
            disabled={busy || cancel.busy || cancel.cancelling}
            // The second click of a double click on Send isn't meant for Cancel.
            onClick={(e) => e.detail < 2 && cancel.ask()}
          >
            <Cross />
            <span>{cancel.cancelling ? "Cancelling…" : "Cancel"}</span>
          </button>
        ) : (
          <button
            className="btn-red"
            aria-label="Send"
            title={add.wait || "Send (Ctrl+Enter)"}
            disabled={busy || blocked || nothing || !!add.wait}
          >
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M22 2 11 13M22 2l-7 20-4-9-9-4z" />
            </svg>
            <span>Send</span>
          </button>
        )}
      </div>
    </form>
  );
}
