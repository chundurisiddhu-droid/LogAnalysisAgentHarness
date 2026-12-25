import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  AGENT_LABELS,
  api,
  CAUSE_LABELS,
  DISPOSITION_TEXT,
  EVENT_LABEL_TEXT,
  LABEL_TEXT,
  type Disposition,
  type EvidenceLabel,
  type Report,
  type ReportBrief,
  type ReviewChange,
  type ReviewItem,
} from "../api";
import { ReportFeedback } from "../components/Feedback";
import { LabelChip } from "../components/LabelChip";
import { LogPanel } from "../components/LogPanel";
import { DoneIcon, PostDialog, UpIcon } from "../components/PostToTicket";
import { ReportFrame } from "../components/ReportFrame";
import { copyText } from "../copyText";
import { fmtDate, fmtWhen } from "../format";
import { logPage, type LogPlace } from "../logPlace";
import type { LogClick } from "../reportLinks";
import { useAsync } from "../useAsync";

/** One report version in a browser tab of its own: only the report, in the look it was made in
 * (Siddhu, 22 and 23 Dec), and a small button that opens the review, the other versions and the
 * downloads next to it. Another asks if the root cause was right. A click on a cited line opens the log
 * below it. */
export function ReportPage() {
  const { id = "", version: v } = useParams();
  const wanted = Number(v ?? 0) || 0; // 0 = the latest
  const inv = useAsync(() => api.investigation(id), [id]);
  const report = useAsync(() => api.report(id, wanted), [id, wanted]);
  const [html, setHtml] = useState<string | null>(null);
  const [htmlError, setHtmlError] = useState<string | null>(null);
  const [viewsTick, setViewsTick] = useState(0);
  const [open, setOpen] = useState(false);
  const [sent, setSent] = useState(false);
  const [posting, setPosting] = useState(false);
  const [log, setLog] = useState<LogPlace | null>(null);
  const [logGone, setLogGone] = useState(false);
  const onLog = useCallback(({ place, here }: LogClick) => {
    if (here) setLog(place);
    setLogGone(!here);
  }, []);
  const version = report.data?.version ?? 0;

  useEffect(() => {
    if (!version) return;
    let live = true;
    setHtml(null);
    setHtmlError(null);
    api
      .reportHtml(id, version)
      .then((h) => {
        if (live) {
          setHtml(h);
          setViewsTick((t) => t + 1);
        }
      })
      .catch((e: Error) => live && setHtmlError(e.message));
    return () => {
      live = false;
    };
  }, [id, version]);

  const reports = inv.data?.reports ?? [];
  const latest = reports.length ? reports[reports.length - 1].version : version;
  const name = inv.data ? (inv.data.ticket_key ?? inv.data.title) : "";
  useEffect(() => {
    if (!name || !version) return;
    const before = document.title;
    document.title = `${name} · Report v${version}`;
    return () => {
      document.title = before;
    };
  }, [name, version]);

  // After a review was sent, look for the version the agent makes from it.
  const reloadInv = inv.reload;
  useEffect(() => {
    if (!sent || latest > version) return;
    const timer = window.setInterval(reloadInv, 10_000);
    return () => window.clearInterval(timer);
  }, [sent, latest, version, reloadInv]);
  useEffect(() => setSent(false), [version]);

  if (!report.data || !inv.data) {
    const error = report.error ?? inv.error;
    return (
      <main className="page">
        {error ? (
          <>
            <div className="notice">{error}</div>
            <p>
              <Link to={`/investigations/${id}`}>Open the investigation</Link>
            </p>
          </>
        ) : (
          <p className="muted">Loading…</p>
        )}
      </main>
    );
  }
  const r = report.data;
  const i = inv.data;
  const newer = latest > r.version;
  const file = `lumina-${i.ticket_key ?? i.project_key}-v${r.version}`;
  const counted = () => setViewsTick((t) => t + 1);

  return (
    <div className="rw">
      <main className="rw-main" aria-label={`Report v${r.version}`}>
        {r.graph_replaced && (
          <div className="banner-old" role="note">
            {r.graph_replaced}
          </div>
        )}
        {htmlError && <div className="error pad">{htmlError}</div>}
        {html === null && !htmlError && <p className="muted pad">Loading the report…</p>}
        {logGone && i.files_deleted_at && (
          <div className="banner-old rw-gone" role="status">
            <span>
              The log files of this investigation were deleted on {fmtDate(i.files_deleted_at)} by {i.files_deleted_by}.
              You see the copy of the cited lines that the report keeps.
            </span>
            <button className="lkr" onClick={() => setLogGone(false)}>
              Close
            </button>
          </div>
        )}
        <div className="rw-doc">
          {html !== null && (
            <ReportFrame
              title={`Report v${r.version}`}
              html={html}
              scripts={r.scripts}
              logPage={window.location.origin + logPage(id)}
              logsGone={!!i.files_deleted_at}
              onLog={onLog}
            />
          )}
          <div className="rw-pills">
            {!i.test_run && <ReportFeedback id={id} name={name} version={r.version} agent={r.agent} />}
            {!open && <PostPill report={r} onClick={() => setPosting(true)} />}
            {!open && (
              <button
                className="rw-open"
                onClick={() => setOpen(true)}
                title="Review this report, see other versions, download it"
              >
                Review{newer && <span className="rw-newer">v{latest} is newer</span>}
              </button>
            )}
          </div>
        </div>
        {log && <LogPanel id={id} place={log} close={() => setLog(null)} />}
        {posting && (
          <PostDialog
            id={id}
            version={r.version}
            onClose={() => setPosting(false)}
            onPosted={() => {
              setPosting(false);
              report.reload();
            }}
          />
        )}
      </main>
      {/* Stays in the page when it is closed, so a half-written review isn't lost. */}
      <aside className="rw-side" aria-label="Review" hidden={!open}>
        <div className="rw-h">
          <div className="rw-h1">
            <h2 title={i.title}>{i.title}</h2>
            <button className="lk" onClick={() => setOpen(false)}>
              Close
            </button>
          </div>
          <p className="muted">
            <span className="mono">{i.ticket_key ?? (i.file_count ? "Local files" : "No ticket")}</span> · {i.project_name} ·{" "}
            {AGENT_LABELS[r.agent]} · {r.model_name} · turn {r.turn_number}, asked by {r.requested_by}
            {r.graph_label && <> · code graph {r.graph_label.split(" · commit")[0]}</>}
          </p>
          <VersionPicker id={id} reports={reports} version={r.version} cause={CAUSE_LABELS[r.agent]} />
          <div className="rw-acts">
            <CopyLink id={id} version={r.version} />
            <DownloadButton id={id} version={r.version} name={`${file}.html`} onDone={counted} />
            {r.content.fault_tree && (
              <TreeDownload id={id} version={r.version} name={`${file}-fault-tree.json`} onDone={counted} />
            )}
            <Link className="ebtn sm" to={`/investigations/${id}`}>
              Investigation
            </Link>
          </div>
        </div>
        {sent ? (
          <div className="rw-sent" role="status">
            <h2>Sent to the agent</h2>
            <p>
              It checks your review against the evidence and writes the next version.{" "}
              {newer ? "The next version is ready." : "This page says so when it is ready."}
            </p>
            {newer ? (
              <Link className="btn-red" to={`/investigations/${id}/report/${latest}`}>
                Open v{latest}
              </Link>
            ) : (
              <Link className="ebtn" to={`/investigations/${id}`}>
                Watch it in the investigation
              </Link>
            )}
          </div>
        ) : (
          <ReviewForm
            report={r}
            investigationId={id}
            isLatest={!newer}
            latest={latest}
            onSent={() => setSent(true)}
            blocked={
              i.files_deleted_at
                ? "The log files of this investigation are deleted, so LUMINA can't revise the report."
                : i.question
                  ? "Answer or skip the agent's question first."
                  : null
            }
          />
        )}
        <Views id={id} version={r.version} tick={viewsTick} />
      </aside>
    </div>
  );
}

/** Post the summary to the ticket, or where it is in the ticket. */
function PostPill({ report, onClick }: { report: Report; onClick: () => void }) {
  const post = report.posted;
  const done = post && post.state !== "unsure";
  const text = done ? (
    <>
      <DoneIcon size={17} />
      Posted to {post.tracker}
    </>
  ) : (
    <>
      <UpIcon size={16} />
      Post to {report.post_to}
    </>
  );
  if (report.post_to) {
    const title = done
      ? `Posted by ${post.posted_by}, ${fmtWhen(post.posted_at)}`
      : `Adds the summary to the ${report.post_to} ticket as a comment. You see it first.`;
    return (
      <button className="rw-open light" onClick={onClick} title={title}>
        {text}
      </button>
    );
  }
  // An older version, or the switch is off by now: only where it is.
  if (!done || !post.url) return null;
  return (
    <a className="rw-open light" href={post.url} target="_blank" rel="noreferrer">
      {text}
    </a>
  );
}

function VersionPicker({
  id,
  reports,
  version,
  cause,
}: {
  id: string;
  reports: ReportBrief[];
  version: number;
  cause: string;
}) {
  const navigate = useNavigate();
  return (
    <select
      aria-label="Report version"
      className="vsel"
      value={version}
      onChange={(e) => navigate(`/investigations/${id}/report/${e.target.value}`)}
    >
      {[...reports].reverse().map((b, n) => (
        <option key={b.version} value={b.version}>
          v{b.version}
          {n === 0 ? " (latest)" : ""} · {cause.toLowerCase()} {LABEL_TEXT[b.label]} · {fmtWhen(b.created_at)}
        </option>
      ))}
    </select>
  );
}

function CopyLink({ id, version }: { id: string; version: number }) {
  const [done, setDone] = useState<"copied" | "failed" | null>(null);
  const url = `${window.location.origin}/investigations/${id}/report/${version}`;
  return (
    <button
      className="ebtn sm"
      title={url}
      onClick={() => {
        copyText(url)
          .then(() => setDone("copied"))
          .catch(() => setDone("failed"))
          .finally(() => window.setTimeout(() => setDone(null), 4000));
      }}
    >
      {done === "copied" ? "Link copied" : done === "failed" ? "Copy failed: see the address bar" : "Copy link"}
    </button>
  );
}

function DownloadButton({
  id,
  version,
  name,
  onDone,
}: {
  id: string;
  version: number;
  name: string;
  onDone: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <>
      {error && <span className="error">{error}</span>}
      <button
        className="ebtn sm dark"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError(null);
          try {
            const text = await api.reportHtml(id, version, true);
            const url = URL.createObjectURL(new Blob([text], { type: "text/html" }));
            const a = document.createElement("a");
            a.href = url;
            a.download = name;
            a.click();
            window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
            onDone();
          } catch (e) {
            setError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        Download HTML
      </button>
    </>
  );
}

/** The fault tree in the team's own format, for the team's viewer. */
function TreeDownload({
  id,
  version,
  name,
  onDone,
}: {
  id: string;
  version: number;
  name: string;
  onDone: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <>
      {error && <span className="error">{error}</span>}
      <button
        className="ebtn sm"
        disabled={busy}
        title="The fault tree in the team's fault-tree format (1.0.0), for the team's viewer"
        onClick={async () => {
          setBusy(true);
          setError(null);
          try {
            const blob = await api.faultTreeJson(id, version);
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = name;
            a.click();
            window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
            onDone();
          } catch (e) {
            setError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        Fault tree JSON
      </button>
    </>
  );
}

type AnyLabel = EvidenceLabel | "no_data";
const LABELS: EvidenceLabel[] = ["confirmed", "hypothesis", "ruled_out"];
const EVENT_LABELS: AnyLabel[] = ["confirmed", "hypothesis", "ruled_out", "no_data"];
const DISPOSITIONS: Disposition[] = ["no_defect", "fix_needed", "more_logs"];

function ReviewForm({
  report,
  investigationId,
  isLatest,
  latest,
  blocked,
  onSent,
}: {
  report: Report;
  investigationId: string;
  isLatest: boolean;
  latest: number;
  blocked: string | null;
  onSent: () => void;
}) {
  const [labels, setLabels] = useState<Record<string, AnyLabel>>({});
  const [why, setWhy] = useState<Record<string, string>>({});
  const [disp, setDisp] = useState<Record<string, Disposition | "">>({});
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setLabels({});
    setWhy({});
    setDisp({});
    setNotes({});
    setComment("");
  }, [report.version]);

  const changes: ReviewChange[] = useMemo(
    () =>
      report.items
        .filter(
          (it) =>
            (labels[it.item] && labels[it.item] !== it.label) ||
            disp[it.item] ||
            (notes[it.item] ?? "").trim(),
        )
        .map((it) => {
          const change: ReviewChange = {
            item: it.item,
            label: (labels[it.item] ?? it.label) as AnyLabel,
            why: why[it.item] ?? "",
          };
          if (it.item.startsWith("event:")) {
            change.disposition = disp[it.item] || null;
            change.notes = (notes[it.item] ?? "").trim();
          }
          return change;
        }),
    [report.items, labels, why, disp, notes],
  );
  const reportItems = report.items.filter((it) => !it.item.startsWith("event:"));
  const eventItems = report.items.filter((it) => it.item.startsWith("event:"));
  const itemProps = { labels, setLabels, why, setWhy, disp, setDisp, notes, setNotes };
  const canSend = (changes.length > 0 || comment.trim().length > 0) && !busy && !blocked;

  async function send() {
    setBusy(true);
    setError(null);
    try {
      await api.review(investigationId, report.version, changes, comment.trim());
      onSent();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <div className="review-form">
      <div className="review-h">
        <h2>Review</h2>
        <p className="muted">
          Change a label where you know better, say why, and send it to the agent. It checks your
          review against the evidence and writes the next version.
        </p>
        {!isLatest && (
          <p className="notice">
            This is v{report.version}; the latest is{" "}
            <Link to={`/investigations/${investigationId}/report/${latest}`}>v{latest}</Link>.
          </p>
        )}
      </div>
      <ol className="review-items">
        {reportItems.map((it) => (
          <ReviewRow key={it.item} it={it} {...itemProps} />
        ))}
        {eventItems.length > 0 && (
          <li className="ri-group" aria-hidden="true">
            Fault-tree events <span className="muted">· relabel one for a what-if, or set a disposition</span>
          </li>
        )}
        {eventItems.map((it) => (
          <ReviewRow key={it.item} it={it} event {...itemProps} />
        ))}
      </ol>
      <div className="review-f">
        <textarea
          aria-label="Comment for the agent"
          rows={3}
          placeholder="Anything else the agent should check or know…"
          value={comment}
          onChange={(e) => setComment(e.target.value)}
        />
        {blocked && <p className="muted">{blocked}</p>}
        {error && <p className="error">{error}</p>}
        <button className="btn-red" disabled={!canSend} onClick={send}>
          Send to agent{changes.length ? ` (${changes.length} ${changes.length === 1 ? "item" : "items"})` : ""}
        </button>
      </div>
    </div>
  );
}

type Setter<T> = React.Dispatch<React.SetStateAction<Record<string, T>>>;

function ReviewRow({
  it,
  event = false,
  labels,
  setLabels,
  why,
  setWhy,
  disp,
  setDisp,
  notes,
  setNotes,
}: {
  it: ReviewItem;
  event?: boolean;
  labels: Record<string, AnyLabel>;
  setLabels: Setter<AnyLabel>;
  why: Record<string, string>;
  setWhy: Setter<string>;
  disp: Record<string, Disposition | "">;
  setDisp: Setter<Disposition | "">;
  notes: Record<string, string>;
  setNotes: Setter<string>;
}) {
  const current = labels[it.item] ?? it.label;
  const changed = current !== it.label;
  const touched = changed || !!disp[it.item] || !!(notes[it.item] ?? "").trim();
  const options = event ? EVENT_LABELS : LABELS;
  return (
    <li className={touched ? "changed" : ""}>
      <div className="ri-h">
        <span className="ri-t">{it.title}</span>
        <LabelChip label={it.label} />
      </div>
      <div className="ri-seg" role="radiogroup" aria-label={`Label for ${it.title}`}>
        {options.map((o) => (
          <button
            key={o}
            type="button"
            role="radio"
            aria-checked={current === o}
            className={`seg ${o}${current === o ? " on" : ""}`}
            onClick={() => setLabels((p) => ({ ...p, [it.item]: o }))}
          >
            {event ? EVENT_LABEL_TEXT[o] : LABEL_TEXT[o as EvidenceLabel]}
          </button>
        ))}
      </div>
      {changed && (
        <input
          className="qtext"
          aria-label={`Why: ${it.title}`}
          placeholder="Why? (for example: reproduced on the bench)"
          value={why[it.item] ?? ""}
          onChange={(e) => setWhy((p) => ({ ...p, [it.item]: e.target.value }))}
        />
      )}
      {event && (
        <div className="ri-disp">
          <select
            aria-label={`Disposition: ${it.title}`}
            value={disp[it.item] ?? ""}
            onChange={(e) => setDisp((p) => ({ ...p, [it.item]: e.target.value as Disposition | "" }))}
          >
            <option value="">Disposition…</option>
            {DISPOSITIONS.map((d) => (
              <option key={d} value={d}>
                {DISPOSITION_TEXT[d]}
              </option>
            ))}
          </select>
          {(disp[it.item] || (notes[it.item] ?? "") !== "") && (
            <input
              className="qtext"
              aria-label={`Notes: ${it.title}`}
              placeholder="Notes (optional)"
              value={notes[it.item] ?? ""}
              onChange={(e) => setNotes((p) => ({ ...p, [it.item]: e.target.value }))}
            />
          )}
        </div>
      )}
    </li>
  );
}

function Views({ id, version, tick }: { id: string; version: number; tick: number }) {
  const views = useAsync(() => api.reportViews(id, version), [id, version, tick]);
  const list = views.data ?? [];
  const people = new Set(list.map((v) => v.viewer)).size;
  return (
    <details className="views">
      <summary>
        Opened {list.length} {list.length === 1 ? "time" : "times"} by {people}{" "}
        {people === 1 ? "person" : "people"}
      </summary>
      <ul>
        {list.slice(0, 50).map((v, n) => (
          <li key={n}>
            <span>{v.viewer}</span>
            <span className="muted">
              {v.kind === "download" ? "downloaded" : "opened"} · {fmtWhen(v.created_at)}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}
