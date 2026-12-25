import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, goodRunApi, type Compared, type CompareLine, type GoodRunFound } from "../api";
import { beginAt, foundFor, gapText, itemsOf, laterBy, rowOf, viewsOf, type Item, type View } from "../compareRows";
import { clock, GoodRunChip, KindChip, nameOf } from "../components/GoodRun";
import { LogView } from "../components/LogView";
import { count, shorten } from "../format";
import { askPage, logPage, parseCitation, parsePlace, type LogPlace } from "../logPlace";
import { useAsync } from "../useAsync";

const ROW = 24; // px; the height of every row in .gr-in (styles.css)
const SPARE = 20; // rows drawn above and below what is in view
const CHUNK = 400; // lines asked for at once
const LONGEST = 3600; // seconds that can be compared

/** A log and the good run side by side, in a browser tab of its own. The address says where both are
 * lined up; without that, it shows what the agent compared last. No model is needed for it. */
export function ComparePage() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const inv = useAsync(() => api.investigation(id), [id]);
  const found = useAsync(() => goodRunApi.found(id), [id]);
  const last = found.data?.comparisons.at(-1);
  const good = params.get("good") ?? (last ? `${last.good.path}:${last.good.line}` : "");
  const problem = params.get("problem") ?? (last ? `${last.problem.path}:${last.problem.line}` : "");
  const agent = useMemo(() => foundFor(found.data?.comparisons ?? [], good, problem), [found.data, good, problem]);
  const num = (key: "before" | "after") => (params.has(key) ? Number(params.get(key)) : agent?.[key]);
  const around = { before: num("before"), after: num("after"), only: params.get("only") ?? agent?.only };
  const ready = !!found.data && !!good && !!problem;
  const compared = useAsync(
    () => (ready ? goodRunApi.compare(id, good, problem, around) : Promise.resolve(undefined)),
    [id, ready, good, problem, around.before, around.after, around.only],
  );
  const [hand, setHand] = useState<ByHand | null>(null);
  const name = inv.data ? (inv.data.ticket_key ?? inv.data.title) : "";

  useEffect(() => {
    const before = document.title;
    document.title = `Compare with the good run${name && ` · ${shorten(name, 60)}`}`;
    return () => {
      document.title = before;
    };
  }, [name]);

  function change(next: Record<string, string>, drop: string[] = []) {
    setParams(
      (p) => {
        const q = new URLSearchParams(p);
        for (const key of drop) q.delete(key);
        for (const [key, value] of Object.entries(next)) q.set(key, value);
        return q;
      },
      { replace: true },
    );
  }

  const title = (
    <div className="lv-name">
      <strong>Compare with the good run</strong>
      {inv.data && (
        <span className="muted" title={inv.data.title}>
          {[inv.data.ticket_key, inv.data.title].filter(Boolean).join(" · ")}
        </span>
      )}
    </div>
  );
  const back = (
    <Link className="ebtn" to={`/investigations/${id}`} title={inv.data?.title}>
      {inv.data?.ticket_key ?? "Investigation"}
    </Link>
  );

  if (hand) {
    return (
      <main className="lpage gr-page">
        <div className="lv-h">
          {title}
          {back}
        </div>
        <LineUp
          id={id}
          hand={hand}
          setHand={setHand}
          compare={() => {
            change(
              { good: `${hand.goodAt.path}:${hand.good}`, problem: `${hand.problemAt.path}:${hand.problem}` },
              ["at", "before", "after", "only"],
            );
            setHand(null);
          }}
        />
      </main>
    );
  }
  const error = inv.error ?? found.error ?? compared.error;
  const data = compared.data;
  const lineUp = () => {
    const [g, p] = [parsePlace(good), parsePlace(problem)];
    if (g && p) setHand({ goodAt: g, problemAt: p, good: g.first, problem: p.first });
  };
  if (error || !data) {
    return (
      <main className="lpage gr-page">
        <div className="lv-h">
          {title}
          {back}
        </div>
        <div className={`lv-none${error ? "" : " muted"}`} role={error ? "alert" : "status"}>
          {error ??
            (found.data && !ready
              ? "LUMINA hasn't compared a log with a good run in this investigation yet."
              : "Comparing both logs…")}
          {error && parseCitation(good) && parseCitation(problem) && !inv.error && (
            <>
              {" "}
              <button type="button" className="lkr" onClick={lineUp}>
                Line them up somewhere else
              </button>
            </>
          )}
        </div>
      </main>
    );
  }
  return (
    <main className="lpage gr-page" aria-label="Good run and problem side by side">
      <SideBySide
        key={`${good} ${problem}`}
        id={id}
        data={data}
        agent={agent}
        at={params.get("at") ?? ""}
        setAt={(at) => change({ at })}
        lineUp={lineUp}
        after={around.after ?? 60}
        setAfter={(after) => change({ after: String(after) })}
        loading={compared.loading}
        title={title}
        back={back}
      />
    </main>
  );
}

const refsOf = (data: Compared, it: Item) => [
  ...it.problem.slice(0, 1).map((n) => `${data.problem.path}:${n}`),
  ...it.good.slice(0, 1).map((n) => `${data.good.path}:${n}`),
];

function SideBySide({
  id,
  data,
  agent,
  at,
  setAt,
  lineUp,
  after,
  setAfter,
  loading,
  title,
  back,
}: {
  id: string;
  data: Compared;
  agent: GoodRunFound | undefined;
  /** A line of the difference that is shown. */
  at: string;
  setAt: (ref: string) => void;
  lineUp: () => void;
  after: number;
  setAfter: (seconds: number) => void;
  loading: boolean;
  title: ReactNode;
  back: ReactNode;
}) {
  const [opened, setOpened] = useState<"all" | Set<number>>(new Set());
  const items = useMemo(() => itemsOf(data, agent), [data, agent]);
  const views = useMemo(() => viewsOf(data, items, opened), [data, items, opened]);
  const asked = items.findIndex((it) => {
    const lines = (path: string, all: number[]) => all.some((n) => `${path}:${n}` === at);
    return lines(data.good.path, it.good) || lines(data.problem.path, it.problem);
  });
  const begin = useMemo(() => beginAt(viewsOf(data, items, new Set()), items), [data, items]);
  const now = asked >= 0 ? asked : begin;
  const item: Item | undefined = items[now];
  const go = (way: 1 | -1) => setAt(refsOf(data, items[(now + way + items.length) % items.length])[0]);

  const box = useRef<HTMLDivElement>(null);
  const [top, setTop] = useState(0);
  const [height, setHeight] = useState(600);
  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(() => setHeight(el.clientHeight));
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  // The chosen difference comes into view, also when lines above it were opened.
  const all = opened === "all";
  useLayoutEffect(() => {
    const el = box.current;
    const row = rowOf(views, items, now);
    if (!el || row < 0) return;
    el.scrollTop = Math.max(0, row * ROW - el.clientHeight * 0.4);
    setTop(el.scrollTop);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [now, items, all]);

  const from = Math.max(0, Math.floor(top / ROW) - SPARE);
  const to = Math.min(views.length, Math.ceil((top + height) / ROW) + SPARE);
  const drawn = views.slice(from, to);
  const extra = useLines(id, data, drawn);

  const next = Math.min(LONGEST, after * 5);
  const cell = (side: "good" | "problem", line: CompareLine | null | undefined, look: string, note = "") => {
    const level = line?.level === "E" || line?.level === "F" ? " E" : line?.level === "W" ? " W" : "";
    return (
      <div className={`gr-c ${line ? look : "none"}${level}`} title={line?.text}>
        {line ? (
          <>
            <a
              className="gr-n"
              href={logPage(id, `${data[side].path}:${line.line}`)}
              target="_blank"
              rel="noopener"
              title="Open this line in the log"
              tabIndex={-1}
            >
              {line.line}
            </a>
            <span className="gr-t">{clock(line.at)}</span>
            <span className="gr-x">{line.text}</span>
          </>
        ) : (
          <span className="gr-note">{note}</span>
        )}
      </div>
    );
  };

  function draw(v: View): ReactNode {
    if (v.what === "zero") {
      const step = agent?.lined_up_at ?? data.rows.find((r) => r.good?.line === data.good.line)?.good?.text ?? "";
      return (
        <div className="gr-cut">
          <span title={step}>Lined up here: {step}</span>
          <button type="button" className="lkr" onClick={lineUp}>
            Change
          </button>
        </div>
      );
    }
    if (v.what === "first") return <div className="gr-cut first">First difference</div>;
    if (v.what === "end") {
      const end = data.until === null ? "The comparison ends here." : `Compared until ${clock(data.until)} s.`;
      return (
        <div className="gr-cut end">
          <span>{end}</span>
          {data.until !== null && data.until >= after && after < LONGEST && (
            <button type="button" className="lkr" onClick={() => setAfter(next)}>
              Compare until +{next} s
            </button>
          )}
        </div>
      );
    }
    if (v.what === "gap") {
      const open = all || (opened as Set<number>).has(v.gap);
      return (
        <button
          type="button"
          className="gr-gap"
          aria-expanded={open}
          title={open ? "Hide these lines" : "Show these lines"}
          disabled={all}
          onClick={() =>
            setOpened((was) => {
              const set = new Set(was === "all" ? [] : was);
              if (!set.delete(v.gap)) set.add(v.gap);
              return set;
            })
          }
        >
          <span>{gapText(v.row.good_gap, v.row.often)}</span>
          <i />
          <span>{gapText(v.row.problem_gap, v.row.often)}</span>
        </button>
      );
    }
    if (v.what === "extra") {
      const line = (side: "good" | "problem") => (v[side] ? (extra(side, v[side]) ?? dots(v[side])) : null);
      return (
        <div className="gr-row">
          {cell("good", line("good"), "dim")}
          <div className="gr-m" />
          {cell("problem", line("problem"), "dim")}
        </div>
      );
    }
    const { row } = v;
    const its = items[v.item];
    const by = row.what === "same" ? laterBy(row.good, row.problem) : null;
    const look = its || row.difference ? (row.what === "same" || row.other ? "order" : row.good ? "gone" : "fresh") : row.what === "same" ? "" : "dim";
    const mine = row.good ?? row.problem;
    const o = row.other;
    const note = o
      ? `${(o.at ?? o.line) > (mine?.at ?? mine?.line ?? 0) ? "↓" : "↑"} here${o.at === null ? "" : ` at ${clock(o.at)}`}, line ${o.line}`
      : "no such line";
    return (
      <div className={`gr-row${its && v.item === now ? " on" : ""}${its?.group === "aside" ? " aside" : ""}`}>
        {cell("good", row.good, look, note)}
        <div className={`gr-m${by !== null && (its || row.difference) ? " much" : ""}`}>{row.what !== "same" ? "" : by === null ? "same" : `${clock(by)} s`}</div>
        {cell("problem", row.problem, look, note)}
      </div>
    );
  }

  return (
    <>
      <div className="lv-h">
        {title}
        <label className="gr-ck">
          <input type="checkbox" checked={all} onChange={(e) => setOpened(e.target.checked ? "all" : new Set())} />
          Show lines that come all the time
        </label>
        {items.length > 0 && (
          <span className="lv-find gr-nav">
            <span role="status">
              Difference {now + 1} of {items.length}
            </span>
            <button type="button" aria-label="Previous difference" title="Previous difference" onClick={() => go(-1)}>
              ↑
            </button>
            <button type="button" aria-label="Next difference" title="Next difference" onClick={() => go(1)}>
              ↓
            </button>
          </span>
        )}
        {back}
      </div>
      {item ? (
        <div className="gr-info">
          <KindChip kind={item.kind} first={item.group === "first"} />
          <p title={`${item.title} ${item.why}`}>
            <b>{item.title}</b> {item.group === "aside" && "Set aside: "}
            {item.group === "not_looked" && "LUMINA's agent didn't look at this one. "}
            {item.why}
          </p>
          <a
            href={askPage(id, ...refsOf(data, item).map(parseCitation).filter((p) => p !== null))}
            target="_blank"
            rel="noopener"
            title="Opens the investigation with these lines in the message box"
          >
            Ask about this
          </a>
        </div>
      ) : (
        <div className="gr-info">
          <p>No differences in the lines that were compared.</p>
        </div>
      )}
      {(data.notes.length > 0 || loading) && (
        <div className="gr-notes" role="note">
          {loading ? "Comparing…" : data.notes.join(" ")}
        </div>
      )}
      <div className="gr-heads">
        <Head side={data.good} chip={<GoodRunChip />} />
        <div className="gr-mid">Time</div>
        <Head side={data.problem} chip={<span className="gr-chip bad">With the problem</span>} />
      </div>
      <div
        className="gr-box"
        ref={box}
        tabIndex={0}
        aria-label="Log lines side by side"
        onScroll={(e) => setTop(e.currentTarget.scrollTop)}
      >
        <div className="gr-in" style={{ height: views.length * ROW }}>
          {drawn.map((v, i) => (
            <div key={from + i} className="gr-at" style={{ top: (from + i) * ROW }}>
              {draw(v)}
            </div>
          ))}
        </div>
      </div>
    </>
  );
}

const dots = (line: number): CompareLine => ({ line, at: null, level: "", text: "…" });

function Head({ side, chip }: { side: Compared["good"]; chip: ReactNode }) {
  return (
    <div>
      {chip}
      <b className="mono" title={side.path}>
        {nameOf(side.path)}
      </b>
      <span className="muted">
        {count(side.lines, "line")}
        {side.starts && ` · ${side.starts}`}
      </span>
    </div>
  );
}

/** Lines of the opened gaps: loaded when they come into view. */
function useLines(id: string, data: Compared, drawn: View[]) {
  const chunks = useRef(new Map<string, CompareLine[] | null>()); // null: asked for
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);
  const keyOf = (side: string, line: number) => `${side} ${Math.floor((line - 1) / CHUNK)}`;
  const wanted = new Set<string>();
  for (const v of drawn) {
    if (v.what !== "extra") continue;
    if (v.good) wanted.add(keyOf("good", v.good));
    if (v.problem) wanted.add(keyOf("problem", v.problem));
  }
  const missing = [...wanted].filter((k) => !chunks.current.has(k)).join(",");
  useEffect(() => {
    if (!missing) return;
    // Not for every chunk that flies by while someone drags the scroll bar.
    const timer = window.setTimeout(() => {
      for (const key of missing.split(",")) {
        const [name, n] = key.split(" ");
        const side = name === "good" ? data.good : data.problem;
        chunks.current.set(key, null);
        goodRunApi.lines(id, `${side.path}:${side.line}`, Number(n) * CHUNK + 1, CHUNK).then(
          (lines) => {
            chunks.current.set(key, lines);
            if (live.current) redraw();
          },
          () => chunks.current.delete(key),
        );
      }
    }, 40);
    return () => window.clearTimeout(timer);
  }, [missing, id, data]);
  return useCallback(
    (side: "good" | "problem", line: number) => chunks.current.get(keyOf(side, line))?.[(line - 1) % CHUNK],
    [],
  );
}

interface ByHand {
  /** Where each log is opened, and the line that is clicked now; 0 for none. */
  goodAt: LogPlace;
  problemAt: LogPlace;
  good: number;
  problem: number;
}

/** Both logs as they are, to click the same step in each. */
function LineUp({
  id,
  hand,
  setHand,
  compare,
}: {
  id: string;
  hand: ByHand;
  setHand: (next: ByHand | null) => void;
  compare: () => void;
}) {
  const latest = useRef(hand);
  latest.current = hand;
  const picked = (side: "good" | "problem") => (place: LogPlace) => {
    latest.current = { ...latest.current, [side]: place.first };
    setHand(latest.current);
  };
  return (
    <>
      <div className="gr-info hand">
        <p>
          <b>Click the line number of the same step in both logs:</b> the last one that surely went well in both, for
          example what the user did before it failed.
        </p>
        <button type="button" className="ebtn sm red" disabled={!hand.good || !hand.problem} onClick={compare}>
          Compare from here
        </button>
        <button type="button" className="ebtn sm" onClick={() => setHand(null)}>
          Cancel
        </button>
      </div>
      <div className="gr-heads two">
        <div>
          <GoodRunChip /> {hand.good ? `Line ${hand.good}` : "No line clicked yet"}
        </div>
        <div>
          <span className="gr-chip bad">With the problem</span> {hand.problem ? `Line ${hand.problem}` : "No line clicked yet"}
        </div>
      </div>
      <div className="gr-hand">
        <LogView id={id} place={hand.goodAt} onMark={picked("good")} />
        <LogView id={id} place={hand.problemAt} onMark={picked("problem")} />
      </div>
    </>
  );
}
