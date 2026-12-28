import { useState } from "react";
import type { SkillChatItem } from "../../api";
import { count } from "../../format";
import { Icon } from "../Icon";
import { Md } from "../Md";
import { kindOf, stateText } from "./words";

type Of<K extends SkillChatItem["kind"]> = Extract<SkillChatItem, { kind: K }>;

/** What was written, said, asked and done, from the first to the last. */
export function ChatFeed({
  items,
  me,
  working,
  canAnswer,
  onAnswer,
  onDo,
}: {
  items: SkillChatItem[];
  /** The name of whoever reads it: their own messages don't need it. */
  me: string;
  working: boolean;
  canAnswer: boolean;
  onAnswer: (item: number, picks: (string | null)[]) => Promise<void>;
  /** Do what the admin wrote. */
  onDo?: (by: string) => void;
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
            return canAnswer && item === last ? (
              <Ask key={item.id} item={item} onAnswer={onAnswer} />
            ) : item.data.picks ? null : (
              <p key={item.id} className="kb-past">
                LUMINA asked: {item.data.questions.map((q) => q.title).join(" ")}
              </p>
            );
          case "error":
            return (
              <div key={item.id} className="kb-state bk">
                <b>That didn't work</b>
                <p>{item.data.text}</p>
              </div>
            );
          case "state":
            return <State key={item.id} item={item} last={item === last} onDo={onDo} />;
        }
      })}
    </>
  );
}

function Mine({ item, me }: { item: Of<"user">; me: string }) {
  const { text, files = [], answers, said, about } = item.data;
  return (
    <div className="kb-me">
      {item.by !== me && <small>{item.by}</small>}
      {about && <span className="kb-about1">“{about.replace(/`/g, "")}”</span>}
      {answers?.map((a) => (
        <p key={a.question}>
          <small>{a.question}</small>
          {a.answer.replace(/`/g, "")}
        </p>
      ))}
      {(answers ? said : text) && <p className="kb-pre">{answers ? said : text}</p>}
      {files.length > 0 && (
        <div className="kb-sent">
          {files.map((f) => (
            <span key={f.id}>
              <i>{kindOf(f.name)}</i>
              {f.name}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

const READS = /^Reads /;

/** What was done, in a few words: "Read 3 files, 4 more steps". */
function inShort(steps: { text: string }[]): string {
  const files = steps.filter((s) => READS.test(s.text) && s.text !== "Reads a chapter" && s.text !== "Reads one place in the code");
  if (!files.length) return count(steps.length, "step");
  const rest = steps.length - files.length;
  return `Read ${count(files.length, "file")}${rest ? `, ${count(rest, "more step", "more steps")}` : ""}`;
}

/** What LUMINA does, or did. A card with all steps while it works, one line afterwards. */
function Steps({ item, running }: { item: Of<"steps">; running: boolean }) {
  const [open, setOpen] = useState(false);
  const { steps } = item.data;
  const shown = running || open;
  return (
    <div className={running ? "kb-work" : "kb-work over"} role={running ? "status" : undefined}>
      {running ? (
        <p>
          <i className="kb-dot" />
          <b>LUMINA works</b>
        </p>
      ) : (
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
          <Icon name="check" size={15} />
          <b>{inShort(steps)}</b>
          <span className={open ? "kb-turn open" : "kb-turn"}>
            <Icon name="right" size={12} />
          </span>
        </button>
      )}
      {shown && (
        <ol>
          {steps.map((s, i) => (
            <li key={i}>
              <span className="kb-mark" aria-hidden="true">
                {running && i === steps.length - 1 ? <i className="kb-dot" /> : <Icon name="check" size={13} />}
              </span>
              <span>{s.text}</span>
              {s.detail && <small>{s.detail}</small>}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

/** One question after the other. The answers go off by themselves after the last one. */
function Ask({ item, onAnswer }: { item: Of<"ask">; onAnswer: (item: number, picks: (string | null)[]) => Promise<void> }) {
  const { questions } = item.data;
  const [at, setAt] = useState(0);
  const [picks, setPicks] = useState<string[][]>(() => questions.map(() => []));
  const [busy, setBusy] = useState(false);
  const q = questions[at];

  async function next(chosen: string[]) {
    const now = picks.map((p, i) => (i === at ? chosen : p));
    setPicks(now);
    if (at + 1 < questions.length) return setAt(at + 1);
    setBusy(true);
    await onAnswer(item.id, now.map((p) => (p.length ? p.join(", ") : null)));
    setBusy(false);
  }
  const click = (o: string) => {
    if (!q.several) return void next([o]);
    const on = picks[at].includes(o);
    setPicks(picks.map((p, i) => (i !== at ? p : on ? p.filter((x) => x !== o) : [...p, o])));
  };

  return (
    <section className="kb-ask" aria-label={q.title}>
      {questions.length > 1 && (
        <small>
          Question {at + 1} of {questions.length}
        </small>
      )}
      <p>
        <b>{q.title}</b>
      </p>
      {q.detail && <p className="muted">{q.detail}</p>}
      <div className="kb-opts">
        {q.options.map((o) => {
          const on = picks[at].includes(o);
          return (
            <button key={o} type="button" aria-pressed={on} disabled={busy} onClick={() => click(o)}>
              {q.several && <span className={on ? "kb-tick on" : "kb-tick"}>{on && <Icon name="check" size={12} />}</span>}
              {o.replace(/`/g, "")}
            </button>
          );
        })}
      </div>
      <div className="kb-askf">
        {q.several && (
          <button type="button" className="ebtn dark sm" disabled={busy || !picks[at].length} onClick={() => void next(picks[at])}>
            Done
          </button>
        )}
        <button type="button" className="kb-lk" disabled={busy} onClick={() => void next([])}>
          Skip, I don't know
        </button>
        {at > 0 && (
          <button type="button" className="kb-lk" disabled={busy} onClick={() => setAt(at - 1)}>
            Back
          </button>
        )}
      </div>
    </section>
  );
}

function State({ item, last, onDo }: { item: Of<"state">; last: boolean; onDo?: (by: string) => void }) {
  const t = stateText(item);
  if (!t) return null;
  // What was decided earlier is one quiet line. A file that can't be read stays in sight.
  if (!t.look || !(last || item.data.what === "unread")) {
    const over = item.data.what === "approved" || (item.data.what === "sent" && !item.data.text);
    return (
      <p className="kb-past">
        {t.title}
        {t.text && !over && `: ${t.text}`}
      </p>
    );
  }
  return (
    <div className={`kb-state ${t.look}`}>
      <b>{t.title}</b>
      {t.text && <p className="kb-pre">{t.text}</p>}
      {item.data.what === "rejected" && onDo && (
        <button type="button" className="ebtn dark sm" onClick={() => onDo(item.by)}>
          Do what {item.by} says
        </button>
      )}
    </div>
  );
}
