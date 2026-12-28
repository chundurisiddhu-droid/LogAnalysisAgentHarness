import { useEffect, type ReactNode } from "react";
import type { HealthHour, HealthState } from "../../api";
import { fmtWhen } from "../../format";
import { useAsync, type AsyncState } from "../../useAsync";
import { Icon } from "../Icon";

const HOUR = 3_600_000;
const TIME = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" });

/** Loads again by itself, but not while nobody looks at this tab. */
export function usePolled<T>(load: () => Promise<T>, deps: unknown[], seconds: number): AsyncState<T> {
  const state = useAsync(load, deps);
  const { reload } = state;
  useEffect(() => {
    const look = () => document.hidden || reload();
    const timer = setInterval(look, seconds * 1000);
    document.addEventListener("visibilitychange", look);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", look);
    };
  }, [reload, seconds]);
  return state;
}

const ICONS = { fail: "x", warn: "warn", ok: "check", off: "minus" } as const;

export function StateIcon({ state }: { state: HealthState }) {
  return (
    <span className={`hth-i ${state}`} aria-hidden="true">
      <Icon name={ICONS[state]} size={state === "ok" || state === "off" ? 13 : 15} />
    </span>
  );
}

/** How a part was in each of the last 24 hours. ``bad``: how to say that it was like now. */
export function Strip({ hours, bad, big = false }: { hours: HealthHour[]; bad: string; big?: boolean }) {
  const now = Date.now();
  const said: Record<HealthHour, string> = {
    "": "LUMINA didn't look",
    idle: "not used",
    ok: "worked",
    warn: bad || "needed a look",
    fail: bad || "didn't work",
  };
  const wrong = hours.filter((h) => h === "fail" || h === "warn").length;
  return (
    <div
      className={`hth-st${big ? " big" : ""}`}
      role="img"
      aria-label={wrong ? `In ${wrong} of the last 24 hours it ${bad || "didn't work"}` : "Nothing was wrong in the last 24 hours"}
    >
      <span className="hth-cells">
        {hours.map((h, i) => {
          const from = new Date(now - (hours.length - i) * HOUR);
          return (
            <i
              key={i}
              className={h || "none"}
              title={`${fmtWhen(from.toISOString())} to ${TIME.format(from.getTime() + HOUR)}: ${said[h]}`}
            />
          );
        })}
      </span>
      <small>
        <span>24 hours ago</span>
        <span>now</span>
      </small>
    </div>
  );
}

type Point = [number, number] | null;

const at = (p: [number, number]) => `${p[0].toFixed(2)} ${p[1].toFixed(2)}`;

/** "M0 1L2 3": lines through the points, with a gap where there is no value. */
export const path = (points: Point[]): string => points.map((p, i) => (p ? `${points[i - 1] ? "L" : "M"}${at(p)}` : "")).join("");

/** The points that have no neighbour, so that no line shows them. */
const alone = (points: Point[]): string =>
  points.map((p, i) => (p && !points[i - 1] && !points[i + 1] ? `M${at(p)}h.01` : "")).join("");

/** One line of a chart. A value between two gaps is a dot. */
export function Curve({ points, color }: { points: Point[]; color: string }) {
  const look = { stroke: color, fill: "none", vectorEffect: "non-scaling-stroke", strokeLinecap: "round" } as const;
  return (
    <>
      <path {...look} d={path(points)} strokeWidth="2" strokeLinejoin="round" />
      <path {...look} d={alone(points)} strokeWidth="6" />
    </>
  );
}

/** A small line without numbers: does it go up or down? */
export function Spark({ values, full, label }: { values: (number | null)[]; full?: number; label: string }) {
  const known = values.filter((v) => v != null);
  if (!known.length) return null;
  const top = full ?? Math.max(...known, 1e-9) * 1.1;
  const step = 96 / Math.max(1, values.length - 1);
  return (
    <svg className="hth-spark" viewBox="0 0 100 24" preserveAspectRatio="none" role="img" aria-label={label}>
      <Curve points={values.map((v, i) => (v == null ? null : [2 + i * step, 22 - (v / top) * 20]))} color="#3451d1" />
    </svg>
  );
}

export function Key({ items }: { items: [kind: string, text: string][] }) {
  return (
    <span className="hth-key">
      {items.map(([kind, text]) => (
        <span key={kind}>
          <i className={`hth-k ${kind}`} />
          {text}
        </span>
      ))}
    </span>
  );
}

/** The dark box beside the mouse. ``at`` is how far to the right, in percent. */
export function Tip({ at, title, children }: { at: number; title: string; children: ReactNode }) {
  return (
    <div className="hth-tip" style={{ left: `${Math.min(84, Math.max(16, at))}%` }}>
      <b>{title}</b>
      {children}
    </div>
  );
}
