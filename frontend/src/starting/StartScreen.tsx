import "./starting.css";

import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type Investigation, type StartStatus } from "../api";
import { count } from "../format";
import { useAdminToken } from "../identity";
import { Flow, isDone, READY_MS, type View } from "./flow";
import { flyToBrand, shrinkToCorner } from "./leave";
import { Scene } from "./Scene";
import { Stage } from "./Stage";
import { follow, isFresh, lessMotion, notFresh, startedHere, watchStart } from "./watch";

const CARRIES_ON =
  "You can leave this page or close the window. LUMINA carries on, and the investigation stays under Recent.";
const NOTHING_LOST = "Nothing is lost: the ticket, the files and your text are still there.";
/** After so long at one step fewer pictures a second are enough: it can go on for an hour. */
const CALM_AFTER_MS = 10_000;
const CALM_MS = 40;

/** What flies in when there are no log files. */
function papersOf(inv: Investigation): string[] {
  const comments = inv.comment_ids.length;
  const papers = [inv.ticket_key, inv.title, "Description", comments ? count(comments, "comment") : null];
  return [...papers, inv.additional_request && "Your request", inv.project_name].filter((p): p is string => Boolean(p));
}

/** What the agent is put together from. */
function partsOf(inv: Investigation): string[] {
  const logs = inv.start?.logs ? ["Log tools"] : [];
  const tree = inv.agent === "rca" ? [] : ["Fault tree"];
  const graph = inv.start?.graph ? ["Code graph tools"] : [];
  return [...logs, ...graph, "Skills", "Helpers", ...tree, "Notes", "Report"].slice(0, 6);
}

/** From "Start investigation" to the agent's first step: what LUMINA does now, in a card on the
 * investigation's page. The work doesn't need this page, it goes on when nobody looks. */
export function StartScreen({
  inv,
  leaving,
  leave,
  end,
  reload,
}: {
  inv: Investigation;
  leaving: boolean;
  /** The agent works: the conversation can show below. */
  leave: () => void;
  /** This screen is gone. */
  end: () => void;
  reload: () => void;
}) {
  const [still] = useState(lessMotion);
  const [flow] = useState(() => new Flow(inv, isFresh(inv.id) && !still));
  const [view, setView] = useState<View>(() => flow.view());
  const [works, setWorks] = useState(isDone(inv)); // the agent does, the animation isn't there yet
  const [parts] = useState(() => partsOf(inv));
  const [papers] = useState(() => papersOf(inv));
  const [error, setError] = useState<string | null>(null); // of a button
  const [lost, setLost] = useState<string | null>(null); // no answer from LUMINA
  const [busy, setBusy] = useState<"cancel" | "again" | null>(null);
  const [asked, setAsked] = useState(0);
  const screen = useRef<HTMLElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const bar = useRef<HTMLElement>(null);
  const admin = useAdminToken() !== null;
  const navigate = useNavigate();
  const status = useRef(inv.status);
  const { id } = inv;

  // Out of the effects, so that they don't begin again with every answer.
  const now = useRef({ leave, end, reload });
  now.current = { leave, end, reload };

  useEffect(() => () => void notFresh(id), [id]);

  useEffect(() => {
    const told = (s: StartStatus) => {
      flow.take(s);
      setLost(null);
      setWorks(isDone(s));
      if (s.status === status.current) return;
      status.current = s.status;
      setBusy(null);
      setError(null);
      now.current.reload();
    };
    return watchStart(id, told, (e, times) => {
      if (times > 2) setLost(`LUMINA can't be reached, trying again. (${e.message})`);
    });
  }, [id, flow, asked]);

  useEffect(() => {
    if (leaving) return;
    let scene: Scene | null = null;
    let shown = "";
    /** One picture. Returns true when the agent works and the finished logo was there for a moment. */
    const picture = (ms: number): boolean => {
      flow.tick(ms);
      try {
        // After a long time in the background it must not jump.
        scene?.draw(still ? 1000 : Math.min(50, ms));
      } catch (e) {
        console.error("The start animation stopped", e);
        scene = null;
      }
      if (bar.current) bar.current.style.transform = `scaleX(${flow.step ? flow.part(flow.step) : 1})`;
      const next = flow.view();
      const text = JSON.stringify(next);
      if (text !== shown) setView(next);
      shown = text;
      return flow.ready && flow.after >= READY_MS;
    };
    const host = stage.current!;
    let sizes: ResizeObserver | null = null;
    try {
      scene = new Scene(host, flow, papers, still);
      scene.resize(host.clientWidth, host.clientHeight);
      if (typeof ResizeObserver !== "undefined") {
        sizes = new ResizeObserver(() => {
          scene?.resize(host.clientWidth, host.clientHeight);
          if (still) scene?.draw(1000);
        });
        sizes.observe(host);
      }
    } catch (e) {
      console.error("The start animation can't be shown", e);
      scene = null;
    }
    let last = performance.now();
    let [step, began] = [flow.step, last];
    let frame = 0;
    let timer = 0;
    const next = () => {
      const time = performance.now();
      if (flow.step !== step) [step, began] = [flow.step, time];
      if (time - began < CALM_AFTER_MS || time - last > CALM_MS) {
        const ms = time - last;
        last = time;
        if (picture(ms)) return now.current.leave();
      }
      if (still) timer = window.setTimeout(next, 500);
      else frame = requestAnimationFrame(next);
    };
    next();
    return () => {
      window.clearTimeout(timer);
      cancelAnimationFrame(frame);
      sizes?.disconnect();
    };
  }, [flow, papers, still, leaving]);

  useEffect(() => {
    if (!leaving) return;
    if (still || !screen.current) return now.current.end();
    return flyToBrand(screen.current, () => now.current.end());
  }, [leaving, still]);

  async function run(what: "cancel" | "again") {
    setBusy(what);
    setError(null);
    try {
      if (what === "cancel") await api.cancel(id);
      else {
        await api.retry(id, null);
        startedHere(id);
        setBusy(null);
      }
      setAsked((n) => n + 1); // asks at once
    } catch (e) {
      setBusy(null);
      setError((e as Error).message);
    }
  }

  function goOn() {
    if (!still && screen.current) shrinkToCorner(screen.current);
    follow(id);
    navigate("/");
  }

  const stopped = view.mood === "stopped";
  const problem = error ?? lost;
  return (
    <section className={`start-screen ${view.mood}${leaving ? " leaving" : ""}`} aria-label="Start of the investigation" ref={screen}>
      <div className="start-box">
        <div className="start-stage" ref={stage}>
          <Stage parts={parts} />
        </div>
        {(works || stopped) && !leaving && (
          <button type="button" className="start-skip" onClick={end}>
            Show the investigation
          </button>
        )}
        <div className="start-side">
          <div className="start-head">
            <h2>
              <span role="status">{view.head}</span>
            </h2>
            <p className="start-line" title={view.line}>
              {view.line}
            </p>
            <div className={view.bar ? "start-bar on" : "start-bar"} aria-hidden="true">
              <i ref={bar} />
            </div>
            <p className="start-small" title={view.small}>
              {view.small}
            </p>
          </div>
          <ol className="start-steps" aria-label="Steps">
            {view.steps.map((s) => (
              <li key={s.key} className={s.state} aria-current={s.state === "now" ? "step" : undefined}>
                <span className="start-dot" aria-hidden="true">
                  <svg viewBox="0 0 16 16">
                    <path d="M3 8.5l3.4 3.4L13 5" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </span>
                <b>{s.name}</b>
              </li>
            ))}
          </ol>
          <div className="start-foot">
            <p className={problem ? "start-note bad" : "start-note"} role={problem ? "alert" : undefined}>
              {problem ?? (stopped ? NOTHING_LOST : CARRIES_ON)}
            </p>
            {stopped ? (
              <div className="start-act">
                <button type="button" className="ebtn dark" disabled={busy !== null} onClick={() => run("again")}>
                  Try again
                </button>
                <Link className="ebtn" to={`/new?project=${inv.project_key}`}>
                  New investigation
                </Link>
              </div>
            ) : (
              <div className="start-act">
                <button type="button" className="ebtn dark" onClick={goOn}>
                  Continue in the background
                </button>
                {(inv.mine || admin) && (
                  <button type="button" className="ebtn" disabled={busy !== null} onClick={() => run("cancel")}>
                    {busy === "cancel" ? "Cancelling…" : "Cancel"}
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
