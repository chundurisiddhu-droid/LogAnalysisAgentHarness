import { useEffect, useRef, useState } from "react";
import { api, type TraceEvent } from "./api";
import { signedInAgain } from "./companySignIn";

const RETRY_MS = 5_000;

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
    function add(some: TraceEvent[]) {
      const more = some.filter((e) => e.id > last);
      if (!live || !more.length) return;
      last = more[more.length - 1].id;
      setEvents((prev) => [...prev, ...more]);
      for (const e of more) handler.current?.(e);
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
        add((await api.events(id, last)).events);
      } catch {
        // Following asks for the same steps, and goes on trying.
      }
      follow();
    }
    setEvents([]);
    setError(null);
    api
      .events(id)
      .then((r) => {
        if (!live) return;
        loaded = true;
        last = r.last_id;
        setEvents(r.events);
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
