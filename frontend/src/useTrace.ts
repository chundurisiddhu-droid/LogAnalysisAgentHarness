import { useEffect, useRef, useState } from "react";
import { api, type TraceEvent } from "./api";
import { signedInAgain } from "./companySignIn";

const RETRY_MS = 5_000;

/** The investigation's trace: loaded once, then followed live (Server-Sent Events). The browser
 * reconnects by itself, except after an error answer such as an ended sign-in: then this does. */
export function useTrace(id: string, onEvent?: (e: TraceEvent) => void) {
  const [events, setEvents] = useState<TraceEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const handler = useRef(onEvent);
  handler.current = onEvent;

  useEffect(() => {
    let live = true;
    let source: EventSource | null = null;
    let last = 0;
    let again = 0;
    function follow() {
      if (!live) return;
      const now = new EventSource(`/api/v1/investigations/${id}/stream?after=${last}`);
      source = now;
      now.onmessage = (msg) => {
        const e = JSON.parse(msg.data) as TraceEvent;
        if (e.id <= last) return;
        last = e.id;
        setEvents((prev) => [...prev, e]);
        handler.current?.(e);
      };
      now.onerror = () => {
        if (now.readyState !== EventSource.CLOSED) return;
        again = window.setTimeout(() => void signedInAgain().then(follow), RETRY_MS);
      };
    }
    setEvents([]);
    setError(null);
    api
      .events(id)
      .then((r) => {
        if (!live) return;
        last = r.last_id;
        setEvents(r.events);
        follow();
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
      window.clearTimeout(again);
      source?.close();
    };
  }, [id]);

  return { events, error };
}
