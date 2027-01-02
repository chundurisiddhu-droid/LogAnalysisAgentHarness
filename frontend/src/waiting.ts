// Is someone waiting for an answer from LUMINA right now? A page that is still empty looks broken, so the
// app says "Still loading…" when an answer takes longer than a moment (components/StillLoading.tsx).

/** An answer that is there within this time needs no word. */
const MOMENT = 900;
/** What a page asks by itself every few seconds is nothing that anyone waits for: only what follows a click
 * or a new address this soon, or the answer before it. */
const AFTER_A_CLICK = 1500;
const AFTER_AN_ANSWER = 300;

let clicked = Date.now();
let answered = 0;
const asked = new Set<object>();
const late = new Set<object>();
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((l) => l());

if (typeof window !== "undefined")
  for (const kind of ["click", "popstate"]) window.addEventListener(kind, () => (clicked = Date.now()), true);

export function waitFor<T>(answer: Promise<T>): Promise<T> {
  const now = Date.now();
  if (!asked.size && now - clicked > AFTER_A_CLICK && now - answered > AFTER_AN_ANSWER) return answer;
  const me = {};
  asked.add(me);
  const timer = setTimeout(() => {
    late.add(me);
    tell();
  }, MOMENT);
  const done = () => {
    clearTimeout(timer);
    asked.delete(me);
    answered = Date.now();
    if (late.delete(me)) tell();
  };
  answer.then(done, done);
  return answer;
}

export const isLate = () => late.size > 0;
export function onLate(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
