// Asking for access to projects (F-56): the form, and what became of a request. On the first page of
// someone new, on a page of a project that isn't theirs, and on the dashboard.

import { useState, type FormEvent, type ReactNode } from "react";
import { accessApi, type AccessProject, type AccessState } from "../api";
import { mailTo, useAccess, whoDecides } from "../access";
import { inText } from "../format";
import { useUserName } from "../identity";
import { Dialog } from "./Dialog";

const LONG = 5; // more projects than this get a box to search in, which also says how many there are

/** Sends something to the server, and keeps what went wrong. */
export function useSend() {
  const { take, reload } = useAccess();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function send(ask: () => Promise<AccessState>): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      take(await ask());
      return true;
    } catch (e) {
      setError((e as Error).message);
      void reload(); // such as an answer that came a moment ago
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { send, busy, error };
}

function WhatFor({ value, onChange, hint }: { value: string; onChange: (text: string) => void; hint: string }) {
  return (
    <label className="field">
      What do you need it for?
      <textarea rows={2} maxLength={500} value={value} onChange={(e) => onChange(e.target.value)} />
      <span className="hint">{hint}</span>
    </label>
  );
}

/** Tick one or more projects, and say what for. ``dialog``: in a dialog, else on a page of its own. */
export function AskForm({
  state,
  dialog = false,
  onDone,
  onBack,
}: {
  state: AccessState;
  dialog?: boolean;
  onDone: () => void;
  /** Without it there is nothing to go back to. */
  onBack?: () => void;
}) {
  const [picked, setPicked] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [find, setFind] = useState("");
  const { send, busy, error } = useSend();
  const all = state.projects.filter((p) => !p.open);
  const asked = (p: AccessProject) => p.request?.status === "waiting";
  const words = find.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = all.filter((p) => words.every((w) => `${p.name} ${p.key}`.toLowerCase().includes(w)));
  const wanted = all.filter((p) => picked.includes(p.key) && !asked(p)).map((p) => p.key);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (await send(() => accessApi.ask(wanted, text))) onDone();
  }

  return (
    <form className="pa-form" onSubmit={submit}>
      {all.length > LONG && (
        <input
          type="search"
          className="pa-find"
          aria-label="Find a project"
          placeholder={`Find one of ${all.length} projects`}
          value={find}
          onChange={(e) => setFind(e.target.value)}
        />
      )}
      <div className="pa-ps" role="group" aria-label="Projects">
        {shown.map((p) => {
          const on = picked.includes(p.key) && !asked(p);
          return (
            <label key={p.key} className={`pa-p${on ? " on" : ""}${asked(p) ? " off" : ""}`}>
              <input
                type="checkbox"
                checked={on}
                disabled={asked(p)}
                onChange={() => setPicked(on ? picked.filter((k) => k !== p.key) : [...picked, p.key])}
              />
              <span>
                <b>{p.name}</b>
                <small>
                  {p.admins.length
                    ? `Project Admin: ${p.admins.map((a) => a.name).join(", ")}`
                    : "No Project Admin yet, a LUMINA Admin decides"}
                </small>
              </span>
              {asked(p) && <span className="chip old">Asked</span>}
            </label>
          );
        })}
        {!shown.length && (
          <p className="muted pa-nothing">
            {all.length ? "No project has that in its name." : "LUMINA has no projects yet. Its admins add them."}
          </p>
        )}
      </div>
      <WhatFor value={text} onChange={setText} hint="You can leave it empty. The Project Admin reads it." />
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      <div className={dialog ? "dlg-actions" : "pa-acts"}>
        {dialog && (
          <button type="button" className="ebtn" onClick={onBack}>
            Cancel
          </button>
        )}
        <button type="submit" className={dialog ? "ebtn red" : "btn-red"} disabled={busy || !wanted.length}>
          {wanted.length > 1 ? `Ask for ${wanted.length} projects` : "Ask for access"}
        </button>
        {!dialog && onBack && (
          <button type="button" className="ebtn" onClick={onBack}>
            Back
          </button>
        )}
      </div>
    </form>
  );
}

export function AskDialog({ state, onClose }: { state: AccessState; onClose: () => void }) {
  return (
    <Dialog title="Ask for another project" className="pa-dlg" onClose={onClose}>
      <AskForm state={state} dialog onDone={onClose} onBack={onClose} />
    </Dialog>
  );
}

/** Ask for the one project that a page belongs to. */
export function AskForOne({ project }: { project: AccessProject }) {
  const [text, setText] = useState("");
  const { send, busy, error } = useSend();
  return (
    <form
      className="pa-form"
      onSubmit={(e) => {
        e.preventDefault();
        void send(() => accessApi.ask([project.key], text));
      }}
    >
      <WhatFor value={text} onChange={setText} hint="You can leave it empty." />
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      <button type="submit" className="btn-red btn-wide" disabled={busy}>
        Ask for access
      </button>
    </form>
  );
}

/** What someone can do about a request that waits or was declined. ``more``: other buttons. */
export function RequestActions({
  state,
  project,
  again = true,
  children,
}: {
  state: AccessState;
  project: AccessProject;
  /** Offer to ask again after a no. */
  again?: boolean;
  children?: ReactNode;
}) {
  const name = useUserName() ?? "";
  const { send, busy, error } = useSend();
  const request = project.request;
  if (!request) return null;
  const mail = mailTo(project, state, name);
  return (
    <>
      <div className="pa-lks">
        {request.status === "waiting" ? (
          <>
            {mail && (
              <a className="elk" href={mail}>
                Write them an e-mail
              </a>
            )}
            <button type="button" className="elk" disabled={busy} onClick={() => void send(() => accessApi.takeBack(request.id))}>
              Take it back
            </button>
          </>
        ) : (
          again && (
            <button type="button" className="elk" disabled={busy} onClick={() => void send(() => accessApi.ask([project.key], ""))}>
              Ask again
            </button>
          )
        )}
        {children}
      </div>
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
    </>
  );
}

/** "Asked today 14:02. Asha Rao decides.", or who declined it and why. */
export function RequestText({ project }: { project: AccessProject }) {
  const r = project.request;
  if (!r) return null;
  if (r.status === "waiting")
    return (
      <p>
        Asked {inText(r.asked_at)}. {whoDecides(project.admins)}
      </p>
    );
  return (
    <>
      <p>
        {r.decided_by} declined it, {inText(r.decided_at)}.
      </p>
      {r.reason && <p className="pa-q">“{r.reason}”</p>}
    </>
  );
}

export function RequestChip({ project }: { project: AccessProject }) {
  return project.request?.status === "waiting" ? (
    <span className="chip warn">Waiting</span>
  ) : (
    <span className="chip fail">Declined</span>
  );
}
