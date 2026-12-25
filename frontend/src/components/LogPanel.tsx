import { useRef, useState } from "react";
import { logPage, placeText, type LogPlace } from "../logPlace";
import { LogView } from "./LogView";

const HEIGHT = "lumina.logPanel"; // percent of the window, remembered by the browser
const LOW = 25;
const HIGH = 85;
const fits = (n: number) => Math.max(LOW, Math.min(HIGH, Math.round(n)));

function savedHeight(): number {
  try {
    return fits(Number(localStorage.getItem(HEIGHT)) || 50);
  } catch {
    return 50;
  }
}

/** The log below a report, opened by a click on a cited line. The report stays as wide as it was, so
 * nothing moves in it, and log lines have the whole width. */
export function LogPanel({ id, place, close }: { id: string; place: LogPlace; close: () => void }) {
  const [height, setHeight] = useState(savedHeight);
  const [marked, setMarked] = useState(place);
  const panel = useRef<HTMLDivElement>(null);

  function resize(next: number) {
    const n = fits(next);
    setHeight(n);
    try {
      localStorage.setItem(HEIGHT, String(n));
    } catch {
      // Not remembered then.
    }
  }

  return (
    <div
      className="lp"
      ref={panel}
      style={{ height: `${height}%` }}
      onKeyDown={(e) => {
        if (e.key === "Escape") close();
      }}
    >
      <div
        className="lp-grip"
        role="separator"
        aria-orientation="horizontal"
        aria-label="Height of the log"
        aria-valuemin={LOW}
        aria-valuemax={HIGH}
        aria-valuenow={height}
        tabIndex={0}
        onPointerDown={(e) => {
          e.preventDefault();
          e.currentTarget.setPointerCapture(e.pointerId);
        }}
        onPointerMove={(e) => {
          const all = panel.current?.parentElement?.getBoundingClientRect();
          if (all && e.currentTarget.hasPointerCapture(e.pointerId)) {
            resize(((all.bottom - e.clientY) / all.height) * 100);
          }
        }}
        onKeyDown={(e) => {
          if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
          e.preventDefault();
          resize(height + (e.key === "ArrowUp" ? 5 : -5));
        }}
      />
      <LogView id={id} place={place} onMark={setMarked}>
        <a className="ebtn sm" href={logPage(id, placeText(marked))} target="_blank" rel="noopener">
          Open in a tab
        </a>
        <button type="button" className="ebtn sm" onClick={close}>
          Close
        </button>
      </LogView>
    </div>
  );
}
