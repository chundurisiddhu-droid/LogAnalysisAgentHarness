import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { findBrand, pageComesIn } from "./brand";
import { Clock } from "./clock";
import { frameOf, places, ROW } from "./frame";
import { buildFull } from "./full";
import { LogoDrawing } from "./LogoDrawing";
import { makeLog, type LogLine } from "./logLines";
import { hideBrand, useFonts, useSkip } from "./useOpening";

const BEFORE = 70; // log lines that run by before the one that matters

function Lines({ log }: { log: LogLine[] }) {
  return (
    <div className="op-lines">
      {log.map((l, i) => (
        <div key={i} className={l.hit ? "op-hit" : undefined}>
          <span>{l.time}</span>
          {`  ${l.level}  ${l.text}`}
        </div>
      ))}
    </div>
  );
}

/** From the log to the root cause: the magnifier finds the red line in a wall of log lines, the line
 * becomes the first point of the code graph, the magnifier follows the signal to the root cause, and the
 * wall becomes the logo while the points write the name. Then the logo goes to its place on the page. */
export function FullOpening({ done }: { done: () => void }) {
  const root = useRef<HTMLDivElement>(null);
  const clock = useRef(new Clock());
  const page = useRef<Animation[]>([]);
  const left = useRef(false);
  const fonts = useFonts();
  const [frame, setFrame] = useState(() => frameOf(window.innerWidth, window.innerHeight));
  const { hit, log } = useMemo(() => {
    const y = places(frame).error[1];
    return { hit: y, log: makeLog(BEFORE, Math.ceil((frame.h - y) / ROW) + 1) };
  }, [frame]);
  const line = log[BEFORE];

  function end(e?: unknown) {
    // It is only decoration: whatever goes wrong in it, LUMINA opens.
    if (e) console.error("The opening stopped", e);
    clock.current.clear();
    hideBrand(false);
    done();
  }

  useSkip(() => {
    const el = root.current;
    if (left.current || !el) return;
    left.current = true;
    clock.current.clear();
    page.current.forEach((a) => a.cancel());
    hideBrand(false);
    el.style.pointerEvents = "none";
    const fade = el.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 140, fill: "forwards" });
    fade.onfinish = done;
    window.setTimeout(done, 300); // a tab in the background finishes no animation
  });

  useEffect(() => {
    const resize = () => setFrame(frameOf(window.innerWidth, window.innerHeight));
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);

  // Built again when the window changes its size, from the moment it had reached.
  useLayoutEffect(() => {
    if (!fonts || !root.current || left.current) return;
    const c = clock.current;
    try {
      hideBrand(true);
      const length = buildFull(c, root.current, frame, findBrand(), log.length - 1 - BEFORE, (wait) => {
        if (!page.current.length) page.current = pageComesIn(wait);
      });
      c.seek(c.time);
      c.play(length, end, end);
    } catch (e) {
      end(e);
    }
    return () => {
      c.clear();
      hideBrand(false);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fonts, frame]);

  return (
    // The mouse button must not take the cursor out of the name box.
    <div className="op" ref={root} aria-hidden="true" onMouseDown={(e) => e.preventDefault()}>
      <div className="op-ground" />
      <div className="op-sheet" style={{ width: frame.w, height: frame.h, transform: `scale(${frame.k})` }} hidden={!fonts}>
        <div className="op-logo">
          <LogoDrawing />
        </div>
        <div className="op-word">
          {[..."LUMINA"].map((l) => (
            <i key={l}>{l}</i>
          ))}
        </div>
        <div className="op-tag">Analysis workbench</div>
        <div className="op-wall">
          <Lines log={log} />
          <div className="op-band" style={{ top: hit - ROW / 2 }} />
          <div className="op-found" style={{ top: hit - ROW / 2 }}>
            {`${line.time}  ${line.level}  ${line.text}`}
          </div>
        </div>
        <canvas className="op-net" />
        <div className="op-lens">
          <div className="op-handle" />
          <div className="op-glass">
            <Lines log={log} />
            <canvas className="op-zoom" />
            <div className="op-cover" />
          </div>
        </div>
      </div>
    </div>
  );
}
