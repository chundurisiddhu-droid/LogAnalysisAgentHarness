import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useReducer,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { logApi, type LogFound, type LogLine, type LogPart } from "../api";
import { copyText } from "../copyText";
import { count, fmtBytes } from "../format";
import { askPage, linesText, logPage, placeText, type LogPlace } from "../logPlace";

const ROW = 20; // px; the height of .lv-l in styles.css
const CHUNK = 400; // lines asked for at once
const KEEP = 60; // chunks kept in memory
const SPARE = 25; // lines drawn above and below what is in view
const SPAN = 500_000; // lines in the scroller: browsers can't scroll further than about 17 million px
const EDGE = 2000; // lines from its end where the scroller moves on

type Lines = { first: number; last: number };
type Hit = LogFound & { text: string; at: number };

const between = (n: number, low: number, high: number) => Math.max(low, Math.min(n, high));

/** A log of any size, opened at a cited line. Only the lines in view are loaded and drawn. */
export function LogView(props: {
  id: string;
  place: LogPlace;
  /** Buttons at the end of the first row, for example Close. */
  children?: ReactNode;
  /** Hears which lines are marked. */
  onMark?: (place: LogPlace) => void;
}) {
  // Another file is another view; another line in the same file only moves this one.
  return <OneLog key={`${props.id} ${props.place.path}`} {...props} />;
}

function OneLog({ id, place, children, onMark }: Parameters<typeof LogView>[0]) {
  const { path } = place;
  const box = useRef<HTMLDivElement>(null);
  const chunks = useRef(new Map<number, LogLine[] | null>()); // null: asked for
  const live = useRef(true);
  const goal = useRef<Lines | null>(null); // lines to bring into view
  const shift = useRef(0); // px the scroller has to move when its lines change
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  const [info, setInfo] = useState<LogPart | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hint, setHint] = useState<string | null>(null);
  const [base, setBase] = useState(0); // lines above the first one in the scroller
  const [top, setTop] = useState(0);
  const [height, setHeight] = useState(600);
  const [marked, setMarked] = useState<Lines>({ first: 0, last: 0 });
  const total = info?.total ?? 0;
  const span = Math.min(SPAN, total);

  const load = useCallback(
    (n: number) => {
      const known = chunks.current;
      if (known.has(n)) return;
      known.set(n, null);
      logApi.lines(id, path, n * CHUNK + 1, CHUNK).then(
        (part) => {
          if (!live.current) return;
          known.set(n, part.lines);
          if (known.size > KEEP) {
            const far = [...known.keys()].sort((a, b) => Math.abs(b - n) - Math.abs(a - n));
            for (const k of far.slice(0, known.size - KEEP)) known.delete(k);
          }
          setInfo((before) => before ?? part);
          setError(null);
          redraw();
        },
        (e: Error) => {
          known.delete(n);
          if (live.current) setError(e.message);
        },
      );
    },
    [id, path],
  );

  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);

  /** Brings lines into the middle, and marks them. */
  const show = useCallback(
    (lines: Lines, mark = true) => {
      setHint(null);
      if (mark) setMarked(lines);
      if (!total) return;
      const first = between(lines.first, 1, total);
      goal.current = { first, last: between(lines.last, first, total) };
      if (first <= base || goal.current.last > base + span) {
        setBase(between(first - Math.floor(SPAN / 2), 0, total - span));
      }
      redraw();
    },
    [total, base, span],
  );

  // The first lines to arrive say how long the file is; then the cited line can be shown.
  useEffect(() => {
    load(Math.floor(Math.max(0, place.first - 1) / CHUNK));
  }, [load, place.first]);
  useEffect(() => {
    if (!total) return;
    show({ first: place.first, last: place.last });
    if (place.first > total) setHint(`This log has only ${count(total, "line")}.`);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [total, place]);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    if (shift.current) {
      el.scrollTop += shift.current;
      shift.current = 0;
    }
    const to = goal.current;
    if (!to) return;
    goal.current = null;
    const room = el.clientHeight;
    const tall = (to.last - to.first + 1) * ROW;
    const above = tall > room * 0.8 ? 3 * ROW : (room - tall) / 2;
    el.scrollTop = Math.max(0, (to.first - 1 - base) * ROW - above);
    setTop(el.scrollTop);
  });

  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(() => setHeight(el.clientHeight));
    watch.observe(el);
    return () => watch.disconnect();
  }, [total > 0]);

  const from = between(Math.floor(top / ROW) - SPARE, 0, span);
  const to = between(Math.ceil((top + height) / ROW) + SPARE, 0, span);
  const firstChunk = Math.floor((base + from) / CHUNK);
  const lastChunk = Math.floor(Math.max(base + from, base + to - 1) / CHUNK);
  useEffect(() => {
    if (!total) return;
    // Not for every chunk that flies by while someone drags the scroll bar.
    const timer = window.setTimeout(() => {
      for (let n = firstChunk; n <= lastChunk; n++) load(n);
    }, 40);
    return () => window.clearTimeout(timer);
  }, [total, firstChunk, lastChunk, load]);

  function scrolled(el: HTMLDivElement) {
    setTop(el.scrollTop);
    if (shift.current) return;
    const at = el.scrollTop / ROW;
    const move = Math.floor(SPAN / 2);
    const next =
      base > 0 && at < EDGE
        ? Math.max(0, base - move)
        : base + span < total && at + height / ROW > span - EDGE
          ? Math.min(total - span, base + move)
          : base;
    if (next !== base) {
      shift.current = (base - next) * ROW;
      setBase(next);
    }
  }

  const middle = () => between(base + Math.round((top + height / 2) / ROW), 1, Math.max(1, total));
  const now: LogPlace = { path, ...marked };
  useEffect(() => {
    if (marked.first) onMark?.({ path, ...marked });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [marked]);

  // -- finding text --------------------------------------------------------------------------
  const [text, setText] = useState("");
  const [hit, setHit] = useState<Hit | null>(null);
  const [finding, setFinding] = useState(false);

  function land(found: Hit) {
    setHit(found);
    const line = found.lines[found.at];
    if (line) show({ first: line, last: line });
  }

  async function search(what: string, near: number, way: 1 | -1, wrapped = false): Promise<void> {
    const found = await logApi.find(id, path, what, near);
    if (!live.current) return;
    const at = way > 0 ? found.lines.findIndex((n) => n >= near) : found.lines.findLastIndex((n) => n < near);
    // Nothing further on: go on at the other end of the file.
    if (at < 0 && found.total && !wrapped) return search(what, way > 0 ? 1 : total + 1, way, true);
    land({ ...found, text: what, at });
  }

  async function find(way: 1 | -1) {
    const what = text.trim();
    if (!what || finding) return;
    setHint(null);
    if (hit?.text === what) {
      const at = hit.at + way;
      if (hit.lines[at]) return land({ ...hit, at });
      if (!hit.total) return;
    }
    const here = hit?.text === what ? hit.lines[hit.at] : 0;
    setFinding(true);
    try {
      await search(what, here ? here + (way > 0 ? 1 : 0) : marked.first || middle(), way);
    } catch (e) {
      setHint((e as Error).message);
    } finally {
      if (live.current) setFinding(false);
    }
  }

  // -- a line or a time ----------------------------------------------------------------------
  const [where, setWhere] = useState("");
  async function jump(e: FormEvent) {
    e.preventDefault();
    const what = where.trim();
    if (!what) return;
    if (/^[\d,]+$/.test(what)) {
      const line = Number(what.replace(/,/g, ""));
      const real = between(line, 1, total);
      show({ first: real, last: real });
      if (line > total) setHint(`This log has only ${count(total, "line")}.`);
      return;
    }
    try {
      const { line } = await logApi.time(id, path, what, middle());
      show({ first: line, last: line });
    } catch (err) {
      setHint((err as Error).message);
    }
  }

  // -- marking lines, and what to do with them -------------------------------------------------
  const [copied, setCopied] = useState<string | null>(null);
  function pick(n: number, more: boolean) {
    setCopied(null);
    setMarked((m) =>
      more && m.first ? { first: Math.min(m.first, n), last: Math.max(m.last, n) } : { first: n, last: n },
    );
  }
  function copyLink() {
    copyText(window.location.origin + logPage(id, placeText(now))).then(
      () => setCopied("Link copied"),
      () => setCopied("Copy failed"),
    );
    window.setTimeout(() => live.current && setCopied(null), 4000);
  }

  const findBox = useRef<HTMLInputElement>(null);
  function keys(e: KeyboardEvent) {
    // The browser's own search sees only the lines that are drawn.
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
      e.preventDefault();
      findBox.current?.select();
    }
  }

  const name = path.split("/").pop() ?? path;
  const rows = [];
  for (let i = from; i < to; i++) {
    const n = base + i + 1;
    const line = chunks.current.get(Math.floor((n - 1) / CHUNK))?.[(n - 1) % CHUNK];
    const on = n >= marked.first && n <= marked.last;
    const cited = n >= place.first && n <= place.last;
    rows.push(
      <div
        key={n}
        className={`lv-l ${line?.level ?? ""}${on ? " on" : ""}${cited ? " cited" : ""}`}
        style={{ top: i * ROW }}
      >
        <button
          type="button"
          className="lv-n"
          tabIndex={-1}
          title="Click to mark this line, Shift+click for several"
          aria-label={`Line ${n}`}
          onClick={(e) => pick(n, e.shiftKey)}
        >
          {n}
        </button>
        <span className="lv-x">{line && highlight(line.text, hit?.total ? hit.text : "")}</span>
        {line?.cut && <span className="lv-cut">… this line goes on; download the file to see all of it</span>}
      </div>,
    );
  }
  const shown = [...chunks.current.values()].flatMap((c) => c ?? []);
  const widest = shown.reduce((w, l) => Math.max(w, l.text.length), 0);
  const digits = String(total).length;
  const away = place.first > 0 && (marked.first !== place.first || marked.last !== place.last);
  const outOfView =
    place.first > 0 &&
    ((place.last - base) * ROW < top || (place.first - 1 - base) * ROW > top + height);

  return (
    <section className="lv" aria-label={`Log ${name}`} onKeyDown={keys}>
      <div className="lv-h">
        <div className="lv-name">
          <strong className="mono" title={path}>
            {name}
          </strong>
          {info && (
            <span className="muted">
              {count(total, "line")} · {fmtBytes(info.size)}
              {info.starts && ` · ${info.starts} to ${info.ends}`}
            </span>
          )}
        </div>
        {total > 0 && (
          <>
            <form
              className="lv-find"
              role="search"
              onSubmit={(e) => {
                e.preventDefault();
                void find(1);
              }}
            >
              <input
                ref={findBox}
                aria-label="Find in this log"
                placeholder="Find in this log"
                value={text}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && e.shiftKey) {
                    e.preventDefault();
                    void find(-1);
                  }
                }}
              />
              <span className="lv-hits" role="status">
                {finding
                  ? "Searching…"
                  : hit && hit.text === text.trim()
                    ? hit.total
                      ? `${(hit.skipped + hit.at + 1).toLocaleString("en-GB")} of ${hit.total.toLocaleString("en-GB")}${hit.more ? "+" : ""}`
                      : "Not found"
                    : ""}
              </span>
              <button type="button" aria-label="Previous" title="Previous (Shift+Enter)" onClick={() => void find(-1)}>
                ↑
              </button>
              <button type="submit" aria-label="Next" title="Next (Enter)">
                ↓
              </button>
            </form>
            <form className="lv-jump" onSubmit={jump}>
              <input
                aria-label="Go to a line or a time"
                placeholder="Line or time"
                title={info?.ends ? `A line number, or a time such as ${info.ends}` : "A line number"}
                value={where}
                onChange={(e) => setWhere(e.target.value)}
              />
              <button type="submit">Go</button>
            </form>
          </>
        )}
        {children}
      </div>
      {(marked.first > 0 || hint) && (
        <div className="lv-s">
          {marked.first > 0 && (
            <>
              <span>
                {marked.last > marked.first ? "Lines" : "Line"} <b className="mono">{linesText(marked)}</b>
              </span>
              <button type="button" className="lkr" onClick={copyLink}>
                {copied ?? "Copy link"}
              </button>
              <a href={askPage(id, now)} target="_blank" rel="noopener" title="Opens the investigation with these lines in the message box">
                Ask about {marked.last > marked.first ? "these lines" : "this line"}
              </a>
            </>
          )}
          {(away || outOfView) && (
            <button type="button" className="lkr" onClick={() => show(place)}>
              Back to {linesText(place)}
            </button>
          )}
          {hint && (
            <span className="lv-hint" role="alert">
              {hint}
            </span>
          )}
        </div>
      )}
      {error && (
        <div className="lv-none" role="alert">
          {error}
        </div>
      )}
      {!info && !error && <div className="lv-none muted">Opening the log…</div>}
      {info && total === 0 && <div className="lv-none muted">This file is empty.</div>}
      {total > 0 && (
        <div
          className="lv-box"
          ref={box}
          tabIndex={0}
          aria-label="Log lines"
          onScroll={(e) => scrolled(e.currentTarget)}
          onKeyDown={(e) => {
            // The ends of the file, not of the lines that are in the scroller now.
            if (e.key !== "Home" && e.key !== "End") return;
            e.preventDefault();
            const end = e.key === "Home" ? 1 : total;
            show({ first: end, last: end }, false);
          }}
        >
          <div
            className="lv-in"
            style={{
              height: span * ROW,
              width: `max(100%, calc(${widest + digits}ch + 60px))`,
              ["--lv-n" as string]: `calc(${digits}ch + 26px)`,
            }}
          >
            {rows}
          </div>
        </div>
      )}
    </section>
  );
}

/** The text with what was searched for marked. */
function highlight(text: string, wanted: string): ReactNode {
  if (!wanted) return text;
  const low = text.toLowerCase();
  const find = wanted.toLowerCase();
  const out: ReactNode[] = [];
  let at = 0;
  // Some letters change their length in small letters; then the places wouldn't fit.
  for (let i = low.length === text.length ? low.indexOf(find) : -1; i >= 0; i = low.indexOf(find, at)) {
    out.push(text.slice(at, i), <mark key={i}>{text.slice(i, i + find.length)}</mark>);
    at = i + find.length;
  }
  return at ? [...out, text.slice(at)] : text;
}
