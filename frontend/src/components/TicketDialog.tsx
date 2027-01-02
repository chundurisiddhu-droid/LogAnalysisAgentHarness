import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  AGENT_LABELS,
  api,
  CAUSE_LABELS,
  type Attachment,
  type FileTree,
  type InvestigationBrief,
  type Limits,
  type Ticket,
  type TreeNode,
} from "../api";
import { count, fmtBytes, fmtDate, minutesAgo } from "../format";
import { isAtWork, openId, statusOf } from "../runs";
import { FileTreeView, defaultTicks, leaves, pickKey } from "./FileTree";
import { LabelChip } from "./LabelChip";
import { ReportLink } from "./ReportLink";


/** How the banner names an investigation that hasn't finished. */
const RUN_WORDS: Record<string, string> = {
  preparing: "Preparing files now",
  queued: "Waiting for the agent",
  running: "Running now",
  waiting: "Waiting for an answer",
};

export interface TicketSelection {
  commentIds: string[];
  attachmentIds: string[];
  ticks: string[];
  trees: Record<string, FileTree>;
}

/** The dialog adds attachments to an investigation that exists: no details and comments then. */
export interface Adding {
  /** When it started: attachments that came later are marked. */
  since: string;
  /** What it has already. */
  bytes: number;
  used: Set<string>;
}

const USED = "Already in the investigation";

/** The files of an attachment, those that the investigation has already locked. */
function withoutUsed(tree: FileTree, used: Set<string>): FileTree {
  const walk = (n: TreeNode): TreeNode =>
    n.type !== "file"
      ? { ...n, children: n.children.map(walk) }
      : used.has(pickKey(tree.source, tree.id, n.id))
        ? { ...n, locked: true, ticked: false, why: "excl", why_text: USED }
        : n;
  return tree.tree ? { ...tree, tree: walk(tree.tree) } : tree;
}

function finished(a: Attachment) {
  if (a.download_status === "failed") return true;
  return a.download_status === "ready" && (a.inventory_status === "ready" || a.inventory_status === "failed");
}

/** Downloaded, and looked into: its files can be ticked. */
function usable(a: Attachment) {
  return a.download_status === "ready" && a.inventory_status === "ready";
}

/** What step 2 says about the ticked attachments once none is on its way any more. */
function DownloadResult({ picked }: { picked: Attachment[] }) {
  const ok = picked.filter(usable).length;
  const all = picked.length;
  if (!all) return <span className="muted">No attachments ticked, so no files from the ticket.</span>;
  if (!ok) {
    return (
      <strong className="error">
        {all === 1 ? "The attachment" : `None of the ${all} attachments`} could{" "}
        {all === 1 ? "not " : ""}be downloaded and unpacked
      </strong>
    );
  }
  if (ok < all) {
    return (
      <strong className="error">
        Downloaded and unpacked only {ok} of {all} attachments
      </strong>
    );
  }
  return (
    <div className="ok-line">
      <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M5 12.5l4.5 4.5L19 7" stroke="currentColor" strokeWidth="2.4" fill="none" />
      </svg>
      Downloaded and unpacked {all} {all === 1 ? "attachment" : "attachments"}
    </div>
  );
}

function Tick({ on, label, disabled, onClick }: { on: boolean; label: string; disabled?: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      className={`ck${on ? " on" : ""}`}
      aria-label={label}
      aria-pressed={on}
      disabled={disabled}
      onClick={onClick}
    >
      <span className="bx">
        {on && (
          <svg width="12" height="12" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M5 12.5l4.5 4.5L19 7" stroke="#fff" strokeWidth="3" fill="none" />
          </svg>
        )}
      </span>
    </button>
  );
}

export function InvestigatedBefore({
  items,
  compact = false,
}: {
  items: InvestigationBrief[];
  compact?: boolean;
}) {
  const running = items.filter((i) => isAtWork(statusOf(i)));
  const done = items.filter((i) => !isAtWork(i.status));
  if (!items.length) return null;
  const last = done.find((i) => i.report_version) ?? done[0];
  return (
    <div className={`before${compact ? " compact" : ""}`} role="status">
      <strong>Investigated before</strong>
      {last && (
        <span>
          {fmtDate(last.created_at)} · {last.started_by} · {AGENT_LABELS[last.agent]} ·{" "}
          {last.model_name} ·{" "}
          {last.root_cause_label && last.report_version ? (
            <>
              {CAUSE_LABELS[last.agent].toLowerCase()} <LabelChip label={last.root_cause_label} />{" "}
              <span className="before-rc">{last.root_cause}</span>{" "}
              <ReportLink id={last.id} version={last.report_version}>
                Report v{last.report_version}
              </ReportLink>{" "}
              · <Link to={`/investigations/${last.id}`}>Open the investigation</Link>
              {last.files_deleted_at && " (its log files are deleted)"}
            </>
          ) : (
            <>
              {last.status}, no report. <Link to={`/investigations/${last.id}`}>Open</Link>
            </>
          )}
        </span>
      )}
      {running.map((r) => (
        <span key={r.id} className="run">
          {RUN_WORDS[statusOf(r)] ?? "Running now"}:{" "}
          {r.run_group ? "another run of it" : `${r.started_by}, started ${minutesAgo(r.created_at)}`}.{" "}
          <Link to={`/investigations/${openId(r)}`}>Watch</Link>
        </span>
      ))}
    </div>
  );
}

/** Step 1: details, comments, attachments to download. Step 2: files to use. */
export function TicketDialog({
  ticket: first,
  projectName,
  trackerLabel,
  ownBytes,
  limits,
  initial,
  startStep,
  adding,
  onClose,
  onComplete,
}: {
  ticket: Ticket;
  projectName: string;
  trackerLabel: string;
  ownBytes: number;
  limits: Limits;
  initial: TicketSelection | null;
  startStep: 1 | 2;
  adding?: Adding;
  onClose: () => void;
  onComplete: (selection: TicketSelection, ticket: Ticket) => void;
}) {
  const [ticket, setTicket] = useState(first);
  const [step, setStep] = useState<1 | 2>(startStep);
  const [comments, setComments] = useState(() => new Set(initial?.commentIds ?? []));
  const [allComments, setAllComments] = useState(false);
  const usedIn = (a: Attachment) =>
    adding ? [...adding.used].filter((k) => k.startsWith(pickKey("attachment", a.id, ""))).length : 0;
  const isUsed = (a: Attachment) => !!adding?.used.has(pickKey("attachment", a.id, ""));
  const isNew = (a: Attachment) => !!adding && !!a.created && Date.parse(a.created) > Date.parse(adding.since);
  const [atts, setAtts] = useState(
    () =>
      new Set(
        initial?.attachmentIds ??
          first.attachments
            .filter((a) => a.suggested && !a.locked && (!adding || (isNew(a) && !usedIn(a))))
            .map((a) => a.id),
      ),
  );
  const [trees, setTrees] = useState<Record<string, FileTree>>(initial?.trees ?? {});
  const [ticks, setTicks] = useState(() => new Set(initial?.ticks ?? []));
  const seeded = useRef(new Set(Object.keys(initial?.trees ?? {})));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const picked = ticket.attachments.filter((a) => atts.has(a.id));
  const pending = picked.filter((a) => !finished(a));
  const toDownload = picked.filter((a) => a.download_status !== "ready");

  // While on step 2: follow the downloads and load each file tree once it is ready.
  useEffect(() => {
    if (step !== 2) return;
    let live = true;
    const tick = async () => {
      try {
        const fresh = pending.length ? await api.ticket(ticket.id) : ticket;
        if (!live) return;
        if (pending.length) setTicket(fresh);
        for (const a of fresh.attachments) {
          if (!atts.has(a.id) || trees[a.id]?.state === "ready") continue;
          if (a.download_status === "ready" && a.inventory_status === "ready") {
            const whole = await api.attachmentTree(a.id);
            const tree = adding ? withoutUsed(whole, adding.used) : whole;
            if (!live) return;
            setTrees((t) => ({ ...t, [a.id]: tree }));
            if (!seeded.current.has(a.id)) {
              seeded.current.add(a.id);
              setTicks((prev) => new Set([...prev, ...defaultTicks(tree)]));
            }
          }
        }
      } catch (e) {
        if (live) setError((e as Error).message);
      }
    };
    tick();
    const timer = window.setInterval(tick, 1200);
    return () => {
      live = false;
      window.clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, pending.length, ticket.id, Object.keys(trees).join(",")]);

  async function download() {
    setBusy(true);
    setError(null);
    try {
      if (toDownload.length) {
        setTicket(await api.download(ticket.id, toDownload.map((a) => a.id)));
      }
      setStep(2);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const visibleTrees = picked.map((a) => trees[a.id]).filter((t): t is FileTree => !!t?.tree);
  const leafByKey = useMemo(() => {
    const map = new Map<string, number>();
    for (const t of visibleTrees) {
      if (!t.tree) continue;
      for (const l of leaves(t.tree)) map.set(pickKey(t.source, t.id, l.id), l.size);
    }
    return map;
  }, [visibleTrees]);
  const selected = [...ticks].filter((k) => leafByKey.has(k));
  const selBytes = selected.reduce((sum, k) => sum + (leafByKey.get(k) ?? 0), 0);
  const total = selBytes + ownBytes + (adding?.bytes ?? 0);
  const over = total > limits.max_investigation_bytes;
  const pct = Math.min(100, Math.round((total / limits.max_investigation_bytes) * 100));
  const shownComments = allComments ? ticket.comments : ticket.comments.slice(0, 4);
  const dlBytes = toDownload.reduce((s, a) => s + (a.size ?? 0), 0);
  const external = ticket.url.startsWith("http");

  function complete() {
    const keep = new Set(picked.map((a) => a.id));
    onComplete(
      {
        commentIds: [...comments],
        attachmentIds: [...atts],
        ticks: selected,
        trees: Object.fromEntries(Object.entries(trees).filter(([id]) => keep.has(id))),
      },
      ticket,
    );
  }

  return (
    <div className="tdlg-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="tdlg-h"
        className="tdlg"
        style={{ maxWidth: step === 1 && !adding ? 1180 : 1000 }}
      >
        <div className="tdlg-head">
          <div className="tdlg-title">
            <div>
              <div className="mono tdlg-key">{ticket.key}</div>
              <h2 id="tdlg-h">{ticket.summary || "(no summary)"}</h2>
            </div>
            <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
              {external ? (
                <a href={ticket.url} target="_blank" rel="noreferrer" className="tdlg-open">
                  Open in {trackerLabel}
                </a>
              ) : (
                <span className="muted" style={{ fontSize: 13 }}>
                  Demo ticket
                </span>
              )}
              <button type="button" className="x" aria-label="Close" onClick={onClose}>
                <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="2" />
                </svg>
              </button>
            </div>
          </div>
          <ol className="steps" aria-label="Steps">
            <li className={`step ${step === 1 ? "on" : "done"}`}>
              <span className="n">{step === 1 ? "1" : "✓"}</span>
              {adding ? "Attachments" : "Ticket and attachments"}
            </li>
            <li aria-hidden="true" className="step-line" />
            <li className={`step${step === 2 ? " on" : ""}`}>
              <span className="n">2</span>
              {adding ? "Files to add" : "Files to use"}
            </li>
          </ol>
        </div>

        {step === 1 ? (
          <>
            <div className="tdlg-body">
              {!adding && <InvestigatedBefore items={ticket.investigations} />}
              <div className={adding ? "tdlg-cols one" : "tdlg-cols"}>
                {!adding && <div className="tdlg-left">
                  <section aria-labelledby="h-d" className="tsec">
                    <h3 id="h-d">Details</h3>
                    <div className="facts">
                      <span>
                        Status <strong>{ticket.status || "-"}</strong>
                      </span>
                      <span>
                        Priority <strong>{ticket.priority || "-"}</strong>
                      </span>
                      <span>
                        Component <strong>{ticket.component || "-"}</strong>
                      </span>
                      <span>
                        Reporter <strong>{ticket.reporter || "-"}</strong>
                      </span>
                      <span>
                        Created <strong>{fmtDate(ticket.created) || "-"}</strong>
                      </span>
                    </div>
                    <p className="desc">{ticket.description || "No description."}</p>
                  </section>
                  <section aria-labelledby="h-c" className="tsec grow">
                    <div className="tsec-h">
                      <h3 id="h-c">
                        Comments ({ticket.comments.length}){" "}
                        <span className="muted">· {comments.size} ticked to send to the agent</span>
                      </h3>
                      <div style={{ display: "flex", gap: 6 }}>
                        <button
                          type="button"
                          className="ebtn sm"
                          onClick={() => setComments(new Set(ticket.comments.map((c) => c.id)))}
                        >
                          Tick all
                        </button>
                        <button type="button" className="ebtn sm" onClick={() => setComments(new Set())}>
                          Tick none
                        </button>
                      </div>
                    </div>
                    <div className="tlist">
                      {shownComments.map((c) => (
                        <div key={c.id} className="crow">
                          <Tick
                            on={comments.has(c.id)}
                            label={`${comments.has(c.id) ? "Untick" : "Tick"} comment by ${c.author}`}
                            onClick={() => {
                              const next = new Set(comments);
                              if (next.has(c.id)) next.delete(c.id);
                              else next.add(c.id);
                              setComments(next);
                            }}
                          />
                          <div style={{ paddingTop: 5 }}>
                            <div className="cwho">
                              {c.author || "Unknown"} <span className="muted">· {fmtDate(c.created)}</span>
                              {c.by_lumina && (
                                <span className="cwho-l" title="LUMINA posted the summary of an earlier report. It is no new observation.">
                                  Summary from LUMINA
                                </span>
                              )}
                            </div>
                            <div className="cbody">{c.body}</div>
                          </div>
                        </div>
                      ))}
                      {!ticket.comments.length && <div className="muted pad">No comments.</div>}
                      {ticket.comments.length > 4 && !allComments && (
                        <div className="pad">
                          <button type="button" className="elk" onClick={() => setAllComments(true)}>
                            Show {ticket.comments.length - 4} more comments
                          </button>
                        </div>
                      )}
                    </div>
                  </section>
                </div>}
                <section aria-labelledby="h-a" className="tsec tdlg-right">
                  <div className="tsec-h">
                    <h3 id="h-a">Attachments ({ticket.attachments.length})</h3>
                    <span className="muted" style={{ fontSize: 13 }}>
                      Tick the ones to download. Archives are unpacked after download.
                    </span>
                  </div>
                  <div className="tlist">
                    {ticket.attachments.map((a) => {
                      const on = atts.has(a.id);
                      const isZip = a.tag === "Archive";
                      return (
                        <div key={a.id} className="arow">
                          <Tick
                            on={on}
                            label={`${on ? "Untick" : "Tick"} ${a.filename}`}
                            disabled={a.locked || isUsed(a)}
                            onClick={() => {
                              const next = new Set(atts);
                              if (next.has(a.id)) next.delete(a.id);
                              else next.add(a.id);
                              setAtts(next);
                            }}
                          />
                          <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" className="ki">
                            <path
                              d={isZip ? "M4 4h16v16H4zM10 4v4h4V4M10 10h4M10 13h4" : "M6 3h9l4 4v14H6zM14 3v5h5"}
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="1.6"
                            />
                          </svg>
                          <div className="trow-n">
                            <span className={`nm${on ? "" : " dim"}`}>{a.filename}</span>
                            <span className="note" title={a.parts.join(", ") || undefined}>
                              {usedIn(a) > 0
                                ? isUsed(a)
                                  ? USED
                                  : `${count(usedIn(a), "file")} of it in the investigation already`
                                : a.download_status === "ready"
                                ? "Downloaded before"
                                : a.download_status === "failed"
                                  ? `Download failed: ${a.download_error}`
                                  : a.parts.length
                                    ? `Split zip, all ${a.parts.length} parts are downloaded together`
                                    : a.mime_type || "File"}
                            </span>
                          </div>
                          {isNew(a) && <span className="wtag log">New since the start</span>}
                          <span className={`wtag ${a.tag_why === "archive" ? "name" : a.tag_why}`}>{a.tag}</span>
                          <span className="sz">{fmtBytes(a.size)}</span>
                        </div>
                      );
                    })}
                    {!ticket.attachments.length && <div className="muted pad">No attachments.</div>}
                  </div>
                </section>
              </div>
            </div>
            <div className="tdlg-foot">
              <span style={{ fontSize: 14 }}>
                <strong>{picked.length} {picked.length === 1 ? "attachment" : "attachments"}</strong> ·{" "}
                {toDownload.length ? `${fmtBytes(dlBytes)} to download` : "nothing new to download"}
              </span>
              {error && <span className="error">{error}</span>}
              <div style={{ display: "flex", gap: 8 }}>
                <button type="button" className="ebtn" onClick={onClose}>
                  Cancel
                </button>
                <button
                  type="button"
                  className="ebtn red"
                  disabled={busy || (!!adding && !picked.length)}
                  onClick={download}
                >
                  {toDownload.length ? "Download and unpack" : adding ? "Next: files to add" : "Next: files to use"}
                </button>
              </div>
            </div>
          </>
        ) : (
          <>
            <div className="tdlg-body" style={{ gap: 10 }}>
              {pending.length ? (
                <div className="dl-list" aria-live="polite">
                  {pending.map((a) => (
                    <div key={a.id} className="dl">
                      <span className="mono">{a.filename}</span>
                      <span className="muted">
                        {a.download_status === "ready"
                          ? "Looking inside…"
                          : a.download_status === "queued"
                            ? "Waiting to download…"
                            : `Downloading ${fmtBytes(a.bytes_done)} of ${fmtBytes(a.size)}`}
                      </span>
                      <div className="bar">
                        <div
                          style={{
                            width: `${a.download_status === "ready" ? 100 : a.size ? Math.round((a.bytes_done / a.size) * 100) : 10}%`,
                          }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <DownloadResult picked={picked} />
              )}
              {picked
                .filter((a) => a.download_status === "failed" || a.inventory_status === "failed")
                .map((a) => (
                  <div key={a.id} className="error">
                    {a.filename}: {a.download_error || a.inventory_error || "failed"}
                  </div>
                ))}
              {(pending.length > 0 || picked.some(usable)) && (
                <>
                  <p style={{ margin: 0, fontSize: 14, color: "#3a3a3a", lineHeight: 1.55 }}>
                    Files that match {projectName}'s rules, or that look like logs from their first
                    lines, are ticked for you. Tick or untick anything. Only ticked files go to the
                    agent.
                  </p>
                  <div className="legend">
                    Why a file is ticked: <span className="wtag name">Name rule</span>
                    <span className="wtag log">Looks like a log</span>
                    <span className="wtag excl">Excluded by rule</span>
                    <span className="wtag none">Not matched</span>
                    <span className="wtag later">Planned for later</span>
                  </div>
                </>
              )}
              {visibleTrees.length > 0 && (
                <FileTreeView
                  trees={visibleTrees}
                  ticked={ticks}
                  onChange={setTicks}
                  label="Downloaded files"
                />
              )}
              {error && <div className="error">{error}</div>}
            </div>
            <div className="tdlg-foot">
              <div className="sel">
                <span style={{ fontSize: 14 }}>
                  <strong>{selected.length === 1 ? "1 file" : `${selected.length} files`} ticked</strong> · {fmtBytes(selBytes)} after
                  unpacking
                  {ownBytes > 0 && <> · {fmtBytes(ownBytes)} of your own files</>}
                  {adding && adding.bytes > 0 && <> · {fmtBytes(adding.bytes)} in the investigation already</>}
                </span>
                <div className="bar big">
                  <div style={{ width: `${pct}%`, background: over ? "#a81f1f" : "#1f6e35" }} />
                </div>
                <span style={{ fontSize: 12.5 }} className={over ? "error" : "muted"}>
                  Limit: {fmtBytes(limits.max_investigation_bytes)} per investigation
                  {adding ? " with what it has" : " with your own files"}, {fmtBytes(limits.max_file_bytes)} per file
                </span>
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <button type="button" className="ebtn" onClick={() => setStep(1)}>
                  Back
                </button>
                <button
                  type="button"
                  className="ebtn red"
                  disabled={pending.length > 0 || over || (!!adding && !selected.length)}
                  onClick={complete}
                >
                  {adding ? "Add to the message" : "Complete"}
                </button>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
