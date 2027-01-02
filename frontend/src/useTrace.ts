import { useEffect, useRef, useState } from "react";
import { api, type TraceEvent } from "./api";
import { signedInAgain } from "./companySignIn";

const RETRY_MS = 5_000;
/** The most steps in one answer of the server. */
const PAGE = 5_000;

/** The investigation's trace: loaded once, then followed live (Server-Sent Events) while the page can
 * be seen. A browser keeps at most six connections to LUMINA for all of its tabs together, and
 * following holds one of them: with six investigations open, nothing else would load any more. So a
 * tab in the background lets go, and catches up when someone looks at it again.
 *
 * The browser reconnects by itself, except after an error answer such as an ended sign-in: then this
 * does. */
export function useTrace(id: string, onEvent?: (e: TraceEvent) => void) {
  const [events, setEvents] = useState<TraceEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const handler = useRef(onEvent);
  handler.current = onEvent;

  useEffect(() => {
    let live = true;
    let loaded = false;
    let source: EventSource | null = null;
    let last = 0;
    let again = 0;
    let had = new Set<number>();
    /** Following gives the last steps once more when it starts again, and a step that was written at the
     * same moment as another one can come after it. */
    function add(some: TraceEvent[]) {
      const more = some.filter((e) => !had.has(e.id));
      if (!live || !more.length) return;
      for (const e of more) had.add(e.id);
      const late = more[0].id < last;
      last = Math.max(last, more[more.length - 1].id);
      setEvents((prev) => (late ? [...prev, ...more].sort((a, b) => a.id - b.id) : [...prev, ...more]));
      for (const e of more) handler.current?.(e);
    }
    /** All there are after this step: one answer has at most a few thousand. */
    async function rest(after: number) {
      const all: TraceEvent[] = [];
      for (;;) {
        const { events: some, last_id } = await api.events(id, all.at(-1)?.id ?? after);
        all.push(...some);
        if (some.length < PAGE || last_id <= after) return all;
      }
    }
    function follow() {
      if (!live || source || document.hidden) return;
      const now = new EventSource(`/api/v1/investigations/${id}/stream?after=${last}`);
      source = now;
      now.onmessage = (msg) => add([JSON.parse(msg.data) as TraceEvent]);
      now.onerror = () => {
        if (now.readyState !== EventSource.CLOSED || source !== now) return;
        source = null;
        again = window.setTimeout(() => void signedInAgain().then(follow), RETRY_MS);
      };
    }
    function letGo() {
      window.clearTimeout(again);
      source?.close();
      source = null;
    }
    async function seen() {
      letGo();
      if (document.hidden || !loaded) return;
      try {
        // All that was missed in one piece: the live steps come one by one, each drawn for itself.
        add(await rest(last));
      } catch {
        // Following asks for the same steps, and goes on trying.
      }
      follow();
    }
    setEvents([]);
    setError(null);
    rest(0)
      .then((all) => {
        if (!live) return;
        loaded = true;
        last = all.at(-1)?.id ?? 0;
        had = new Set(all.map((e) => e.id));
        setEvents(all);
        follow();
      })
      .catch((e: Error) => live && setError(e.message));
    document.addEventListener("visibilitychange", seen);
    return () => {
      live = false;
      document.removeEventListener("visibilitychange", seen);
      letGo();
    };
  }, [id]);

  return { events, error };
}
