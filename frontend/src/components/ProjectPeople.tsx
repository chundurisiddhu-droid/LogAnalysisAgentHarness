// Who may open a project, and who asks to (F-56): for its Project Admins on /people/:key, and for a
// LUMINA Admin on the project's page and for all projects together.

import { useCallback, useEffect, useState } from "react";
import {
  accessApi,
  ApiError,
  peopleApi,
  ROLE_LABELS,
  type AccessMember,
  type AccessPerson,
  type AccessRequest,
  type ProjectPeople as Page,
  type ProjectRoleName,
} from "../api";
import { count, fmtDate, fmtWhen, inText } from "../format";
import { RoleOptions } from "./AddPerson";
import { Dialog } from "./Dialog";
import { Icon } from "./Icon";

const EVERY = 15_000;
const AND = new Intl.ListFormat("en-GB");

/** What the last click did, and how to take it back. */
export interface Done {
  text: string;
  undo?: () => Promise<unknown>;
}

export function DoneNote({ done, onUndo }: { done: Done | null; onUndo: () => void }) {
  const [busy, setBusy] = useState(false);
  if (!done) return null;
  return (
    <div className="sv-said" role="status">
      <Icon name="check" size={16} />
      <span>{done.text}</span>
      {done.undo && (
        <button
          className="lk"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            void done.undo!().finally(() => {
              setBusy(false);
              onUndo();
            });
          }}
        >
          Undo
        </button>
      )}
    </div>
  );
}

/** Asks for the reason, which can stay empty. */
export function DeclineDialog({
  request,
  onDecline,
  onClose,
}: {
  request: AccessRequest;
  /** Rejects with what went wrong. */
  onDecline: (reason: string) => Promise<void>;
  onClose: () => void;
}) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { person, project_name } = request;
  return (
    <Dialog title={`Decline the request of ${person.name} for ${project_name}?`} onClose={onClose}>
      <label className="field">
        Reason
        <textarea rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        <span className="hint">You can leave it empty. {person.name} reads it and can ask again.</span>
      </label>
      {error && <div className="error">{error}</div>}
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
        <button
          className="btn pri"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            onDecline(reason).then(onClose, (e: Error) => {
              setError(e.message);
              setBusy(false);
            });
          }}
        >
          Decline
        </button>
      </div>
    </Dialog>
  );
}

/** Find someone who signed in once, and let them in. ``roles``: they can also get another role than User. */
function GiveDialog({
  page,
  roles,
  onGive,
  onClose,
}: {
  page: Page;
  roles: boolean;
  onGive: (p: AccessPerson, role: ProjectRoleName) => Promise<void>;
  onClose: () => void;
}) {
  const [role, setRole] = useState<ProjectRoleName>("user");
  const [typing, setTyping] = useState("");
  const [found, setFound] = useState<AccessPerson[] | null>(null);
  const [picked, setPicked] = useState<AccessPerson | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const key = page.project_key;

  useEffect(() => {
    let live = true;
    const later = setTimeout(
      () =>
        accessApi.others(key, typing.trim()).then(
          (people) => live && setFound(people),
          (e: Error) => live && setError(e.message),
        ),
      typing ? 250 : 0,
    );
    return () => {
      live = false;
      clearTimeout(later);
    };
  }, [key, typing]);

  return (
    <Dialog title={`Give access to ${page.project_name}`} onClose={onClose}>
      <label className="field">
        Person
        <input
          type="search"
          value={typing}
          placeholder="Name or e-mail"
          onChange={(e) => {
            setTyping(e.target.value);
            setPicked(null);
          }}
        />
      </label>
      <div className="pa-found" role="radiogroup" aria-label="People">
        {(found ?? []).map((p) => (
          <label key={p.id} className={picked?.id === p.id ? "on" : undefined}>
            <input type="radio" name="person" checked={picked?.id === p.id} onChange={() => setPicked(p)} />
            <span>
              <b>{p.name}</b>
              <small>{p.email}</small>
            </span>
          </label>
        ))}
        {found?.length === 0 && <p>{typing ? "Nobody fits." : "Everyone who signed in once has access already."}</p>}
      </div>
      {roles && (
        <label className="field">
          Role
          <select value={role} onChange={(e) => setRole(e.target.value as ProjectRoleName)}>
            <RoleOptions user />
          </select>
        </label>
      )}
      <p className="muted csi-p">
        Somebody is not there? Send them LUMINA's address. They sign in and ask for {page.project_name}, and you see
        it here.
      </p>
      {error && <div className="error">{error}</div>}
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
        <button
          className="btn pri"
          disabled={busy || !picked}
          onClick={() => {
            setBusy(true);
            onGive(picked!, role).then(onClose, (e: Error) => {
              setError(e.message);
              setBusy(false);
            });
          }}
        >
          Give access
        </button>
      </div>
    </Dialog>
  );
}

function RemoveDialog({ page, m, onRemove, onClose }: { page: Page; m: AccessMember; onRemove: () => Promise<void>; onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { name } = m.person;
  return (
    <Dialog title={`Remove ${name} from ${page.project_name}?`} onClose={onClose}>
      <ul className="pa-ul">
        <li>
          {name} can't open the project, its investigations and its reports any more, also not by link or MCP.
        </li>
        <li>What they started stays, and a running investigation goes on.</li>
        <li>They can ask for access again.</li>
      </ul>
      {error && <div className="error">{error}</div>}
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
        <button
          className="btn pri"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            onRemove().then(onClose, (e: Error) => {
              setError(e.message);
              setBusy(false);
            });
          }}
        >
          Remove
        </button>
      </div>
    </Dialog>
  );
}

/** Loads the page, and again every few seconds: people ask while it is open. */
export function useProjectPeople(key: string) {
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refused, setRefused] = useState(false);
  const load = useCallback(
    () =>
      accessApi.people(key).then(
        (p) => {
          setPage(p);
          setError(null);
          setRefused(false);
        },
        (e: Error) => {
          setError(e.message);
          setRefused(e instanceof ApiError && (e.status === 401 || e.status === 403));
        },
      ),
    [key],
  );
  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), EVERY);
    return () => window.clearInterval(timer);
  }, [load]);
  return { page, setPage, error, refused, load };
}

/** ``projectId``: for a LUMINA Admin, who gives the other roles here as well. */
export function ProjectPeople({
  page,
  setPage,
  load,
  onChanged,
  projectId,
}: {
  page: Page;
  setPage: (page: Page) => void;
  load: () => Promise<void>;
  /** The numbers of requests in menus are different now. */
  onChanged: () => void;
  projectId?: string;
}) {
  const [done, setDone] = useState<Done | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<
    { kind: "give" } | { kind: "decline"; request: AccessRequest } | { kind: "remove"; member: AccessMember } | null
  >(null);
  const { project_key: key, project_name: project, waiting, members } = page;

  /** Rejects when it didn't work, after the page has what is true now. */
  async function change(act: () => Promise<Page>, now: Done) {
    try {
      setPage(await act());
      setDone(now);
      setError(null);
    } catch (e) {
      void load();
      throw e;
    } finally {
      onChanged();
    }
  }
  async function click(act: () => Promise<Page>, now: Done) {
    setBusy(true);
    setDone(null);
    await change(act, now).catch((e: Error) => setError(e.message));
    setBusy(false);
  }
  const undo = (ids: string[]) => async () => {
    try {
      for (const id of ids) setPage(await accessApi.undo(key, id));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
      void load();
    }
    onChanged();
  };
  const names = (list: AccessRequest[]) =>
    AND.format(list.length > 3 ? [...list.slice(0, 2).map((r) => r.person.name), `${list.length - 2} others`] : list.map((r) => r.person.name));
  const give = (list: AccessRequest[]) =>
    void click(() => accessApi.give(key, list.map((r) => r.id)), {
      text: `${names(list)} can open ${project} now.`,
      undo: undo(list.map((r) => r.id)),
    });
  /** Only a LUMINA Admin gives and takes the other two roles. */
  async function withRole(personId: string, role: ProjectRoleName | null) {
    await peopleApi.setRole(personId, projectId!, role);
    return accessApi.people(key);
  }
  const setRole = (m: AccessMember, role: ProjectRoleName) =>
    void click(() => withRole(m.person.id, role), { text: `${m.person.name} is ${ROLE_LABELS[role]} of ${project} now.` });
  const remove = (m: AccessMember) =>
    m.role === "user" ? accessApi.remove(key, m.person.id) : withRole(m.person.id, null);

  return (
    <>
      <DoneNote done={done} onUndo={() => setDone(null)} />
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      <div className="adm-scroll">
        <section className="card pa-asks" aria-labelledby="pa-w">
          <div className="pa-ch">
            <div>
              <h2 id="pa-w">Access requests</h2>
              <p>
                {waiting.length
                  ? "They signed in with their company account and see nothing of this project yet."
                  : "Nobody is waiting."}
              </p>
            </div>
            {waiting.length > 1 && (
              <button className="btn" disabled={busy} onClick={() => give(waiting)}>
                Give access to all {waiting.length}
              </button>
            )}
          </div>
          {waiting.length > 0 && (
            <ul>
              {waiting.map((r) => (
                <li key={r.id}>
                  <div>
                    <b>{r.person.name}</b>
                    <small>{r.person.email}</small>
                  </div>
                  <div>
                    {r.text ? <span>{r.text}</span> : <span className="muted">Nothing written</span>}
                    <small>
                      Asked {inText(r.asked_at)}
                      {r.has.length ? `. Has access to ${AND.format(r.has)}` : ". New in LUMINA"}
                    </small>
                  </div>
                  <div className="pa-btns">
                    <button className="btn pri" disabled={busy} aria-label={`Give access to ${r.person.name}`} onClick={() => give([r])}>
                      Give access
                    </button>
                    <button
                      className="btn"
                      disabled={busy}
                      aria-label={`Decline the request of ${r.person.name}`}
                      onClick={() => setDialog({ kind: "decline", request: r })}
                    >
                      Decline…
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="card scroll" aria-labelledby="pa-m">
          <div className="pa-ch pa-pad">
            <div>
              <h2 id="pa-m">Who has access</h2>
              <p>
                {projectId
                  ? "A Graph Manager also looks after the code graph. A Project Admin does that too, changes skills and instructions, and lets people in. LUMINA Admins open every project."
                  : "You decide who is a User. A LUMINA Admin decides who is Graph Manager or Project Admin."}
              </p>
            </div>
            <button className="btn" onClick={() => setDialog({ kind: "give" })}>
              Give access to someone
            </button>
          </div>
          <table className="t pa-t">
            <thead>
              <tr>
                <th scope="col">Person</th>
                <th scope="col">Role</th>
                <th scope="col">Since</th>
                <th scope="col">Last here</th>
                <th scope="col">
                  <span className="sr">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {members.map((m) => (
                <tr key={m.person.id}>
                  <th scope="row">
                    <b>{m.person.name}</b>
                    <small>{m.person.email}</small>
                  </th>
                  <td>
                    {projectId ? (
                      <select
                        aria-label={`Role of ${m.person.name}`}
                        value={m.role}
                        disabled={busy}
                        onChange={(e) => setRole(m, e.target.value as ProjectRoleName)}
                      >
                        <RoleOptions user />
                      </select>
                    ) : (
                      ROLE_LABELS[m.role]
                    )}
                  </td>
                  <td>
                    {fmtDate(m.given_at)}
                    <small>by {m.given_by}</small>
                  </td>
                  <td>{m.last_sign_in_at ? fmtWhen(m.last_sign_in_at) : <span className="muted">Not yet</span>}</td>
                  <td>
                    {(projectId || m.role === "user") && (
                      <button
                        className="lk"
                        aria-label={`Remove ${m.person.name}`}
                        onClick={() => setDialog({ kind: "remove", member: m })}
                      >
                        Remove…
                      </button>
                    )}
                  </td>
                </tr>
              ))}
              {members.length === 0 && (
                <tr>
                  <td colSpan={5} className="none">
                    Nobody yet, except LUMINA Admins.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </section>
        {members.length > 12 && <p className="muted ppl-more">{count(members.length, "person has", "people have")} access.</p>}
      </div>
      {dialog?.kind === "give" && (
        <GiveDialog
          page={page}
          roles={Boolean(projectId)}
          onClose={() => setDialog(null)}
          onGive={(p, role) =>
            role === "user"
              ? change(() => accessApi.add(key, p.id), { text: `${p.name} can open ${project} now.` })
              : change(() => withRole(p.id, role), { text: `${p.name} is ${ROLE_LABELS[role]} of ${project} now.` })
          }
        />
      )}
      {dialog?.kind === "decline" && (
        <DeclineDialog
          request={dialog.request}
          onClose={() => setDialog(null)}
          onDecline={(reason) =>
            change(() => accessApi.decline(key, dialog.request.id, reason), {
              text: `You declined the request of ${dialog.request.person.name}.`,
              undo: undo([dialog.request.id]),
            })
          }
        />
      )}
      {dialog?.kind === "remove" && (
        <RemoveDialog
          page={page}
          m={dialog.member}
          onClose={() => setDialog(null)}
          onRemove={() =>
            change(() => remove(dialog.member), {
              text: `${dialog.member.person.name} can't open ${project} any more.`,
            })
          }
        />
      )}
    </>
  );
}
