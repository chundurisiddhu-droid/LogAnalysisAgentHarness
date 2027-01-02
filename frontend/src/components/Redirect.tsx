// Redirecting the agent while it works: a message, or Stop, that waits for the agent's current step.
import { useEffect, useState } from "react";
import { api, type Investigation } from "../api";
import { fmtWhen } from "../format";
import { useIsAdmin } from "../identity";
import { isAtWork } from "../runs";
import type { RedirectItem, Run } from "../trace";
import { Dialog } from "./Dialog";
import { LogText } from "./LogLink";

const TAKE_BACK = { message: "Take back", stop: "Keep searching" };

export const StopIcon = () => (
  <svg width="13" height="13" viewBox="0 0 24 24" aria-hidden="true">
    <rect x="4" y="4" width="16" height="16" rx="1" fill="currentColor" />
  </svg>
);

export const Clock = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7v5l3.5 2" />
  </svg>
);

export const Cross = () => (
  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" aria-hidden="true">
    <path d="M5 5l14 14M19 5 5 19" />
  </svg>
);

const Check = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
    <path d="M5 12.5l4.5 4.5L19 7.5" />
  </svg>
);

/** The same people who may cancel it: who started it, and admins. The server checks it again. */
export function useMayRedirect(inv: Investigation): boolean {
  const admin = useIsAdmin();
  return inv.mine || admin;
}

/** Seconds since then, counting. A PC whose clock is behind LUMINA's shows 0. */
export function useSeconds(since: string): number {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return Math.max(0, Math.round((now - Date.parse(since)) / 1000)) || 0;
}

/** "4 s", "3 min". Hidden from screen readers, which would read out every second. */
export function Since({ at, before = "" }: { at: string; before?: string }) {
  const s = useSeconds(at);
  return <span aria-hidden="true">{`${before}${s < 90 ? `${s} s` : `${Math.round(s / 60)} min`}`}</span>;
}

function SubAgentSince({ at }: { at: string }) {
  const minutes = Math.floor(useSeconds(at) / 60);
  return <>It has worked for {minutes ? `${minutes} min` : "less than a minute"}.</>;
}

/** When the agent gets it. */
function When({ item, run }: { item: RedirectItem; run: Run }) {
  const verb = item.kind === "stop" ? "LUMINA stops" : "LUMINA reads this";
  if (run.cancelling && item.kind === "stop") return <>This turn is being cancelled, so there is no report.</>;
  if (run.turnId === null || run.cancelling) return <>{verb} when it works again.</>;
  if (run.subSince && item.dontWait) return <>The sub-agent is stopping. {verb} right after that.</>;
  if (run.subSince) {
    return (
      <>
        {verb} when its sub-agent is done. <SubAgentSince at={run.subSince} />
      </>
    );
  }
  return (
    <>
      {verb} after its current step ({run.step ? `#${run.step.n} ${run.step.name}` : "thinking"}
      <Since at={run.since} before=", " />
      ).
    </>
  );
}

/** A message for the working agent, or Stop, in the conversation. */
export function RedirectMessage({
  id,
  item,
  run,
  mine,
  onTakenBack,
}: {
  id: string;
  item: RedirectItem;
  run: Run;
  /** May this person take it back? */
  mine: boolean;
  /** Gets the text of a message that was taken back. */
  onTakenBack: (text: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const stop = item.kind === "stop";
  // A Stop is for the turn at work only: when that has ended, there is nothing left to stop.
  const state = stop && item.state === "waiting" && run.turnId === null ? "not_needed" : item.state;
  const waiting = state === "waiting";
  const press = async (call: () => Promise<unknown>, then?: () => void) => {
    setBusy(true);
    setError(null);
    try {
      await call();
      then?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const after = item.after ? ` after step #${item.after}` : "";
  return (
    <div className={`msg user${waiting ? " rd-wait" : ""}`}>
      <div className="msg-h">
        <strong>{item.author}</strong>
        <span className="muted">{fmtWhen(item.at)}</span>
      </div>
      {stop ? (
        <div className="rd-ask">
          <span className="rd-stop">
            <StopIcon />
          </span>
          Stop and write report
        </div>
      ) : (
        <p className="msg-t">
          <LogText id={id} text={item.text} />
        </p>
      )}
      {waiting ? (
        <div className="rd-st">
          <Clock />
          <span>
            <b>{stop ? "Waiting." : "Not read yet."}</b> <When item={item} run={run} />
          </span>
          {mine && (
            <span className="rd-b">
              {run.subSince && !run.cancelling && !item.dontWait && (
                <button
                  type="button"
                  className="ebtn"
                  title="The sub-agent stops, and LUMINA keeps what it found"
                  disabled={busy}
                  onClick={() => press(() => api.dontWait(id, item.id))}
                >
                  Don't wait
                </button>
              )}
              <button
                type="button"
                className="ebtn"
                disabled={busy}
                onClick={() => press(() => api.takeBack(id, item.id), () => !stop && onTakenBack(item.text))}
              >
                {TAKE_BACK[item.kind]}
              </button>
            </span>
          )}
        </div>
      ) : (
        <div className={state === "read" ? "rd-st ok" : "rd-st"}>
          {state === "read" ? <Check /> : <Clock />}
          <span>
            {state === "not_needed"
              ? "Not needed: this turn ended before LUMINA had to stop."
              : stop
                ? `LUMINA stopped searching${after}.`
                : `LUMINA read this${after}.`}
          </span>
        </div>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

/** For everyone else: why this person can't redirect LUMINA. */
export function RedirectHint({ by }: { by: string }) {
  return (
    <p className="rd-hint">
      {by} started this investigation. Only {by} and admins can redirect LUMINA or stop it while it works.
    </p>
  );
}

/** Cancel gives no report, so it asks first and offers Stop. */
function CancelDialog({
  working,
  onClose,
  onStop,
  onCancel,
}: {
  /** It works now. Otherwise it waits: for an answer, a free slot or its files. */
  working: boolean;
  onClose: () => void;
  /** Missing when there is nothing to stop, or when it stops already. */
  onStop?: () => void;
  onCancel: () => void;
}) {
  return (
    <Dialog title="Cancel this turn?" onClose={onClose}>
      <div className="rd-dlg">
        <p>
          {working ? "LUMINA ends after its current step" : "LUMINA doesn't go on with this turn"} and writes{" "}
          <b>no report</b>. The notes and the conversation stay, and you can press Try again later.
        </p>
        {onStop && (
          <p>
            Do you want a report with what it has found so far? Then use <b>Stop and write report</b>.
          </p>
        )}
        <div className="dlg-actions">
          <button type="button" className="btn" onClick={onClose}>
            {working ? "Keep working" : "Don't cancel"}
          </button>
          {onStop && (
            <button type="button" className="btn" onClick={onStop}>
              <span className="rd-stop">
                <StopIcon />
              </span>
              Stop and write report
            </button>
          )}
          <button type="button" className="btn danger" onClick={onCancel}>
            Cancel turn
          </button>
        </div>
      </div>
    </Dialog>
  );
}

/** "Cancel turn" for whoever may: in the message box, and beside an open question. It always asks first,
 * because it is where Send was a moment ago. */
export function useCancel(inv: Investigation, run: Run, done: () => void) {
  const may = useMayRedirect(inv);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const can = may && isAtWork(inv.status);
  const working = inv.status === "running";
  const press = async (call: () => Promise<unknown>) => {
    setAsking(false);
    setBusy(true);
    setError(null);
    try {
      await call();
      done();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const cancelling = working && run.cancelling;
  const open = asking && can && !cancelling;
  // The turn ended while the question was open: it must not come back with the next turn.
  if (asking && !open) setAsking(false);
  useEffect(() => setError(null), [inv.status]);
  const dialog = open ? (
    <CancelDialog
      working={working}
      onClose={() => setAsking(false)}
      onStop={working && !run.stop ? () => press(() => api.stopAndReport(inv.id)) : undefined}
      onCancel={() => press(() => api.cancel(inv.id))}
    />
  ) : null;
  return { can, cancelling, busy, error, dialog, ask: () => setAsking(true) };
}

export type Cancel = ReturnType<typeof useCancel>;
