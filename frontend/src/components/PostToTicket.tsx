import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import {
  api,
  ApiError,
  type CommentBlock,
  type CommentSpan,
  type ReportBrief,
  type TicketComment,
  type TicketPost,
} from "../api";
import { copyText } from "../copyText";
import { fmtWhen } from "../format";
import { useAsync } from "../useAsync";

export function UpIcon({ size = 15 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M12 16V4m0 0L7 9m5-5l5 5M5 14v5h14v-5"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function DoneIcon({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
    </svg>
  );
}

/** Opens the comment in the ticket. A demo ticket has no address. */
function SeeIt({ post }: { post: TicketPost }) {
  if (!post.url) return null;
  return (
    <a className="elk" href={post.url} target="_blank" rel="noreferrer">
      {post.state === "posted" ? `See it in ${post.tracker}` : "Open the ticket"}
    </a>
  );
}

/** In the conversation: the buttons of a report's card, and under them who posted its summary. */
export function PostToTicket({
  id,
  report,
  onPosted,
  children,
  after,
}: {
  id: string;
  report: ReportBrief | undefined;
  onPosted: () => void;
  /** The card's other buttons. */
  children: ReactNode;
  /** Those that come after this one. */
  after?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const post = report?.posted;
  // Nobody knows if it arrived: the button stays, for when it isn't in the ticket.
  const canPost = report?.post_to && (!post || post.state === "unsure");
  return (
    <>
      <div className="pt-acts">
        {children}
        {canPost && (
          <button
            type="button"
            className="ebtn sm"
            title={`Adds the summary to the ${report.post_to} ticket as a comment. You see it first.`}
            onClick={() => setOpen(true)}
          >
            <UpIcon />
            Post to {report.post_to}
          </button>
        )}
        {after}
      </div>
      {post && <PostedLine post={post} />}
      {open && report && (
        <PostDialog
          id={id}
          version={report.version}
          onClose={() => setOpen(false)}
          onPosted={() => {
            setOpen(false);
            onPosted();
          }}
        />
      )}
    </>
  );
}

function PostedLine({ post }: { post: TicketPost }) {
  const when = fmtWhen(post.posted_at);
  if (post.state === "sending") {
    return (
      <p className="pt-st">
        {post.posted_by} is posting this to {post.ticket_key}…
      </p>
    );
  }
  if (post.state === "unsure") {
    return (
      <p className="pt-st warn">
        <span>
          <b>Perhaps posted to {post.ticket_key}</b> by {post.posted_by}, {when}: {post.tracker} gave no clear answer.
          Look in the ticket before you post it again. <SeeIt post={post} />
        </span>
      </p>
    );
  }
  return (
    <p className="pt-st">
      <DoneIcon />
      <span>
        <b>Posted to {post.ticket_key}</b> by {post.posted_by}, {when}. <SeeIt post={post} />
      </span>
    </p>
  );
}

/** What will be posted: the parts that are ticked, with the person's note on top. */
function chosen(draft: TicketComment, by: string, note: string, left: Set<string>): CommentBlock[] {
  const blocks = draft.blocks.filter((b) => !left.has(b.part));
  const text = note.trim();
  return text ? [{ part: "main", kind: "text", lines: [[{ text: `${by}: ${text}` }]] }, ...blocks] : blocks;
}

function asText(blocks: CommentBlock[]): string {
  const line = (spans: CommentSpan[]) => spans.map((s) => (s.href ? `${s.text}: ${s.href}` : s.text)).join("");
  return blocks
    .map((b) => (b.kind === "list" ? b.lines.map((l) => `\n- ${line(l)}`).join("") : `\n\n${line(b.lines[0])}`))
    .join("")
    .trim();
}

function Spans({ line }: { line: CommentSpan[] }) {
  return (
    <>
      {line.map((s, i) => {
        if (s.href) {
          return (
            <a key={i} href={s.href} title={s.href} target="_blank" rel="noreferrer">
              {s.text}
            </a>
          );
        }
        if (s.code) return <code key={i}>{s.text}</code>;
        return s.bold ? <b key={i}>{s.text}</b> : <span key={i}>{s.text}</span>;
      })}
    </>
  );
}

function Preview({ blocks }: { blocks: CommentBlock[] }) {
  return (
    <div className="cm">
      {blocks.map((b, i) =>
        b.kind === "list" ? (
          <ul key={i}>
            {b.lines.map((line, n) => (
              <li key={n}>
                <Spans line={line} />
              </li>
            ))}
          </ul>
        ) : (
          <p key={i}>
            <Spans line={b.lines[0]} />
          </p>
        ),
      )}
    </div>
  );
}

/** The comment as the ticket will show it. Nothing goes out before Post is pressed. */
export function PostDialog({
  id,
  version,
  onClose,
  onPosted,
}: {
  id: string;
  version: number;
  onClose: () => void;
  onPosted: () => void;
}) {
  const draft = useAsync(() => api.ticketComment(id, version), [id, version]);
  const [note, setNote] = useState("");
  const [left, setLeft] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ text: string; refused: boolean } | null>(null);
  const [copied, setCopied] = useState<"done" | "failed" | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = () => !busy && onClose();
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close.current();
    window.addEventListener("keydown", onKey);
    box.current?.focus();
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const d = draft.data;
  const by = d?.by ?? "";
  const blocks = d ? chosen(d, by, note, left) : [];
  const has = (part: string) => d?.blocks.some((b) => b.part === part) ?? false;
  const was = d?.posted ?? null;

  function flip(part: string) {
    const next = new Set(left);
    if (!next.delete(part)) next.add(part);
    setLeft(next);
  }

  async function post() {
    if (!d) return;
    setBusy(true);
    setError(null);
    try {
      await api.postTicketComment(id, version, {
        note: note.trim(),
        next_steps: !left.has("next_steps"),
        ask_for_logs: !left.has("ask_for_logs"),
        again: was !== null,
      });
      onPosted();
    } catch (e) {
      setError({ text: (e as Error).message, refused: e instanceof ApiError && e.status === 502 });
      setBusy(false);
      draft.reload(); // somebody else may have posted it in the meantime
    }
  }

  const title = `Post the summary to ${d?.tracker ?? "the ticket"}`;
  const label = busy
    ? "Posting…"
    : was
      ? "Post again"
      : error
        ? "Try again"
        : `Post to ${d?.ticket_key ?? "the ticket"}`;
  // Outside of the conversation, which reads out what is new in it and takes dropped files.
  return createPortal(
    <div className="tdlg-back pt-back">
      <div className="tdlg pt" role="dialog" aria-modal="true" aria-label={title} ref={box} tabIndex={-1}>
        <div className="tdlg-head">
          <div className="tdlg-title">
            <div>
              <span className="tdlg-key mono">{d?.ticket_key}</span>
              <h2>{title}</h2>
            </div>
            <button type="button" className="x" aria-label="Close" onClick={onClose} disabled={busy}>
              <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
                <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
              </svg>
            </button>
          </div>
        </div>
        {!d && (
          <div className="pt-load">
            {draft.error ? <div className="error">{draft.error}</div> : <p className="muted">Loading…</p>}
          </div>
        )}
        {d && (
          <div className="pt-body">
            <div className="pt-l">
              {was && (
                <p className="pt-info">
                  {was.state === "posted" ? (
                    <>
                      Already posted by {was.posted_by}, {fmtWhen(was.posted_at)}.
                    </>
                  ) : was.state === "sending" ? (
                    <>{was.posted_by} is posting it right now.</>
                  ) : (
                    <>
                      {was.posted_by} tried to post it, {fmtWhen(was.posted_at)}, and {was.tracker} gave no clear answer.
                      Look in the ticket first: it may be there.
                    </>
                  )}{" "}
                  <SeeIt post={was} />
                </p>
              )}
              {!was && d.replaces !== null && (
                <p className="pt-info">
                  The summary of report v{d.replaces} is in the ticket. This one says that it replaces it.
                </p>
              )}
              <fieldset className="pt-f">
                <legend>In the comment</legend>
                <label className="pt-ck fix">
                  <input type="checkbox" checked disabled />
                  <span>Root cause, what happened, the files taken and the link</span>
                </label>
                {has("next_steps") && (
                  <label className="pt-ck">
                    <input type="checkbox" checked={!left.has("next_steps")} onChange={() => flip("next_steps")} />
                    <span>Next steps</span>
                  </label>
                )}
                {has("ask_for_logs") && (
                  <label className="pt-ck">
                    <input type="checkbox" checked={!left.has("ask_for_logs")} onChange={() => flip("ask_for_logs")} />
                    <span>Ask for the missing logs</span>
                  </label>
                )}
              </fieldset>
              <label className="pt-f pt-n">
                <span>
                  Your note <small>optional, goes on top</small>
                </span>
                <textarea
                  className="fld"
                  value={note}
                  maxLength={2000}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder="For example: I try the fix on the bench tomorrow."
                />
              </label>
              {d.label === "hypothesis" && (
                <p className="pt-info">
                  This root cause is a <b>Hypothesis</b>. The comment says so, and how to confirm it.
                </p>
              )}
              <p className="pt-who">
                Everyone who can open the ticket can read the comment. {d.tracker} may also e-mail it to the people who
                follow the ticket.
              </p>
            </div>
            <div className="pt-r">
              <span className="pt-cap">What {d.tracker} will show</span>
              <div className="pt-prev" role="region" aria-label="The comment">
                <Preview blocks={blocks} />
              </div>
            </div>
          </div>
        )}
        {error && (
          <div className="pt-err" role="alert">
            {error.refused ? (
              <>
                <b>{d?.tracker} did not take the comment.</b> {error.text} Nothing was posted. Tell the LUMINA Admin, or
                copy the text and paste it into the ticket yourself.
              </>
            ) : (
              error.text
            )}
          </div>
        )}
        <div className="tdlg-foot">
          <button
            type="button"
            className="ebtn"
            disabled={!d}
            onClick={() => {
              copyText(asText(blocks))
                .then(() => setCopied("done"))
                .catch(() => setCopied("failed"))
                .finally(() => window.setTimeout(() => setCopied(null), 4000));
            }}
          >
            {copied === "done" ? "Copied" : copied === "failed" ? "Copy failed" : "Copy text"}
          </button>
          <span className="pt-go">
            <button type="button" className="ebtn" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button type="button" className="ebtn red" onClick={post} disabled={!d || busy}>
              {label}
            </button>
          </span>
        </div>
      </div>
    </div>,
    document.body,
  );
}
