// "Was the root cause right?": the question before a new investigation, and the button in a report
// (F-46). Only admins see the answers (FeedbackResults.tsx).

import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { feedbackApi, type FeedbackAnswer, type FeedbackQuestion, type Verdict } from "../api";
import { agoText, askText, VERDICT_TEXT } from "../feedback";
import { useAsync } from "../useAsync";
import { LabelChip } from "./LabelChip";
import { ReportLink } from "./ReportLink";

const OPTIONS: { verdict: Verdict; text: string }[] = [
  { verdict: "right", text: "Yes" },
  { verdict: "partly", text: "Partly" },
  { verdict: "wrong", text: "No" },
];

export interface Said {
  verdict: Verdict;
  comment: string;
}

/** Yes, Partly, No. "Yes" is saved with the click; the others ask what was wrong first. */
function AnswerForm({
  cause,
  before,
  hideTitle,
  onSave,
  onLater,
}: {
  cause: string;
  before: Said | null;
  /** The question stands above it already. */
  hideTitle?: boolean;
  onSave: (said: Said) => Promise<unknown>;
  onLater?: () => void;
}) {
  const [picked, setPicked] = useState<Verdict | null>(before?.verdict ?? null);
  const [comment, setComment] = useState(before?.comment ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const button = useRef<HTMLButtonElement>(null);

  // In a small window, the text box and Save would open below the edge.
  useEffect(() => {
    button.current?.scrollIntoView?.({ block: "nearest" });
  }, [picked]);

  async function save(verdict: Verdict) {
    setBusy(true);
    setError(null);
    try {
      await onSave({ verdict, comment: verdict === "right" ? "" : comment.trim() });
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <>
      <fieldset className="fbq-o" disabled={busy}>
        <legend className={hideTitle ? "sr" : undefined}>{askText(cause)}</legend>
        <div className={onLater ? "fbq-g" : "fbq-g three"}>
          {OPTIONS.map(({ verdict, text }) => (
            <button
              key={verdict}
              type="button"
              className={`qopt${picked === verdict ? " on" : ""}`}
              aria-pressed={picked === verdict}
              onClick={() => {
                setPicked(verdict);
                if (verdict === "right") void save(verdict);
              }}
            >
              {text}
            </button>
          ))}
          {onLater && (
            <button type="button" className="qopt" onClick={onLater}>
              Don't know yet
            </button>
          )}
        </div>
      </fieldset>
      {(picked === "partly" || picked === "wrong") && (
        <>
          <label className="fbq-m">
            {picked === "partly" ? "What was wrong or missing?" : "What was the real cause?"}
            <textarea
              className="fld"
              placeholder="One or two sentences are enough"
              maxLength={5000}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
            />
            <span className="hint">Optional, but it helps the most: it shows what the agent has to learn.</span>
          </label>
          <button ref={button} type="button" className="btn-red fbq-save" disabled={busy} onClick={() => void save(picked)}>
            {busy ? "Saving…" : "Save"}
          </button>
        </>
      )}
      {error && <p className="error">{error}</p>}
    </>
  );
}

interface Note {
  text: string;
  change?: () => void;
}

const NOTE_MS = 12_000;

function Toast({ note, onClose }: { note: Note; onClose: () => void }) {
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    const timer = window.setTimeout(() => close.current(), NOTE_MS);
    return () => window.clearTimeout(timer);
  }, [note]);
  return (
    <div className="fb-toast" role="status">
      <span>{note.text}</span>
      {note.change && (
        <button type="button" onClick={note.change}>
          Change
        </button>
      )}
      <button type="button" aria-label="Close" onClick={onClose}>
        <svg width="15" height="15" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="2" />
        </svg>
      </button>
    </div>
  );
}

const thanks = (name: string, cause: string, verdict: Verdict) =>
  `Thank you. Saved for ${name}: the ${cause.toLowerCase()} was ${VERDICT_TEXT[verdict].toLowerCase()}.`;

/** On New investigation: one question about the last one, if there is something to ask. ``busy`` says
 * that the person has started to fill in the form: then LUMINA doesn't come in between. */
export function AskFeedback({ busy }: { busy: boolean }) {
  const [question, setQuestion] = useState<FeedbackQuestion | null>(null);
  const [open, setOpen] = useState(false);
  const [said, setSaid] = useState<Said | null>(null);
  const [note, setNote] = useState<Note | null>(null);
  const started = useRef(busy);
  useEffect(() => {
    started.current ||= busy;
  });

  useEffect(() => {
    let live = true;
    // When it can't be asked, that must not be in anyone's way.
    feedbackApi.question().then(
      (q) => {
        if (!live || !q || started.current) return;
        setQuestion(q);
        setOpen(true);
        feedbackApi.reply(q.investigation_id, "shown").catch(() => undefined);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, []);

  if (!question) return null;
  const { investigation_id: id, cause } = question;
  const name = question.ticket_key ?? question.title;

  async function save(answer: Said) {
    await feedbackApi.answer(id, question!.version, answer.verdict, answer.comment, "question");
    setSaid(answer);
    setOpen(false);
    setNote({ text: thanks(name, cause, answer.verdict), change });
  }
  function change() {
    setNote(null);
    setOpen(true);
  }
  function putOff(reply: "later" | "skip", text: string) {
    feedbackApi.reply(id, reply).catch(() => undefined);
    setOpen(false);
    setNote({ text });
  }

  return (
    <>
      {open && (
        <QuestionDialog title={askText(cause)} onClose={() => setOpen(false)}>
          <div className="fbq-h">
            <h2>One question about your last investigation</h2>
            <p>You started it {agoText(question.started_at)}. Maybe the cause is known by now.</p>
          </div>
          <div className="fbq-b">
            <div className="fbq-i">
              <p>
                {question.ticket_key && <span className="mono">{question.ticket_key}</span>}{" "}
                <strong>{question.title}</strong>
              </p>
              <span className="fbq-s">
                The {cause.toLowerCase()} in the report: <LabelChip label={question.label} />
                <ReportLink id={id} version={question.version} className="elk">
                  Open the report
                </ReportLink>
              </span>
              <p className="fbq-rc">{question.root_cause}</p>
            </div>
            <AnswerForm
              cause={cause}
              before={said}
              onSave={save}
              onLater={() => putOff("later", `Okay. LUMINA asks you about ${name} again in a week.`)}
            />
          </div>
          <div className="fbq-f">
            <span>Only admins see your answer.</span>
            <button
              type="button"
              className="ebtn sm"
              onClick={() =>
                putOff("skip", `Skipped. LUMINA does not ask about ${name} again. You can still answer in its report.`)
              }
            >
              Skip
            </button>
          </div>
        </QuestionDialog>
      )}
      {note && <Toast note={note} onClose={() => setNote(null)} />}
    </>
  );
}

/** It comes up by itself, so it takes the focus as a whole: a key that someone is just pressing must
 * not answer. Escape closes it without an answer. */
function QuestionDialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => ref.current?.focus(), []);
  return (
    <div className="tdlg-back fbq-back" onKeyDown={(e) => e.key === "Escape" && onClose()}>
      <div className="tdlg fbq" role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} ref={ref}>
        {children}
      </div>
    </div>
  );
}

/** In a report: "Was this right?", at any time and for everyone. Afterwards it shows the person's own
 * answer, to nobody else. */
export function ReportFeedback({
  id,
  name,
  version,
  cause,
}: {
  id: string;
  name: string;
  version: number;
  /** What the report calls it: "Root cause" or "Leading cause". */
  cause: string;
}) {
  const own = useAsync(() => feedbackApi.own(id), [id]);
  const [saved, setSaved] = useState<FeedbackAnswer | null>(null);
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState<Note | null>(null);
  useEffect(() => {
    setSaved(null);
    setOpen(false);
  }, [id, version]);
  if (!own.data) return null;
  const mine = saved ?? own.data.find((a) => a.version === version) ?? null;

  async function save(said: Said) {
    setSaved(await feedbackApi.answer(id, version, said.verdict, said.comment, "report"));
    own.reload();
    setOpen(false);
    setNote({ text: thanks(name, cause, said.verdict), change });
  }
  function change() {
    setNote(null);
    setOpen(true);
  }
  const closeOnEscape = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);

  return (
    <>
      <button
        type="button"
        onKeyDown={closeOnEscape}
        className="rw-open light ask"
        aria-expanded={open}
        title="Do you know the real cause by now? Say if the report had it right"
        onClick={() => {
          setOpen(!open);
          setNote(null);
        }}
      >
        {mine && (
          <svg width="17" height="17" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M5 12.5l4.5 4.5L19 7" stroke="currentColor" strokeWidth="2.4" fill="none" />
          </svg>
        )}
        {mine ? `You said: ${VERDICT_TEXT[mine.verdict]}` : "Was this right?"}
      </button>
      {open && (
        <div
          className="rw-pop"
          role="dialog"
          aria-label={askText(cause)}
          onKeyDown={closeOnEscape}
        >
          <div className="fbq-h">
            <h2>{askText(cause)}</h2>
            <p>Answer when you know the real cause, for example after the fix.</p>
          </div>
          <div className="fbq-b">
            <AnswerForm cause={cause} before={mine} hideTitle onSave={save} />
          </div>
          <div className="fbq-f">
            <span>
              Only admins see your answer. Should the agent correct this report? Then use <b>Review</b>.
            </span>
          </div>
        </div>
      )}
      {note && <Toast note={note} onClose={() => setNote(null)} />}
    </>
  );
}
