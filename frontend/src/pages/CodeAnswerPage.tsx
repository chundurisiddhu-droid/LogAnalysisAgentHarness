import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  askApi,
  type CodeAnswer,
  type CodeEntry,
  type CodeLine,
  type CodeLogs,
  type CodeQuestion,
} from "../api";
import {
  firstDrawn,
  firstTicked,
  linksByRef,
  logTexts,
  mergeLinks,
  MOST_DRAWN,
  place,
  sentenceParts,
  type DrawnLink,
} from "../codeAnswer";
import { CodeDrawing, relationWords } from "../components/CodeDrawing";
import { Dialog } from "../components/Dialog";
import { LogLink } from "../components/LogLink";
import { money } from "../components/RunPanels";
import { count, fmtCount, fmtWhen } from "../format";
import { useIsAdmin } from "../identity";
import { InvestigationSelect, OutcomeChip, useInvestigationsWithLogs } from "./AskPage";

const OPEN = new Set(["queued", "running"]);
const LINES = 200;

/** One question about the code, and its answer: the sentences, the drawing, the code, the log lines. */
export function CodeAnswerPage() {
  const { key = "", id = "" } = useParams();
  const [q, setQ] = useState<CodeQuestion | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const navigate = useNavigate();
  const admin = useIsAdmin();

  const load = useCallback(() => askApi.get(id).then(setQ, (e: Error) => setError(e.message)), [id]);
  useEffect(() => {
    setQ(null);
    setError(null);
    void load();
  }, [load]);
  const open = q !== null && (OPEN.has(q.status) || OPEN.has(q.logs?.status ?? ""));
  useEffect(() => {
    if (!open) return;
    const t = window.setInterval(load, 1500);
    return () => window.clearInterval(t);
  }, [open, load]);

  if (!q || q.id !== id) {
    return (
      <main className="page">
        {error ? (
          <div className="empty">
            {error} <Link to={`/projects/${key}/ask`}>Back to the questions</Link>
          </div>
        ) : (
          <p className="muted">Loading…</p>
        )}
      </main>
    );
  }

  return (
    <main className="page ans-page">
      <div className="page-head ans-head">
        <div>
          <h1 title={q.question}>{q.question}</h1>
          <p>
            <Link to={`/projects/${q.project.key}/ask`}>Ask the code</Link> · {q.project.name} · asked by {q.asked_by}
            {q.asked_via === "mcp" && " through MCP"}, {fmtWhen(q.created_at)} · code graph {q.graph}
            {q.status === "done" && (
              <>
                {" "}
                · {q.model}, {count(q.model_calls, "call")}, {money(q.cost)}
                {q.cost_missing && " (the proxy didn't report every cost)"}
              </>
            )}
          </p>
        </div>
        <div className="inv-actions">
          {(q.mine || admin) && (
            <button className="ebtn" onClick={() => setAsking(true)}>
              Delete
            </button>
          )}
          <Link className="ebtn" to={`/projects/${q.project.key}/ask`}>
            Ask another question
          </Link>
        </div>
      </div>
      {error && <div className="notice">{error}</div>}
      {OPEN.has(q.status) && (
        <div className="ecard ans-wait" role="status">
          <span className="working">
            <span className="dots">
              <i />
              <i />
              <i />
            </span>
            {q.progress ? `${q.progress}…` : "Waiting to start…"}
          </span>
          <p className="hint">This takes a few seconds to a minute. The answer stays here: you can leave this page.</p>
        </div>
      )}
      {q.status === "failed" && (
        <div className="notice">
          <strong>The question failed.</strong> {q.error}{" "}
          <Link to={`/projects/${q.project.key}/ask?${new URLSearchParams({ q: q.question })}`}>Ask again</Link>
        </div>
      )}
      {q.answer && <Answer key={q.id} q={q} answer={q.answer} onChange={setQ} />}
      {asking && (
        <Dialog title="Delete this question?" onClose={() => setAsking(false)}>
          <p>The question, its answer and the log lines found for it are deleted for everyone.</p>
          <div className="dlg-actions">
            <button className="ebtn sm" onClick={() => setAsking(false)}>
              Cancel
            </button>
            <button
              className="ebtn sm red"
              onClick={() =>
                askApi.remove(q.id).then(
                  () => navigate(`/projects/${q.project.key}/ask`),
                  (e: Error) => {
                    setError(e.message);
                    setAsking(false);
                  },
                )
              }
            >
              Delete
            </button>
          </div>
        </Dialog>
      )}
    </main>
  );
}

type Tab = "drawing" | "code" | "logs";

function Answer({ q, answer, onChange }: { q: CodeQuestion; answer: CodeAnswer; onChange: (q: CodeQuestion) => void }) {
  const byNumber = useMemo(() => new Map(answer.code.map((c) => [c.n, c])), [answer]);
  const has = answer.code.length > 0;
  const [tab, setTab] = useState<Tab>("drawing");
  const [selected, setSelected] = useState<string | null>(null);
  const [wide, setWide] = useState(false);
  const pick = (n: number) => {
    const c = byNumber.get(n);
    if (!c) return;
    setSelected(c.ref);
    if (tab === "logs") setTab("code");
  };
  const found = q.logs?.found_lines;

  return (
    <div className={`ans-grid${has ? "" : " one"}${wide ? " wide" : ""}`}>
      <section className="ecard ans-text" aria-label="Answer">
        <div className="ans-out">
          <OutcomeChip outcome={answer.outcome} />
        </div>
        {answer.answer.map((s, i) => (
          <p key={i} className="ans-s">
            {sentenceParts(s).map((x, j) =>
              typeof x === "string" ? (
                x
              ) : (
                <button key={j} className="ans-n" title={byNumber.get(x)?.full_name} onClick={() => pick(x)}>
                  {x}
                </button>
              ),
            )}
          </p>
        ))}
        {answer.outcome === "nothing_found" && answer.answer.length === 0 && (
          <p className="ans-s">No code in the graph fits this question.</p>
        )}
        {answer.choices.length > 0 && (
          <div className="ans-choices">
            <span className="lbl">Which one do you mean?</span>
            {answer.choices.map((c) => (
              <Link
                key={c.question}
                to={`/projects/${q.project.key}/ask?${new URLSearchParams({
                  q: c.question,
                  ...(q.investigation_id ? { investigation: q.investigation_id } : {}),
                })}`}
              >
                {c.question}
              </Link>
            ))}
          </div>
        )}
        {answer.no_link.map((x) => (
          <p className="ans-gap" key={`${x.from} ${x.to}`}>
            No way from <b>{byNumber.get(x.from)?.name}</b> to <b>{byNumber.get(x.to)?.name}</b>, or back, within 10
            steps.
          </p>
        ))}
        {answer.notes.map((n) => (
          <p className="hint" key={n}>
            {n}
          </p>
        ))}
        {answer.searched.length > 0 && (
          <details className="ans-searched">
            <summary>What was searched</summary>
            <ul>
              {answer.searched.map((s) => (
                <li key={s.words}>
                  “{s.words}”: {s.hits === 0 ? "nothing" : s.hits >= 300 ? "300 or more" : fmtCount(s.hits)}
                  {s.hits > 0 && !s.all_words && ", with only some of the words"}
                </li>
              ))}
            </ul>
          </details>
        )}
      </section>
      {has && (
        <section className="ecard ans-side">
          <div className="runp-tabs" role="tablist" aria-label="What the answer is based on">
            {(
              [
                ["drawing", "Drawing", null],
                ["code", "Code", answer.code.length],
                ["logs", "Log lines", found ?? null],
              ] as [Tab, string, number | null][]
            ).map(([t, name, n]) => (
              <button
                key={t}
                role="tab"
                aria-selected={tab === t}
                className={`runp-tab${tab === t ? " on" : ""}`}
                onClick={() => setTab(t)}
              >
                {name}
                {n !== null && <span className="runp-n">{fmtCount(n)}</span>}
              </button>
            ))}
            <button className="elk ans-wide" onClick={() => setWide(!wide)}>
              {wide ? "Show the answer" : "Use the full width"}
            </button>
          </div>
          {tab === "drawing" && <Drawing q={q} answer={answer} selected={selected} onSelect={setSelected} />}
          {tab === "code" && <CodeList answer={answer} logs={q.logs} selected={selected} onSelect={setSelected} />}
          {tab === "logs" && <Logs q={q} answer={answer} onChange={onChange} />}
        </section>
      )}
    </div>
  );
}

// -- the drawing -------------------------------------------------------------------------------
function Drawing({
  q,
  answer,
  selected,
  onSelect,
}: {
  q: CodeQuestion;
  answer: CodeAnswer;
  selected: string | null;
  onSelect: (ref: string | null) => void;
}) {
  const [drawn, setDrawn] = useState(() => firstDrawn(answer));
  const [opened, setOpened] = useState<{ code: CodeEntry[]; links: DrawnLink[] }>({ code: [], links: [] });
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const all = useMemo(() => linksByRef(answer), [answer]);

  const code = useMemo(() => {
    const there = new Map(answer.code.slice(0, drawn).map((c) => [c.ref, c]));
    const sel = answer.code.find((c) => c.ref === selected);
    if (sel) there.set(sel.ref, sel);
    for (const c of opened.code) if (!there.has(c.ref)) there.set(c.ref, answer.code.find((x) => x.ref === c.ref) ?? c);
    return [...there.values()];
  }, [answer, drawn, opened, selected]);
  const links = useMemo(() => {
    const refs = new Set(code.map((c) => c.ref));
    return mergeLinks(all, opened.links).filter((l) => refs.has(l.from) && refs.has(l.to));
  }, [all, code, opened]);
  const sel = code.find((c) => c.ref === selected) ?? null;
  const most = Math.min(MOST_DRAWN, answer.code.length);

  async function open(ref: string, follow: "calls" | "callers") {
    setBusy(true);
    setNote(null);
    try {
      const r = await askApi.around(q.id, ref, follow, code.map((c) => c.ref));
      setOpened((o) => ({ code: [...o.code, ...r.code], links: mergeLinks(o.links, r.links) }));
      setNote(
        r.code.length === 0
          ? `All of its ${follow} are in the drawing.`
          : `Added ${r.code.length}.` + (r.left_out > 0 ? ` ${fmtCount(r.left_out)} are left: click again.` : ""),
      );
    } catch (e) {
      setNote((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const shown = (ref: string, side: "from" | "to") =>
    new Set(links.filter((l) => l[side] === ref && l.relation !== "method").map((l) => l.from + l.to)).size;

  return (
    <div className="ans-draw">
      <CodeDrawing code={code} links={links} selected={selected} onSelect={(r) => (setNote(null), onSelect(r))} />
      <div className="ans-bar">
        {sel ? (
          <>
            <div className="ans-sel">
              <b className="mono">{sel.name}</b>
              <span className="mono" title={sel.file}>
                {sel.file}
                {sel.line ? `:${sel.line}` : ""}
              </span>
              {sel.prints.slice(0, 3).map((p, i) => (
                <code key={i}>{p.text}</code>
              ))}
              {sel.comments.slice(0, 2).map((c, i) => (
                <em key={i}>{c.text}</em>
              ))}
            </div>
            <div className="ans-acts">
              <button className="ebtn sm" disabled={busy || !sel.callers} onClick={() => open(sel.ref, "callers")}>
                Callers {shown(sel.ref, "to")} of {fmtCount(sel.callers)}
              </button>
              <button className="ebtn sm" disabled={busy || !sel.calls} onClick={() => open(sel.ref, "calls")}>
                Calls {shown(sel.ref, "from")} of {fmtCount(sel.calls)}
              </button>
              {note && <span className="hint">{note}</span>}
            </div>
          </>
        ) : (
          <span className="hint">
            Callers are on the left, what they call on the right. Numbered boxes with a red edge are in the answer.
            Click a box for its file, its log texts, and to open its callers and calls.
          </span>
        )}
        {drawn < most && (
          <button className="elk" onClick={() => setDrawn(most)}>
            Draw {most} of the {answer.code.length} functions
          </button>
        )}
      </div>
    </div>
  );
}

// -- the code ----------------------------------------------------------------------------------
function CodeList({
  answer,
  logs,
  selected,
  onSelect,
}: {
  answer: CodeAnswer;
  logs: CodeLogs | null;
  selected: string | null;
  onSelect: (ref: string) => void;
}) {
  const names = useMemo(() => new Map(answer.code.map((c) => [c.n, c.name])), [answer]);
  const first = useMemo(() => {
    let at = 0;
    return new Map(answer.code.map((c) => [c.ref, (at += c.prints.length) - c.prints.length]));
  }, [answer]);
  useEffect(() => {
    if (selected) document.getElementById(`code-${selected}`)?.scrollIntoView?.({ block: "nearest" });
  }, [selected]);
  const cited = answer.code.filter((c) => c.cited);
  const near = answer.code.filter((c) => !c.cited);
  const left = answer.found - answer.code.length;

  const row = (c: CodeEntry) => {
    const out = answer.links.filter((l) => l.from === c.n);
    return (
      <li key={c.ref} id={`code-${c.ref}`} className={c.ref === selected ? "on" : ""} onClick={() => onSelect(c.ref)}>
        <span className="ans-n still">{c.n}</span>
        <div>
          <b className="mono">{c.name}</b> <span className="muted">{c.kind}</span>
          <span className="cl-at mono">
            {c.file}
            {c.line ? `:${c.line}` : ""}
          </span>
          {c.signature && <span className="cl-at mono">{c.signature}</span>}
          {c.comments.map((x, i) => (
            <em key={i}>{x.text}</em>
          ))}
          {c.prints.map((p, i) => {
            const n = logs?.texts?.[first.get(c.ref)! + i]?.count;
            return (
              <span className="cl-log" key={i}>
                <span className="mono muted">L{p.line ?? "?"}</span> <code>{p.text}</code>
                {n != null && <span className={n ? "cl-hits" : "muted"}> {count(n, "log line")}</span>}
              </span>
            );
          })}
          {out.length > 0 && (
            <span className="cl-calls">
              {out.map((l) => (
                <span key={l.to} className={l.inferred ? "guess" : ""}>
                  {relationWords(l.relation)} {names.get(l.to)} [{l.to}]{l.line ? ` in line ${l.line}` : ""}
                  {l.inferred ? " (inferred)" : ""}
                </span>
              ))}
            </span>
          )}
        </div>
      </li>
    );
  };

  return (
    <div className="ans-list" tabIndex={0}>
      <h3>In the answer</h3>
      <ul>{cited.map(row)}</ul>
      {near.length > 0 && (
        <>
          <h3>Near it</h3>
          <ul>{near.map(row)}</ul>
        </>
      )}
      <p className="hint">
        {left > 0
          ? `The look-ups found ${answer.more ? "more than " : ""}${fmtCount(answer.found)} functions, classes and files. ` +
            `Listed: those the answer names and the nearest to them. ${fmtCount(left)} are left out: ask about one of these to go on from there.`
          : "This is everything the look-ups found."}
      </p>
    </div>
  );
}

// -- the log lines -----------------------------------------------------------------------------
function Logs({ q, answer, onChange }: { q: CodeQuestion; answer: CodeAnswer; onChange: (q: CodeQuestion) => void }) {
  const logs = q.logs;
  const withLogs = useInvestigationsWithLogs(q.project.key);
  const [pick, setPick] = useState("");
  const [error, setError] = useState<string | null>(null);
  const search = (investigation: string) => {
    setError(null);
    askApi.searchLogs(q.id, investigation).then(onChange, (e: Error) => setError(e.message));
  };

  const chooser = (
    <div className="lg-pick">
      <InvestigationSelect
        list={withLogs}
        value={pick}
        onChange={setPick}
        none={withLogs.length ? "Pick an investigation…" : "No investigation of this project has log files"}
        label="Investigation whose log files are filtered"
      />
      <button className="ebtn sm" disabled={!pick} onClick={() => search(pick)}>
        Filter its log files
      </button>
    </div>
  );

  if (logs && OPEN.has(logs.status)) {
    return (
      <div className="lg-empty" role="status">
        <span className="working">
          <span className="dots">
            <i />
            <i />
            <i />
          </span>
          Looking through the log files…
        </span>
        <p className="hint">Every line is read once. For several gigabytes this takes minutes.</p>
      </div>
    );
  }
  if (!logs || logs.status !== "done" || q.files_deleted) {
    return (
      <div className="lg-empty">
        {q.files_deleted ? (
          <p>The log files of that investigation were deleted, and the lines found in them too.</p>
        ) : logs?.error ? (
          <p>{logs.error}</p>
        ) : (
          <p>
            See the log lines that this code can have printed: pick an investigation, and LUMINA filters its log files
            by the {count(logTexts(answer).length, "log text")} of this code.
          </p>
        )}
        {logs?.status !== "none" && chooser}
        {error && <div className="error">{error}</div>}
      </div>
    );
  }
  return <Lines key={logs.found_lines} q={q} answer={answer} logs={logs} chooser={chooser} error={error} />;
}

function Lines({
  q,
  answer,
  logs,
  chooser,
  error,
}: {
  q: CodeQuestion;
  answer: CodeAnswer;
  logs: CodeLogs;
  chooser: React.ReactNode;
  error: string | null;
}) {
  const texts = useMemo(() => logTexts(answer), [answer]);
  const counts = useMemo(() => texts.map((t) => logs.texts?.[t.i]?.count ?? null), [texts, logs]);
  const [on, setOn] = useState(() => firstTicked(texts, counts));
  const [lines, setLines] = useState<CodeLine[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [change, setChange] = useState(false);
  const ids = useMemo(() => [...on].sort((a, b) => a - b), [on]);

  useEffect(() => {
    let live = true;
    askApi.lines(q.id, ids, 0, LINES).then(
      (r) => {
        if (!live) return;
        setLines(r.lines);
        setTotal(r.total);
        setFailed(null);
      },
      (e: Error) => live && setFailed(e.message),
    );
    return () => {
      live = false;
    };
  }, [q.id, ids]);

  const found = texts.filter((t) => (counts[t.i] ?? 0) > 0);
  const none = texts.filter((t) => counts[t.i] === 0);
  const short = texts.filter((t) => counts[t.i] === null);
  const files = logs.files ?? [];
  const toggle = (i: number) =>
    setOn((s) => {
      const next = new Set(s);
      if (!next.delete(i)) next.add(i);
      return next;
    });

  return (
    <div className="lg">
      <div className="lg-top">
        <span>
          <Link to={`/investigations/${q.investigation_id}`} title={q.investigation_title ?? ""}>
            {q.investigation_ticket ?? q.investigation_title}
          </Link>
          : <b>{fmtCount(logs.found_lines)}</b> of {fmtCount(logs.searched_lines)} lines in {count(files.length, "file")}{" "}
          fit the log texts of this code.
        </span>
        <button className="elk" aria-expanded={change} onClick={() => setChange(!change)}>
          Other log files
        </button>
        {ids.length > 0 && (total ?? 0) > 0 && (
          <a className="ebtn sm" href={askApi.linesFile(q.id, ids)} download>
            Download {fmtCount(total)} lines
          </a>
        )}
      </div>
      {change && chooser}
      {(logs.not_searched?.length ?? 0) > 0 && (
        <p className="hint lg-note">Not searched, because they aren't text: {logs.not_searched!.join(", ")}</p>
      )}
      {(error ?? failed) && <div className="error lg-note">{error ?? failed}</div>}
      <div className="lg-grid">
        <div className="lg-texts" tabIndex={0} aria-label="Log texts">
          {found.length > 0 && (
            <div className="lg-all">
              <button className="elk" onClick={() => setOn(new Set(found.map((t) => t.i)))}>
                All
              </button>
              <button className="elk" onClick={() => setOn(new Set())}>
                None
              </button>
            </div>
          )}
          {found.map((t) => (
            <label key={t.i}>
              <input type="checkbox" checked={on.has(t.i)} onChange={() => toggle(t.i)} />
              <span>
                <span className="lg-t">{t.text}</span>
                <span className="hint">
                  {t.code.name} · {count(counts[t.i]!, "line")}
                </span>
              </span>
            </label>
          ))}
          {none.length > 0 && (
            <details>
              <summary>{count(none.length, "log text")} without a line</summary>
              <p className="hint">
                That doesn't show that this code didn't run: the log level can be off, or the files can miss that time.
              </p>
              {none.map((t) => (
                <p key={t.i}>
                  <span className="lg-t">{t.text}</span>
                  <span className="hint">
                    {t.code.name}, {place({ file: t.code.file, line: t.line })}
                  </span>
                </p>
              ))}
            </details>
          )}
          {short.length > 0 && (
            <p className="hint">{count(short.length, "log text")} with too little fixed text to look for.</p>
          )}
        </div>
        <div className="lg-lines" tabIndex={0} aria-label="Log lines">
          {lines.map((l) => (
            <div key={`${l.path}:${l.line_no}`} className={`lg-l ${l.level ?? ""}`}>
              <span className="lg-at" title={l.path}>
                <LogLink id={q.investigation_id ?? ""} at={`${l.path}:${l.line_no}`}>
                  {l.path.split("/").pop()}:{l.line_no}
                </LogLink>
              </span>
              <span className="lg-n">
                {[...new Set(l.texts.map((i) => texts[i]?.code.n))].map((n) => `[${n}]`).join("")}
              </span>
              <span className="lg-x">{l.text}</span>
            </div>
          ))}
          {total === 0 && (
            <p className="hint">
              {found.length ? "Tick a log text to see its lines." : "None of the log texts of this code is in these files."}
            </p>
          )}
          {total !== null && total > lines.length && (
            <button
              className="elk"
              onClick={() =>
                askApi.lines(q.id, ids, lines.length, LINES).then(
                  (r) => setLines((x) => [...x, ...r.lines]),
                  (e: Error) => setFailed(e.message),
                )
              }
            >
              Show {fmtCount(Math.min(LINES, total - lines.length))} more of {fmtCount(total - lines.length)}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
