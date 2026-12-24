import "./starting.css";

import { useEffect, useState } from "react";
import { Link, useMatch } from "react-router-dom";
import { ApiError, type StartStatus } from "../api";
import { Logo } from "../components/Logo";
import { shorten } from "../format";
import { cardText, hasStopped, isDone, overall } from "./flow";
import { isLately, unfollow, useFollowed, watchStart } from "./watch";

const SHOWN = 3;
const NAME = 28; // a title without a ticket: the reason must still fit beside it
/** Once the agent works, the card has said what it had to say. */
const GONE_AFTER_MS = 30_000;

/** The investigations that someone started here and left while they start, below every page but an
 * investigation's own: there the conversation gets the height, and the sidebar shows the others. */
export function StartCards() {
  const followed = useFollowed();
  const hidden = useMatch("/investigations/:id") !== null;
  const [ready, setReady] = useState<string[]>([]);
  if (hidden || !followed.length) return null;
  const shown = followed.slice(0, SHOWN);
  return (
    <aside
      className="start-cards"
      aria-label="Investigations that start"
      hidden={!shown.some((id) => ready.includes(id))}
    >
      {shown.map((id) => (
        <StartCard key={id} id={id} onReady={() => setReady((all) => (all.includes(id) ? all : [...all, id]))} />
      ))}
    </aside>
  );
}

function StartCard({ id, onReady }: { id: string; onReady: () => void }) {
  const [status, setStatus] = useState<StartStatus | null>(null);

  useEffect(() => {
    let first = true;
    let timer = 0;
    const stop = watchStart(
      id,
      (s) => {
        // The agent began while the browser was closed: that is no news, it is under Recent.
        if (first && isDone(s) && !isLately(id)) return unfollow(id);
        first = false;
        setStatus(s);
        onReady();
        if (isDone(s)) timer = window.setTimeout(() => unfollow(id), GONE_AFTER_MS);
      },
      (e) => {
        if (e instanceof ApiError && e.status === 404) unfollow(id); // deleted
      },
    );
    return () => {
      stop();
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  if (!status) return null;
  const { head, line } = cardText(status);
  const mood = hasStopped(status) ? "stopped" : isDone(status) ? "ready" : status.start?.queue ? "wait" : "";
  const name = status.ticket_key ?? status.title;
  return (
    <div className={`start-card ${mood}`}>
      <Link to={`/investigations/${id}`} title={`${name}: ${head}\n${line}`}>
        <span className="start-ring" aria-hidden="true">
          <svg viewBox="0 0 60 60">
            <circle cx="30" cy="30" r="27" />
            <circle className="far" cx="30" cy="30" r="27" pathLength={1} strokeDasharray={`${overall(status)} 2`} />
          </svg>
          <Logo size={26} />
        </span>
        <span className="t">
          <b role="status">{head}</b>
          <small>
            {shorten(name, NAME)} · {line}
          </small>
        </span>
        <u>Open</u>
      </Link>
      <button type="button" className="x" aria-label={`Hide the card of ${name}`} title="Hide this card" onClick={() => unfollow(id)}>
        ×
      </button>
    </div>
  );
}
