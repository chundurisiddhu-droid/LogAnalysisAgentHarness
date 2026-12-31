import { useState } from "react";
import { peopleApi, ROLE_LABELS, type EarlierRoles } from "../api";
import { DoneNote, type Done } from "./ProjectPeople";

const what = ({ admin, roles }: Pick<EarlierRoles, "admin" | "roles">) =>
  [...(admin ? ["LUMINA Admin"] : []), ...roles.map((r) => `${ROLE_LABELS[r.role]} of ${r.project_name}`)].join(", ");

/** People had their roles with an ID before company sign-in was on. A LUMINA Admin gives each of them to
 * the company account of the same person. LUMINA only proposes whose it is: nobody gets a role by itself. */
export function EarlierRolesCard({ earlier, onDone }: { earlier: EarlierRoles[]; onDone: () => void }) {
  const [done, setDone] = useState<Done | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picked, setPicked] = useState<Record<string, string>>({});
  const [removing, setRemoving] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!earlier.length && !done) return null;

  async function run(change: () => Promise<Done | null>) {
    setBusy(true);
    setError(null);
    try {
      setDone(await change());
      setRemoving(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      onDone();
    }
  }

  const give = (e: EarlierRoles, account: EarlierRoles["accounts"][number]) =>
    run(async () => {
      const given = await peopleApi.giveEarlier(account.id, e.id);
      const has = (id: string | null) => given.some((g) => g.project_id === id);
      return {
        text: `${account.name} is now ${what({ admin: has(null), roles: e.roles.filter((r) => has(r.project_id)) })}.`,
        undo: async () => {
          for (const g of given)
            await (g.project_id ? peopleApi.setRole(account.id, g.project_id, null) : peopleApi.setAdmin(account.id, false));
        },
      };
    });

  return (
    <>
      <DoneNote
        done={done}
        onUndo={() => {
          setDone(null);
          onDone();
        }}
      />
      {error && <div className="error">{error}</div>}
      {earlier.length > 0 && (
        <section className="card scroll" aria-labelledby="ppl-e">
          <div className="ppl-th">
            <h2 id="ppl-e">Roles from before company sign-in</h2>
            <p className="muted">
              These people had a role with an ID of their own. Now their company account needs it. LUMINA compares the
              names, and you decide.
            </p>
          </div>
          <ul className="ppl-early">
            {earlier.map((e) => {
              const account = e.accounts.length === 1 ? e.accounts[0] : e.accounts.find((a) => a.id === picked[e.id]);
              return (
                <li key={e.id}>
                  <span>
                    <b>{e.name}</b>
                    <small>{what(e)}</small>
                  </span>
                  {removing === e.id ? (
                    <span className="ppl-gone">
                      The ID {e.login_id} and its roles are gone then, also if company sign-in is switched off again.
                    </span>
                  ) : e.accounts.length > 1 ? (
                    <select
                      aria-label={`Company account of ${e.name}`}
                      value={picked[e.id] ?? ""}
                      onChange={(x) => setPicked({ ...picked, [e.id]: x.target.value })}
                    >
                      <option value="">Choose the company account</option>
                      {e.accounts.map((a) => (
                        <option key={a.id} value={a.id}>
                          {[a.name, a.email].filter(Boolean).join(", ")}
                        </option>
                      ))}
                    </select>
                  ) : account ? (
                    <span>
                      {account.name}
                      <small>{account.email}</small>
                    </span>
                  ) : (
                    <span className="muted">Waits for the first sign-in</span>
                  )}
                  <span className="ppl-acts">
                    {removing === e.id ? (
                      <>
                        <button className="btn" onClick={() => setRemoving(null)}>
                          Cancel
                        </button>
                        <button
                          className="btn pri"
                          disabled={busy}
                          onClick={() => void run(() => peopleApi.removeLogin(e.id).then(() => null))}
                        >
                          Remove {e.login_id}
                        </button>
                      </>
                    ) : (
                      <>
                        {!e.admin && (
                          <button className="lk red" aria-label={`Remove the ID of ${e.name}`} onClick={() => setRemoving(e.id)}>
                            Remove…
                          </button>
                        )}
                        {e.accounts.length > 0 && (
                          <button
                            className="btn pri"
                            aria-label={`${e.roles.length + Number(e.admin) > 1 ? "Give the roles" : "Give the role"} to ${e.name}`}
                            disabled={busy || !account}
                            onClick={() => account && void give(e, account)}
                          >
                            {e.roles.length + Number(e.admin) > 1 ? "Give the roles" : "Give the role"}
                          </button>
                        )}
                      </>
                    )}
                  </span>
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </>
  );
}
