import { useState } from "react";
import { goodRunApi, type FoundDifference, type GoodRunFound, type Investigation, type PlacedLine } from "../api";
import { count, fmtBytes, fmtWhen } from "../format";
import { comparePage } from "../logPlace";
import type { FeedItem } from "../trace";

// A good run is a log of the same steps from a run that worked. People mark it, the agent compares the
// other logs with it, and both are shown side by side (pages/ComparePage.tsx).

const Check = ({ size = 14 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
    <path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" strokeWidth="2.4" />
  </svg>
);

export const nameOf = (path: string) => path.split("/").pop() ?? path;

/** The button that says of a file: it worked in this one. */
export function GoodRunMark({
  name,
  on,
  onChange,
  disabled = false,
}: {
  name: string;
  on: boolean;
  onChange: (on: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      className={`gr-mk${on ? " on" : ""}`}
      aria-pressed={on}
      aria-label={`Good run: ${name}`}
      title={on ? "Not a good run after all" : "It worked in this log: compare the others with it"}
      disabled={disabled}
      onClick={() => onChange(!on)}
    >
      {on ? <Check /> : <span className="gr-dot" aria-hidden="true" />}
      Good run
    </button>
  );
}

export function GoodRunChip() {
  return (
    <span className="gr-chip">
      <Check size={12} />
      Good run
    </span>
  );
}

/** "2 files + 1 good run". */
export function filesText(all: number, good: number, one: string) {
  return `${count(all - good, one)}${good ? ` + ${count(good, "good run")}` : ""}`;
}

/** +0.402, −0.258: seconds from the step where the logs are lined up. */
export function clock(at: number | null | undefined): string {
  if (at == null) return "";
  return `${at < 0 && at.toFixed(3) !== "-0.000" ? "−" : "+"}${Math.abs(at).toFixed(3)}`;
}

/** What a difference is called, and its colour. */
export const KINDS: Record<string, [string, string]> = {
  order: ["Other order", "order"],
  problem: ["Only here", "fresh"],
  good: ["Missing", "gone"],
  time: ["Other time", "order"],
  often: ["How often", "fresh"],
};

export function KindChip({ kind, first = false }: { kind: string; first?: boolean }) {
  const [text, look] = first ? ["First difference", "first"] : (KINDS[kind] ?? ["Different", ""]);
  return <span className={`gr-kind ${look}`}>{text}</span>;
}

const refOf = (side: { path: string; line: number }) => `${side.path}:${side.line}`;

/** Both logs side by side, at this difference. */
function sideBySide(id: string, found: GoodRunFound, item?: FoundDifference | null) {
  const at = item?.problem[0] ?? item?.good[0];
  return comparePage(id, refOf(found.good), refOf(found.problem), at?.ref);
}

/** "5 follow from it, 3 set aside, 2 not looked at". */
function restText(f: GoodRunFound) {
  const n = f.follows.length;
  return [
    n && `${n} ${n === 1 ? "follows" : "follow"} from it`,
    f.set_aside.length && `${f.set_aside.length} set aside`,
    f.not_looked && `${f.not_looked.toLocaleString("en-GB")} not looked at`,
  ]
    .filter(Boolean)
    .join(", ");
}

/** What the agent saw in the good run and in the log with the problem, in the conversation. */
export function ComparedCard({ id, found }: { id: string; found: GoodRunFound }) {
  const rest = found.follows.length + found.set_aside.length + found.not_looked;
  // The step that is different is marked in the log with the problem; in the good run, if only that has it.
  const list = (side: "good" | "problem") =>
    found.steps
      .filter((s) => s[side])
      .sort((a, b) => a[side]!.line - b[side]!.line)
      .map((s) => ({ step: s.step, ...s[side]!, first: s.first && (side === "problem" || !s.problem) }));
  return (
    <section className="msg agent gr-card" aria-label="Compared with the good run">
      <div className="msg-h">
        <strong>Compared with the good run</strong>
        <span className="muted">lined up at: {found.lined_up_at}</span>
      </div>
      <div className="gr-two">
        <div className="gr-side ok">
          <h4>
            <Check size={13} />
            Good run <span className="mono" title={found.good.path}>{nameOf(found.good.path)}</span>
          </h4>
          <Steps steps={list("good")} />
        </div>
        <div className="gr-side">
          <h4>
            With the problem <span className="mono" title={found.problem.path}>{nameOf(found.problem.path)}</span>
          </h4>
          <Steps steps={list("problem")} />
        </div>
      </div>
      <p className="gr-say">{found.summary}</p>
      <div className="gr-foot">
        <a className="ebtn sm" href={sideBySide(id, found, found.first)} target="_blank" rel="noopener">
          <Sides />
          Open side by side
        </a>
        {rest > 0 && (
          <span className="muted">
            {found.first ? count(rest, "more difference") : count(rest, "difference")}: {restText(found)}
          </span>
        )}
      </div>
    </section>
  );
}

const Sides = () => (
  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
    <path d="M3 5h18v14H3zM12 5v14" />
  </svg>
);

function Steps({ steps }: { steps: (PlacedLine & { step: string; first: boolean })[] }) {
  return (
    <ol>
      {steps.map((s, i) => (
        <li key={i} className={s.first ? "gr-first" : undefined} title={s.ref}>
          <span className="gr-t">{clock(s.at) || s.line}</span>
          {s.step}
          {s.note && <small> {s.note}</small>}
          {s.first && (
            <>
              {" "}
              <em>First difference</em>
            </>
          )}
        </li>
      ))}
      {!steps.length && <li className="muted">None of these steps is in this log.</li>}
    </ol>
  );
}

/** The logs don't fit together: why, and a way to add another good run. */
export function NotComparedCard({
  item,
  onAdd,
}: {
  item: Extract<FeedItem, { type: "not_compared" }>;
  onAdd?: () => void;
}) {
  return (
    <section className="msg q" aria-label="Not compared with the good run">
      <div className="msg-h">
        <strong>Not compared with the good run</strong>
        <span className="muted" title={item.path}>
          {nameOf(item.path)} · {fmtWhen(item.at)}
        </span>
      </div>
      <p className="msg-t">{item.reason}</p>
      <p className="msg-t muted">LUMINA goes on without it.</p>
      {onAdd && (
        <div className="gr-foot">
          <button type="button" className="ebtn sm" onClick={onAdd}>
            Add another good run
          </button>
        </div>
      )}
    </section>
  );
}

/** All differences, in the side panel. A click shows one in both logs side by side. */
export function GoodRunTab({ id, compared }: { id: string; compared: GoodRunFound[] }) {
  return compared.map((c) => {
    const more = c.not_looked - c.not_looked_at.length;
    const groups: [string, FoundDifference[]][] = [
      ["First difference", c.first ? [c.first] : []],
      ["Follows from it", c.follows],
      ["Set aside", c.set_aside],
      ["Not looked at", c.not_looked_at],
    ];
    return (
      <div className="gr-list" key={`${c.good.path} ${c.problem.path}`}>
        <p className="gr-list-h">
          <span className="mono">{nameOf(c.problem.path)}</span> compared with{" "}
          <span className="mono">{nameOf(c.good.path)}</span>, lined up at: {c.lined_up_at}.
          {!c.first && " No difference that explains the problem."}
        </p>
        {groups.map(
          ([title, items]) =>
            items.length > 0 && (
              <section key={title} aria-label={title}>
                <h3>
                  {title} {items.length > 1 && <span className="muted">{items.length}</span>}
                </h3>
                <ul>
                  {items.map((d, i) => (
                    <li key={i}>
                      <a className="gr-item" href={sideBySide(id, c, d)} target="_blank" rel="noopener">
                        <KindChip kind={d.kind} />
                        <span className="gr-dt">
                          {d.title}
                          {d.why && <small>{d.why}</small>}
                        </span>
                      </a>
                    </li>
                  ))}
                </ul>
              </section>
            ),
        )}
        {more > 0 && (
          <p className="gr-list-h">
            And {more.toLocaleString("en-GB")} more.{" "}
            <a href={sideBySide(id, c)} target="_blank" rel="noopener">
              See them side by side
            </a>
          </p>
        )}
      </div>
    );
  });
}

const FILES_SHOWN = 6;

/** The log files of the investigation, each with the Good run button. */
export function GoodRunFiles({ inv, possible, reload }: { inv: Investigation; possible: boolean; reload: () => void }) {
  const [all, setAll] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState<string | null>(null);
  if (!inv.files.length || inv.files_deleted_at) return null;
  // The marked ones first, so that they are seen without "Show all".
  const files = [...inv.files].sort((a, b) => Number(b.good_run) - Number(a.good_run));
  const shown = all ? files : files.slice(0, FILES_SHOWN);

  async function mark(path: string, good: boolean) {
    setBusy(path);
    setError(null);
    try {
      await goodRunApi.mark(inv.id, [`/inputs/${path}`], good);
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  return (
    <section className="gr-files" aria-label="Good run">
      <p className="muted">
        Files the agent reads. Mark one as a good run if it worked in it, and LUMINA uses it from your next message on.
      </p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <ul className="flist2">
        {shown.map((f) => (
          <li key={f.input_path} className="gr-frow">
            <span className="mono nm" title={f.input_path}>
              {nameOf(f.input_path)}
            </span>
            <span className="muted">{fmtBytes(f.size)}</span>
            {possible ? (
              <GoodRunMark
                name={nameOf(f.input_path)}
                on={f.good_run}
                disabled={busy === f.input_path}
                onChange={(on) => void mark(f.input_path, on)}
              />
            ) : (
              f.good_run && <GoodRunChip />
            )}
          </li>
        ))}
      </ul>
      {!all && files.length > FILES_SHOWN && (
        <button type="button" className="lkr" onClick={() => setAll(true)}>
          Show all {count(files.length, "file")}
        </button>
      )}
    </section>
  );
}
