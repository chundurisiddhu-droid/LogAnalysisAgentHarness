import { useState, type ReactNode } from "react";
import type { SkillChatItem } from "../../api";
import { count, fmtBytes } from "../../format";
import { Icon } from "../Icon";
import { Md } from "../Md";
import { stateText } from "./words";

type Of<K extends SkillChatItem["kind"]> = Extract<SkillChatItem, { kind: K }>;

/** What was written, said, asked and done, from the first to the last. */
export function ChatFeed({
  items,
  me,
  working,
  canAnswer,
  onAnswer,
}: {
  items: SkillChatItem[];
  /** The name of whoever reads it: their own messages don't need it. */
  me: string;
  working: boolean;
  canAnswer: boolean;
  onAnswer: (item: number, picks: (string | null)[]) => Promise<void>;
}) {
  // Only the last questions can be answered, until someone writes something else.
  const last = items[items.length - 1];
  return (
    <>
      {items.map((item) => {
        switch (item.kind) {
          case "user":
            return <Mine key={item.id} item={item} me={me} />;
          case "steps":
            return <Steps key={item.id} item={item} running={working && item === last} />;
          case "say":
            return (
              <div key={item.id} className="kb-say">
                <Md text={item.data.text} />
              </div>
            );
          case "ask":
            return <Ask key={item.id} item={item} open={canAnswer && item === last} onAnswer={onAnswer} />;
          case "error":
            return (
              <div key={item.id} className="kb-state bk">
                <Icon name="alert" size={17} />
                <div>
                  <b>That didn't work</b>
                  <p>{item.data.text}</p>
                </div>
              </div>
            );
          case "state":
            return <State key={item.id} item={item} />;
        }
      })}
    </>
  );
}

function Mine({ item, me }: { item: Of<"user">; me: string }) {
  const { text, file, answers, said } = item.data;
  return (
    <div className="kb-me">
      {item.by !== me && <small>{item.by}</small>}
      {answers ? (
        <>
          {answers.map((a) => (
            <p key={a.question}>
              <small>{a.question}</small>
              {a.answer.replace(/`/g, "")}
            </p>
          ))}
          {said && <p className="kb-pre">{said}</p>}
        </>
      ) : (
        <p className="kb-pre">{text}</p>
      )}
      {file && (
        <span className="kb-file">
          <Icon name="file" size={16} />
          <span>
            <b>{file.name}</b>
            <small>{fmtBytes(file.size)}</small>
          </span>
        </span>
      )}
    </div>
  );
}

/** What LUMINA does, or did. Open while it works. */
function Steps({ item, running }: { item: Of<"steps">; running: boolean }) {
  const [open, setOpen] = useState<boolean | null>(null);
  const { steps } = item.data;
  const shown = open ?? running;
  const now = steps[steps.length - 1];
  return (
    <div className="kb-act">
      <button type="button" aria-expanded={shown} onClick={() => setOpen(!shown)}>
        <svg width="12" height="12" viewBox="0 0 24 24" aria-hidden="true" className={shown ? "open" : ""}>
          <path d="M9 5l7 7-7 7" fill="none" stroke="currentColor" strokeWidth="2.6" />
        </svg>
        {running && !shown ? now?.text : `${count(steps.length, "step")} of LUMINA`}
      </button>
      {shown && (
        <ol>
          {steps.map((s, i) => {
            const current = running && i === steps.length - 1;
            return (
              <li key={i} className={current ? "now" : ""}>
                <span className="kb-mark" aria-hidden="true">
                  {current ? <i className="kb-dot" /> : <Icon name="check" size={13} />}
                </span>
                <span>
                  {s.text}
                  {s.detail && <small>{s.detail}</small>}
                </span>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}

function Ask({
  item,
  open,
  onAnswer,
}: {
  item: Of<"ask">;
  open: boolean;
  onAnswer: (item: number, picks: (string | null)[]) => Promise<void>;
}) {
  const { questions } = item.data;
  const [picks, setPicks] = useState<(string | null)[]>(() => questions.map(() => null));
  const [busy, setBusy] = useState(false);
  const chosen = open ? picks : (item.data.picks ?? []);

  async function send() {
    setBusy(true);
    await onAnswer(item.id, picks);
    setBusy(false);
  }

  return (
    <>
      {questions.map((q, i) => (
        <section key={i} className="kb-q" aria-label={q.title}>
          <p>
            <b>{q.title}</b>
          </p>
          {q.detail && <p className="muted">{q.detail}</p>}
          <div className="kb-opts">
            {q.options.map((o) => {
              const on = chosen[i] === o;
              if (!open && !on) return null;
              return (
                <button
                  key={o}
                  type="button"
                  aria-pressed={on}
                  disabled={!open || busy}
                  onClick={() => setPicks(picks.map((p, j) => (j === i ? (on ? null : o) : p)))}
                >
                  {on && <Icon name="check" size={14} />}
                  {o.replace(/`/g, "")}
                </button>
              );
            })}
            {!open && !chosen[i] && <span className="muted">Not answered here</span>}
          </div>
        </section>
      ))}
      {open && (
        <div className="kb-sendrow">
          <button type="button" className="ebtn dark sm" disabled={busy || !picks.some(Boolean)} onClick={() => void send()}>
            {questions.length === 1 ? "Send my answer" : "Send my answers"}
          </button>
          <span className="hint">You can also just write below.</span>
        </div>
      )}
    </>
  );
}

const STATE_ICONS: Record<string, ReactNode> = {
  wait: <Icon name="clock" size={17} />,
  in: <Icon name="check" size={17} />,
  bk: <Icon name="chat" size={17} />,
};

function State({ item }: { item: Of<"state"> }) {
  const t = stateText(item);
  if (!t) return null;
  return (
    <div className={`kb-state ${t.look}`}>
      {STATE_ICONS[t.look]}
      <div>
        <b>{t.title}</b>
        {t.text && <p className="kb-pre">{t.text}</p>}
      </div>
    </div>
  );
}
