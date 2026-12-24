// Which starts this browser follows, and asking LUMINA how far one is.

import { useSyncExternalStore } from "react";
import { api, ApiError, type StartStatus } from "../api";
import { hasStopped, isDone } from "./flow";

const KEY = "lumina.starting";
const EVERY = 1000;
/** After a failure or Cancel, someone can still press "Try again". */
const EVERY_STOPPED = 5000;
const REMEMBERED = 20;

/** Started in this tab a moment ago: the start screen shows every step. */
const fresh = new Set<string>();
export const isFresh = (id: string) => fresh.has(id);
export const notFresh = (id: string) => fresh.delete(id);

function load(): string[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(saved) ? saved.filter((x) => typeof x === "string") : [];
  } catch {
    return [];
  }
}

let followed = load();
const listeners = new Set<() => void>();

function save(ids: string[]) {
  followed = ids.slice(0, REMEMBERED);
  try {
    localStorage.setItem(KEY, JSON.stringify(followed));
  } catch {
    // No storage: the small cards are gone after a reload, nothing else.
  }
  for (const tell of listeners) tell();
}

/** Followed since this page was loaded: then it is news that the agent works. */
const lately = new Set<string>();
export const isLately = (id: string) => lately.has(id);

/** Shows a small card for it on the other pages until the agent works. */
export function follow(id: string) {
  lately.add(id);
  save([id, ...followed.filter((x) => x !== id)]);
}
export function unfollow(id: string) {
  lately.delete(id);
  if (followed.includes(id)) save(followed.filter((x) => x !== id));
}
/** Someone pressed "Start investigation" (or "Try again") here. */
export function startedHere(id: string) {
  fresh.add(id);
  follow(id);
}

/** The starts that this browser follows, the newest first. */
export function useFollowed(): string[] {
  return useSyncExternalStore(
    (tell) => {
      listeners.add(tell);
      return () => listeners.delete(tell);
    },
    () => followed,
  );
}

/** Asks once a second how far a start is, until the agent works. ``failed`` gets the error and how
 * many times in a row it came. Returns what ends it. */
export function watchStart(id: string, tell: (s: StartStatus) => void, failed: (e: Error, times: number) => void) {
  let live = true;
  let timer = 0;
  let errors = 0;
  let asking = false;
  async function ask() {
    if (asking) return;
    asking = true;
    window.clearTimeout(timer);
    let next: number | null = EVERY;
    try {
      const s = await api.startStatus(id);
      errors = 0;
      if (live) tell(s);
      next = isDone(s) ? null : hasStopped(s) ? EVERY_STOPPED : EVERY;
    } catch (e) {
      errors++;
      if (live) failed(e as Error, errors);
      next = e instanceof ApiError && e.status === 404 ? null : EVERY * Math.min(errors + 1, 10);
    }
    asking = false;
    if (live && next !== null) timer = window.setTimeout(ask, next);
  }
  // Browsers slow down the timers of a tab in the background: ask when it is looked at again.
  const seen = () => {
    if (!document.hidden && live) void ask();
  };
  document.addEventListener("visibilitychange", seen);
  void ask();
  return () => {
    live = false;
    window.clearTimeout(timer);
    document.removeEventListener("visibilitychange", seen);
  };
}

/** The computer is set to show less motion, or the browser can't show any. */
export function lessMotion(): boolean {
  if (typeof Element.prototype.animate !== "function" || typeof window.matchMedia !== "function") return true;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}
