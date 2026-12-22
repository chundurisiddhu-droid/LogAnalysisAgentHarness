import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AGENT_LABELS, CAUSE_LABELS, api, type Investigation, type TraceEvent } from "../api";
import { useShell } from "../components/AppShell";
import { DeleteInvestigation } from "../components/DeleteInvestigation";
import { GraphLine } from "../components/GraphLine";
import { StatusChip } from "../components/InvestigationsTable";
import { LabelChip } from "../components/LabelChip";
import { Md } from "../components/Md";
import { QuestionForm } from "../components/QuestionForm";
import { ReportLink } from "../components/ReportLink";
import { money, RunPanels, type PanelTab } from "../components/RunPanels";
import { fmtBytes, fmtDate, fmtWhen } from "../format";
import { getUserName } from "../identity";
import {
  argSummary,
  buildFeed,
  checkChip,
  checkText,
  compactionText,
  type ActivityBlock,
  type FeedItem,
} from "../trace";
import { useAsync } from "../useAsync";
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
]);

/** One investigation: the conversation with the agent, its activity, and its panels. */
export function InvestigationPage() {
  const { id = "" } = useParams();
  const inv = useAsync(() => api.investigation(id), [id]);
  const models = useAsync(api.models);
  const { reloadInvestigations } = useShell();
  const navigate = useNavigate();
  const [notesVersion, setNotesVersion] = useState(0);
  const [usageVersion, setUsageVersion] = useState(0);
  const [treeVersion, setTreeVersion] = useState(0);
  const [tab, setTab] = useState<PanelTab>("plan");
  const [openFile, setOpenFile] = useState<string | null>(null);

  const onEvent = (e: TraceEvent) => {
    if (RELOAD_ON.has(e.kind)) {
      inv.reload();
      if (e.kind === "turn_finished" || e.kind === "turn_started") reloadInvestigations();
    }
    if (e.kind === "notes") setNotesVersion((v) => v + 1);
    if (e.kind === "model_call") setUsageVersion((v) => v + 1);
    if (e.kind === "fault_tree") setTreeVersion((v) => v + 1);
  };
  const trace = useTrace(id, onEvent);
  const feed = useMemo(() => buildFeed(trace.events), [trace.events]);

  // While preparing, nothing is in the trace yet: poll until the first turn is queued.
  const preparing = inv.data?.status === "preparing";
  useEffect(() => {
    if (!preparing) return;
    const timer = window.setInterval(inv.reload, 1500);
    return () => window.clearInterval(timer);
  }, [preparing, inv.reload]);

  if (!inv.data) {
    return (
      <main className="page">
        {inv.error ? <div className="notice">{inv.error}</div> : <p className="muted">Loading…</p>}
      </main>
    );
  }
  const i = inv.data;
  const totals = feed.totals ?? {
    cost: i.cost,
    cost_missing: i.cost_missing,
    input_tokens: i.input_tokens,
    output_tokens: i.output_tokens,
  };
  const showFile = (path: string) => {
    setOpenFile(path);
    setTab("files");
  };

  return (
    <main className="page inv-page">
      <div className="page-head">
        <div style={{ minWidth: 0 }}>
          <div className="mono" style={{ fontSize: 13, color: "var(--red)", fontWeight: 500 }}>
            {i.ticket_key ?? (i.file_count ? "Local files" : "No ticket")} · {i.project_name}
            {i.ticket_url?.startsWith("http") && (
              <>
                {" "}
                · <a href={i.ticket_url}>ticket</a>
              </>
            )}
          </div>
          <h1 className="inv-title" title={i.title}>{i.title}</h1>
          <p>
            Started by <strong style={{ color: "var(--ink)" }}>{i.started_by}</strong>
            {i.started_via === "mcp" && " via MCP"} · {fmtWhen(i.created_at)}{" "}
            · <span className="tag-ag">{AGENT_LABELS[i.agent]}</span> · {i.model_name} ·{" "}
            {i.file_count ? `${i.file_count} files, ${fmtBytes(i.input_bytes)}` : "no log files"} · <GraphLine graph={i.graph} />
          </p>
        </div>
        <div className="inv-actions">
          <span className="inv-cost" title="Cost and tokens so far, updated after every model call">
            <strong className="mono">{money(totals.cost)}</strong>
            {totals.cost_missing && " *"}
            <span className="muted mono">
              {" "}
              · {(totals.input_tokens / 1000).toFixed(1)}k in · {(totals.output_tokens / 1000).toFixed(1)}k out
            </span>
          </span>
          <StatusChip status={i.status} />
          <RunButtons inv={i} reload={inv.reload} />
          {i.report_version && (
            <ReportLink className="ebtn dark" id={i.id} version={i.report_version}>
              Open report v{i.report_version}
            </ReportLink>
          )}
          <DeleteInvestigation
            inv={i}
            onDeleted={(mode) => {
              reloadInvestigations();
              if (mode === "all") navigate("/investigations");
              else inv.reload();
            }}
          />
        </div>
      </div>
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
          , with the agent setup {(i.test_setup ?? "draft").replace(/ \(test run\)$/, "")}. It
          isn't in the lists, the dashboard or the stats.
        </div>
      )}
      <div className="run-grid">
        <Conversation
          inv={i}
          items={feed.items}
          traceError={trace.error}
          models={models.data ?? []}
          reload={inv.reload}
          showFile={showFile}
        />
        <RunPanels
          id={id}
          feed={feed}
          tab={tab}
          setTab={setTab}
          notesVersion={notesVersion}
          usageVersion={usageVersion}
          openFile={openFile}
          setOpenFile={setOpenFile}
          fta={i.agent !== "rca"}
          treeVersion={treeVersion}
        />
      </div>
    </main>
  );
}

function RunButtons({ inv, reload }: { inv: Investigation; reload: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      {error && (
        <span className="error" role="alert">
          {error}
        </span>
      )}
      {ACTIVE.has(inv.status) && (
        <button className="ebtn" disabled={busy} onClick={() => run(() => api.cancel(inv.id))}>
          Cancel
        </button>
      )}
      {(inv.status === "failed" || inv.status === "cancelled") && !inv.files_deleted_at && (
        <button className="ebtn" disabled={busy} onClick={() => run(() => api.retry(inv.id, null))}>
          Try again
        </button>
      )}
      {inv.agent === "rca" && !inv.test_run && !inv.files_deleted_at && !ACTIVE.has(inv.status) && inv.status !== "preparing" && (
        <button
          className="ebtn"
          disabled={busy}
          title="Adds a fault tree: the next turn builds it from what the agent found, and the next report is RCA + FTA. This can't be undone."
          onClick={() => {
            if (window.confirm("Add a fault tree (FTA) to this investigation? It becomes RCA + FTA for good.")) {
              run(() => api.addFta(inv.id, null));
            }
          }}
        >
          Add FTA
        </button>
      )}
    </>
  );
}

function Conversation({
  inv,
  items,
  traceError,
  models,
  reload,
  showFile,
}: {
  inv: Investigation;
  items: FeedItem[];
  traceError: string | null;
  models: { id: string; name: string }[];
  reload: () => void;
  showFile: (path: string) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  useEffect(() => {
    const el = box.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [items, inv.status, inv.question]);

  const lastActivity = [...items].reverse().find((x) => x.type === "activity") as ActivityBlock | undefined;
  const mcpTurns = new Set(inv.turns.filter((t) => t.channel === "mcp").map((t) => t.number));
  return (
    <section className="ecard convo" aria-label="Conversation with LUMINA">
      <div
        className="convo-feed"
        ref={box}
        onScroll={(e) => {
          const el = e.currentTarget;
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
        }}
        aria-live="polite"
      >
        <StartCard inv={inv} />
        {traceError && <div className="error">{traceError}</div>}
        {items.map((it) => (
          <FeedRow
            key={it.key}
            item={it}
            open={it === lastActivity && !it.done}
            showFile={showFile}
            mcpTurns={mcpTurns}
            cause={CAUSE_LABELS[inv.agent]}
          />
        ))}
        <Working inv={inv} />
      </div>
      {inv.files_deleted_at ? (
        <div className="composer composer-off">
          <span className="muted">This investigation can't be continued: its log files are deleted.</span>
          {!inv.test_run && (
            <Link className="ebtn sm" to={`/new?project=${inv.project_key}`}>
              New investigation
            </Link>
          )}
        </div>
      ) : inv.question ? (
        <QuestionForm investigationId={inv.id} card={inv.question} onDone={reload} />
      ) : (
        <Composer inv={inv} models={models} reload={reload} />
      )}
    </section>
  );
}

/** "3 input files (1.2 MB, 2 ticket comments)", or that it started without logs (FTA). */
function inputsText(inv: Investigation) {
  const comments = inv.comment_ids.length ? `${inv.comment_ids.length} ticket comments` : "";
  const extra = [inv.file_count ? fmtBytes(inv.input_bytes) : "", comments].filter(Boolean).join(", ");
  return `${inv.file_count ? `${inv.file_count} input files` : "No log files"}${extra && ` (${extra})`}`;
}

function StartCard({ inv }: { inv: Investigation }) {
  return (
    <div className="msg user start">
      <div className="msg-h">
        <strong>{inv.started_by}</strong>
        <span className="muted">
          started the investigation{inv.started_via === "mcp" ? " from an MCP client" : ""} ·{" "}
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
      </p>
    </div>
  );
}

function Working({ inv }: { inv: Investigation }) {
  const text: Record<string, string> = {
    preparing: "Preparing the input files…",
    queued: "Waiting for a free agent slot…",
    running: "LUMINA is working…",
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
  open,
  showFile,
  mcpTurns,
  cause,
}: {
  item: FeedItem;
  open: boolean;
  showFile: (path: string) => void;
  mcpTurns: Set<number>;
  cause: string;
}) {
  switch (item.type) {
    case "user":
      return (
        <div className="msg user">
          <div className="msg-h">
            <strong>{item.author}</strong>
            <span className="muted">{fmtWhen(item.at)}</span>
          </div>
          <p className="msg-t">{item.text}</p>
        </div>
      );
    case "agent":
      return (
        <div className="msg agent">
          <div className="msg-h">
            <strong>LUMINA</strong>
            <span className="muted">{fmtWhen(item.at)}</span>
          </div>
          <Md text={item.text} />
        </div>
      );
    case "activity":
      return <Activity block={item} open={open} showFile={showFile} viaMcp={mcpTurns.has(item.turnNumber)} />;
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
                      .join(" — ") || "(no answer)"}
                  </div>
                )}
              </li>
            ))}
          </ul>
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
    case "note":
      return <div className="endnote">{item.text}</div>;
    case "report":
      return <ReportCard item={item} cause={cause} />;
  }
}

function ReportCard({ item, cause }: { item: Extract<FeedItem, { type: "report" }>; cause: string }) {
  const { id = "" } = useParams();
  return (
    <div className="msg agent rcard">
      <div className="msg-h">
        <strong>Report v{item.version}</strong>
        <span className="muted">{fmtWhen(item.at)}</span>
      </div>
      <div className="rcard-rc">
        <LabelChip label={item.label} prefix={cause} />
        <span>{item.rootCause}</span>
      </div>
      <div className="rcard-sum">
        <Md text={item.summary} />
      </div>
      <ReportLink className="ebtn sm" id={id} version={item.version}>
        Open report v{item.version}
      </ReportLink>
    </div>
  );
}

function Activity({
  block,
  open: startOpen,
  showFile,
  viaMcp,
}: {
  block: ActivityBlock;
  open: boolean;
  showFile: (path: string) => void;
  viaMcp: boolean;
}) {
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
              <li key={`n${s.n}`} className={`act-tool${res?.error ? " err" : ""}${res ? "" : " run"}`}>
                <button
                  className="act-tool-h"
                  aria-expanded={ex}
                  onClick={() =>
                    setExpanded((prev) => {
                      const next = new Set(prev);
                      if (next.has(s.n)) next.delete(s.n);
                      else next.add(s.n);
                      return next;
                    })
                  }
                >
                  <span className="mono act-n">#{s.n}</span>
                  {s.agent && <span className="act-agent">{s.agent}</span>}
                  <span className="mono act-name">{s.name}</span>
                  <span className="mono act-args" title={argSummary(s.name, s.args)}>
                    {argSummary(s.name, s.args)}
                  </span>
                  <span className="muted act-meta">
                    {checkChip(s) && <span className="act-chip">{checkChip(s)}</span>}
                    {res ? `${res.error ? "error · " : ""}${(res.tokens ?? 0).toLocaleString()} tok · ${res.ms} ms` : "running…"}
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
                    <pre>{res.preview || "(no output)"}</pre>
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
  reload,
}: {
  inv: Investigation;
  models: { id: string; name: string }[];
  reload: () => void;
}) {
  const [text, setText] = useState("");
  const [model, setModel] = useState(inv.model_id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setModel(inv.model_id ?? ""), [inv.model_id]);
  const blocked = inv.status === "preparing";

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await api.sendMessage(inv.id, text.trim(), model || null);
      setText("");
      reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="composer" onSubmit={send}>
      <textarea
        aria-label="Message to LUMINA"
        rows={2}
        value={text}
        disabled={blocked}
        placeholder={
          ACTIVE.has(inv.status)
            ? "Write to LUMINA. It reads your message after the current turn…"
            : "Ask a follow-up, add what you know, or correct a finding…"
        }
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send(e as unknown as FormEvent);
        }}
      />
      <div className="composer-f">
        {error && <span className="error">{error}</span>}
        <span className="muted composer-who">as {getUserName()}</span>
        <select aria-label="Model for the next turn" value={model} onChange={(e) => setModel(e.target.value)}>
          {models.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
            </option>
          ))}
        </select>
        <button className="btn-red" disabled={busy || blocked || !text.trim()}>
          Send
        </button>
      </div>
    </form>
  );
}
