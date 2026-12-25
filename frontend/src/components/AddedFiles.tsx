import { useState } from "react";
import type { Investigation, InvestigationFile, Missing } from "../api";
import { count, fmtBytes } from "../format";
import type { CameWith } from "../trace";
import type { AddFiles } from "../useAddFiles";
import { GoodRunChip, GoodRunMark, nameOf } from "./GoodRun";
import { Menu } from "./Menu";

const Plus = () => (
  <svg width="17" height="17" viewBox="0 0 24 24" aria-hidden="true">
    <path d="M12 5v14M5 12h14" stroke="currentColor" strokeWidth="2" />
  </svg>
);

/** The "+" of the message box: files from this computer, a good run, or attachments of the ticket. */
export function AddButton({ add }: { add: AddFiles }) {
  if (!add.possible) return null;
  return (
    <Menu label="Add files to the message" className="plus" button={<Plus />}>
      <button type="button" className="mn-i" onClick={() => add.upload()}>
        Files from this computer
        <small className="muted">Logs or archives. You can also drop them on the page.</small>
      </button>
      <button type="button" className="mn-i" onClick={() => add.upload(undefined, true)}>
        A good run
        <small className="muted">A log of the same steps, from a run that worked.</small>
      </button>
      {add.ticketKey && (
        <button type="button" className="mn-i" onClick={() => add.fromTicket()}>
          Attachments of {add.ticketKey}
          <small className="muted">Also those added to the ticket since the start.</small>
        </button>
      )}
    </Menu>
  );
}

/** The files that go with the next message. */
export function FilesToSend({ add }: { add: AddFiles }) {
  if (!add.sources.length && !add.error && !add.fetching) return null;
  return (
    <div className="tosend">
      {add.fetching && <span className="muted">Looking at {add.ticketKey}…</span>}
      {add.error && (
        <span className="error" role="alert">
          {add.error}
        </span>
      )}
      {add.sources.length > 0 && (
        <ul aria-label="Files to add">
          {add.sources.map((s) => (
            <li key={s.key} className={s.failed ? "bad" : undefined}>
              <span className="ts-n">
                <b title={s.name}>{s.name}</b>
                <small>
                  {fmtBytes(s.size)}
                  {s.status && ` · ${s.status}`}
                  {s.choose && (
                    <>
                      {" · "}
                      <button type="button" className="elk" onClick={s.choose}>
                        Choose files
                      </button>
                    </>
                  )}
                </small>
                {s.gap && <small title={s.gap}>For: {s.gap}</small>}
              </span>
              {!s.failed && <GoodRunMark name={s.name} on={s.good} onChange={s.setGood} />}
              <button type="button" className="rm" aria-label={`Take out ${s.name}`} title="Take out" onClick={s.remove}>
                <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="2" />
                </svg>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** What is still true of a file that came with a message. */
export type Known = Map<string, InvestigationFile>;

export function knownFiles(inv: Investigation): Known {
  return new Map(inv.files.map((f) => [`/inputs/${f.input_path}`, f]));
}

const SHOWN = 6;

const namesOf = (names: string[]) => names.slice(0, 3).join(", ") + (names.length > 3 ? ` and ${names.length - 3} more` : "");

/** The files that came with a message or an answer. */
export function CameWithFiles({
  files,
  known,
  open,
}: {
  files: CameWith[];
  known: Known;
  /** Missing once the log files are deleted. */
  open?: (path: string) => void;
}) {
  const [all, setAll] = useState(false);
  if (!files.length) return null;
  const named = files.filter((f) => f.path);
  const more = files.reduce((n, f) => n + (f.more ?? 0), 0);
  const shown = all ? named : named.slice(0, SHOWN);
  const waiting = named.some((f) => known.get(f.path!)?.waiting);
  const gaps = [...new Set(named.map((f) => f.gap ?? ""))].filter(Boolean);
  // With which files a missing item came is plain when all of them are for it.
  const forIt = (gap: string) => named.filter((f) => f.gap === gap).map((f) => nameOf(f.path!));
  return (
    <div className="came">
      <ul aria-label="Added files">
        {shown.map((f) => {
          const now = known.get(f.path!);
          const text = (
            <>
              <span className="nm">{nameOf(f.path!)}</span> <small>{fmtBytes(f.size ?? 0)}</small>
              {(now?.good_run ?? f.good_run) && <GoodRunChip />}
            </>
          );
          return (
            <li key={f.path} title={f.path}>
              {open && now && !now.waiting ? (
                <button type="button" onClick={() => open(f.path!)}>
                  {text}
                </button>
              ) : (
                <span>{text}</span>
              )}
            </li>
          );
        })}
        {all && more > 0 && <li>and {more} more</li>}
        {!all && named.length + more > SHOWN && (
          <li>
            <button type="button" className="lkr" onClick={() => setAll(true)}>
              Show all {named.length + more}
            </button>
          </li>
        )}
      </ul>
      {gaps.map((g) => (
        <p key={g} className="muted msg-meta">
          {forIt(g).length < named.length ? `${namesOf(forIt(g))} for` : "For"}: {g}
        </p>
      ))}
      {waiting && <p className="muted msg-meta">The agent gets {named.length === 1 ? "it" : "them"} with this message.</p>}
    </div>
  );
}

/** What the latest report says is missing, each with a way to add it. */
export function MissingList({
  missing,
  inv,
  add,
  limit,
  showAll,
}: {
  missing: Missing[];
  inv: Investigation;
  add: AddFiles;
  /** Show only so many; the rest is behind `showAll`. */
  limit?: number;
  showAll?: () => void;
}) {
  if (!missing.length) return null;
  const known = knownFiles(inv);
  const shown = limit ? missing.slice(0, limit) : missing;
  return (
    <section className="miss" aria-label="What's missing">
      <h3>
        What's missing <span className="muted">{missing.length}</span>
      </h3>
      <ul>
        {shown.map((m) => {
          const files = m.files.map((p) => known.get(`/inputs/${p}`)).filter((f): f is InvestigationFile => !!f);
          return (
            <li key={m.missing}>
              <div className="miss-t">
                <p>{m.missing}</p>
                {m.would_decide && <p className="muted">Would decide: {m.would_decide}</p>}
                {files.length > 0 && (
                  <p className="miss-f">
                    {namesOf(files.map((f) => nameOf(f.input_path)))}{" "}
                    {files.some((f) => f.waiting) ? "added, waiting for the agent" : `added with turn ${files[0].turn_number}`}
                  </p>
                )}
              </div>
              {add.possible && (
                <div className="miss-b">
                  <button type="button" className="ebtn sm" onClick={() => add.upload(m.missing, m.good_run)}>
                    {m.good_run ? "Add good run" : "Add files"}
                  </button>
                  {add.ticketKey && (
                    <button type="button" className="elk" onClick={() => add.fromTicket(m.missing, m.good_run)}>
                      From {add.ticketKey}
                    </button>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {shown.length < missing.length && showAll && (
        <button type="button" className="elk" onClick={showAll}>
          Show all {count(missing.length, "item")}
        </button>
      )}
    </section>
  );
}

/** Files that were added, but that the agent hasn't got yet. */
export function WaitingFiles({ inv }: { inv: Investigation }) {
  const waiting = inv.files.filter((f) => f.waiting);
  if (!waiting.length || inv.files_deleted_at) return null;
  const names = waiting.map((f) => nameOf(f.input_path));
  return (
    <p className="muted wait-f">
      {names.slice(0, 3).join(", ")}
      {names.length > 3 && ` and ${names.length - 3} more`} {names.length === 1 ? "waits" : "wait"} for the agent's next
      turn.
    </p>
  );
}
