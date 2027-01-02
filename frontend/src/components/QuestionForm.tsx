import { useState } from "react";
import { api, type Answer, type QuestionCard } from "../api";
import type { AddFiles } from "../useAddFiles";
import { AddButton, FilesToSend } from "./AddedFiles";
import type { Cancel } from "./Redirect";

/** The agent's questions (ask_user): choices, a text box, Send, or Skip to use the
 * agent's assumptions. Anyone who can see the investigation may answer (H-1). */
export function QuestionForm({
  investigationId,
  card,
  add,
  cancel,
  onDone,
}: {
  investigationId: string;
  card: QuestionCard;
  /** Files can be the answer too. */
  add: AddFiles;
  /** The message box with its Cancel isn't there while a question is open. */
  cancel: Cancel;
  onDone: () => void;
}) {
  const [answers, setAnswers] = useState<Answer[]>(card.questions.map(() => ({ choices: [], text: "" })));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pick = (qi: number, option: string, multi: boolean) =>
    setAnswers((prev) =>
      prev.map((a, i) => {
        if (i !== qi) return a;
        const has = a.choices.includes(option);
        const choices = multi
          ? has
            ? a.choices.filter((c) => c !== option)
            : [...a.choices, option]
          : has
            ? []
            : [option];
        return { ...a, choices };
      }),
    );

  async function send(skipped: boolean) {
    setBusy(true);
    setError(null);
    try {
      await api.answer(investigationId, card.id, skipped ? [] : answers, skipped, skipped ? [] : add.files);
      if (!skipped) add.clear();
      onDone();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  const anything = answers.some((a) => a.choices.length || a.text.trim()) || add.files.length > 0;
  return (
    <section className="qcard" aria-labelledby="h-q">
      <div className="qcard-h">
        <strong id="h-q">
          LUMINA asks {card.questions.length === 1 ? "a question" : `${card.questions.length} questions`}
        </strong>
        <span className="muted">The investigation waits for an answer. Anyone can answer.</span>
        {cancel.can && (
          <button
            type="button"
            className="ebtn"
            title="Ends this turn without a report"
            onClick={cancel.ask}
            disabled={busy || cancel.busy}
          >
            Cancel turn
          </button>
        )}
      </div>
      <div className="qcard-body">
        {card.questions.map((q, qi) => (
          <fieldset key={qi} className="qitem">
            <legend>{q.text}</legend>
            {q.why && <p className="muted">{q.why}</p>}
            {q.options.length > 0 && (
              <div className="qopts" role={q.multi_select ? "group" : "radiogroup"}>
                {q.options.map((o) => {
                  const on = answers[qi].choices.includes(o);
                  return (
                    <button
                      key={o}
                      type="button"
                      role={q.multi_select ? "checkbox" : "radio"}
                      aria-checked={on}
                      className={`qopt${on ? " on" : ""}`}
                      onClick={() => pick(qi, o, q.multi_select)}
                    >
                      {o}
                    </button>
                  );
                })}
              </div>
            )}
            {(q.allow_text || q.options.length === 0) && (
              <input
                className="qtext"
                aria-label={`Answer in your words: ${q.text}`}
                placeholder={q.options.length ? "Or in your own words…" : "Your answer…"}
                value={answers[qi].text}
                onChange={(e) =>
                  setAnswers((prev) => prev.map((a, i) => (i === qi ? { ...a, text: e.target.value } : a)))
                }
              />
            )}
            {q.assumption && <p className="qassume">If skipped, LUMINA assumes: {q.assumption}</p>}
          </fieldset>
        ))}
      </div>
      <FilesToSend add={add} />
      <div className="qcard-f">
        <span className="qcard-add">
          <AddButton add={add} />
          {add.possible && <span className="muted">Add files, if they answer it</span>}
        </span>
        {(error ?? cancel.error) && <span className="error">{error ?? cancel.error}</span>}
        <button type="button" className="ebtn" onClick={() => send(true)} disabled={busy}>
          Skip (use the assumptions)
        </button>
        <button type="button" className="btn-red" onClick={() => send(false)} disabled={busy || !anything || !!add.wait} title={add.wait || undefined}>
          Send answer
        </button>
      </div>
    </section>
  );
}
