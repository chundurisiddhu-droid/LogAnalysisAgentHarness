// When LUMINA plays an opening (Siddhu, 24 Dec 2026). It never plays on a shared link, on a reload or
// in LUMINA Admin: people open LUMINA many times a day, and they come to read a report.

export type OpeningKind = "full" | "small";

const KEY = "lumina.opening";

/** The day in the reader's own time zone, such as "2026-12-24". */
export function dayOf(d: Date): string {
  const two = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
}

export function whichOpening(o: {
  /** The address LUMINA was opened with. */
  path: string;
  /** The day this browser last played one, if it ever did. */
  last: string | null;
  today: string;
  /** The computer is set to show less motion. */
  lessMotion: boolean;
}): OpeningKind | null {
  if (o.lessMotion || o.path !== "/") return null;
  if (!o.last) return "full";
  return o.last === o.today ? null : "small";
}

/** What to play now, on this page load. */
export function openingNow(): OpeningKind | null {
  // Old browsers, and the browser of the tests, can't play it: LUMINA just opens.
  if (typeof Element.prototype.animate !== "function" || typeof window.matchMedia !== "function") return null;
  try {
    return whichOpening({
      path: window.location.pathname,
      last: localStorage.getItem(KEY),
      today: dayOf(new Date()),
      lessMotion: window.matchMedia("(prefers-reduced-motion: reduce)").matches,
    });
  } catch {
    return null; // no storage: it would play every time
  }
}

export function rememberOpening() {
  try {
    localStorage.setItem(KEY, dayOf(new Date()));
  } catch {
    // Nothing to do: see openingNow().
  }
}
