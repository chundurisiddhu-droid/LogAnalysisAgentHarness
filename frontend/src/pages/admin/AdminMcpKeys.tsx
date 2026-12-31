import { useState } from "react";
import { Link } from "react-router-dom";
import { mcpKeysApi, peopleApi, type McpKey, type McpKeyCreated, type McpKeyMakers } from "../../api";
import { PersonSelect } from "../../components/PersonSelect";
import { Snippet } from "../../components/Snippet";
import { fmtDay, fmtWhen } from "../../format";
import { useCompany } from "../../identity";
import { claudeCodeCommand, mcpUrl, otherConfig } from "../../mcpClients";
import { useAsync } from "../../useAsync";

function NewKey({ made, onClose }: { made: McpKeyCreated; onClose: () => void }) {
  return (
    <section className="card mk-new" aria-label="The new key">
      <div className="mk-new-h">
        <div>
          <h2>Key for {made.user_name}</h2>
          <p className="muted">
            Give it to {made.user_name} now: LUMINA shows it only this once and keeps only a hash. Whatever their
            assistant does with it is recorded under their name. The <Link to="/guide/mcp">MCP guide</Link> tells them
            how to connect and what to say.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Done
        </button>
      </div>
      <Snippet title="Key" text={made.key} />
      <Snippet title="Claude Code" text={claudeCodeCommand(made.key)} />
      <Snippet title="Other MCP clients (Streamable HTTP)" text={otherConfig(made.key)} />
      <Snippet title="The guide, to send with the key" text={`${window.location.origin}/guide/mcp`} />
    </section>
  );
}

function Status({ k }: { k: McpKey }) {
  if (k.state === "revoked") return <span className="tag old">Revoked</span>;
  if (k.state === "blocked") return <span className="tag fail">Person blocked</span>;
  if (k.state === "asleep") return <span className="tag warn">Asleep</span>;
  return <span className="tag ok">Active</span>;
}

const DAY = 24 * 3600 * 1000;

/** What to know about a key beyond its state, with company sign-in on. */
function Until({ k }: { k: McpKey }) {
  if (k.opens_nothing && k.state === "active") return <>Belongs to nobody, so it opens no project</>;
  if (k.state === "asleep") {
    return <>{k.person_id ? "Works again once they sign in to LUMINA" : "Belongs to nobody. Make a new one"}</>;
  }
  if (k.state !== "active" || !k.works_until) return null;
  if (!k.person_id) return <>Belongs to nobody, stops {fmtDay(k.works_until)}</>;
  if (Date.parse(k.works_until) - Date.now() > 30 * DAY) return null;
  return <>Falls asleep {fmtDay(k.works_until)}, unless they sign in</>;
}

const FILTERS: { id: string; name: string; has: (k: McpKey) => boolean }[] = [
  { id: "all", name: "All", has: (k) => k.state !== "revoked" },
  { id: "never", name: "Never used", has: (k) => k.state !== "revoked" && !k.last_used_at },
  { id: "asleep", name: "Asleep", has: (k) => k.state === "asleep" },
  { id: "nobody", name: "Belongs to nobody", has: (k) => k.state !== "revoked" && !k.person_id },
  { id: "revoked", name: "Revoked", has: (k) => k.state === "revoked" },
];

/** Who makes keys once company sign-in is on (F-59). */
function Makers({ makers, onSet }: { makers: McpKeyMakers; onSet: (makers: McpKeyMakers) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const choice = (id: McpKeyMakers, name: string, text: string) => (
    <label className={makers === id ? "choice on" : "choice"}>
      <input
        type="radio"
        name="mcp-key-makers"
        checked={makers === id}
        disabled={busy}
        onChange={() => {
          setBusy(true);
          void onSet(id).finally(() => setBusy(false));
        }}
      />
      <span>
        <strong>{name}</strong>
        <small>{text}</small>
      </span>
    </label>
  );
  return (
    <section className="card mk-who" aria-labelledby="mk-who">
      <h2 id="mk-who">Who makes the keys</h2>
      <div className="csi-pos pa-sw" role="radiogroup" aria-labelledby="mk-who">
        {choice(
          "everyone",
          "Everyone, for themselves",
          "On the page MCP guide, after signing in. Nobody has to ask, and only the person sees the key.",
        )}
        {choice("admins", "Only LUMINA Admins", "You make each key here and send it. Keys that people have go on working.")}
      </div>
    </section>
  );
}

/** /admin/mcp-keys: the keys for LUMINA's MCP server. With company sign-in on, people make their own. */
export function AdminMcpKeys() {
  const keys = useAsync(mcpKeysApi.list);
  const company = useCompany();
  const makers = useAsync(
    () => (company ? mcpKeysApi.makers().then((m) => m.makers) : Promise.resolve("admins" as const)),
    [Boolean(company)],
  );
  const here = !company || makers.data === "admins";
  const people = useAsync(
    () =>
      company && here
        ? peopleApi.list({ limit: 1000 }).then((all) => all.people.filter((p) => p.company))
        : Promise.resolve([]),
    [Boolean(company), here],
  );
  const [find, setFind] = useState("");
  const [filter, setFilter] = useState("all");
  const [name, setName] = useState("");
  const [personId, setPersonId] = useState("");
  const [note, setNote] = useState("");
  const [made, setMade] = useState<McpKeyCreated | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setMade(await mcpKeysApi.create(company ? { person_id: personId } : { user_name: name }, note));
      setName("");
      setPersonId("");
      setNote("");
      keys.reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function revoke(id: string) {
    setError(null);
    try {
      await mcpKeysApi.revoke(id);
      setConfirm(null);
      keys.reload();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function setMakers(who: McpKeyMakers) {
    setError(null);
    try {
      await mcpKeysApi.setMakers(who);
      makers.reload();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const all = keys.data ?? [];
  const active = all.filter((k) => k.state === "active").length;
  const word = find.trim().toLowerCase();
  // With typed names there are few keys, and the list shows all of them, as it always did.
  const chosen = FILTERS.find((f) => f.id === filter) ?? FILTERS[0];
  const shown = company
    ? all.filter((k) => chosen.has(k) && `${k.user_name} ${k.note}`.toLowerCase().includes(word))
    : all;
  return (
    <>
      <div className="adm-head">
        <div>
          <h1>MCP keys</h1>
          <p>
            AI assistants (Claude Code and other MCP clients) use LUMINA at{" "}
            <span className="mono">{mcpUrl()}</span> with a person's key.{" "}
            {company
              ? "A key falls asleep when its person hasn't signed in for 90 days. "
              : "One key per person; revoke it when they leave or lose it. "}
            The <Link to="/guide/mcp">MCP guide</Link> is for them. {active} active.
          </p>
        </div>
      </div>
      <div className="adm-scroll">
        {company && makers.data && <Makers makers={makers.data} onSet={setMakers} />}
        {makers.error && <div className="error">{makers.error}</div>}
        {here && (
          <form className="card mk-form" onSubmit={create} aria-label="Make a key">
            <label className="field">
              Person
              {company ? (
                <PersonSelect people={people.data ?? []} value={personId} onChange={setPersonId} />
              ) : (
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Their name, as they type it in LUMINA"
                  maxLength={80}
                  required
                />
              )}
            </label>
            <label className="field wide">
              Note
              <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Optional: which laptop, why" />
            </label>
            <button className="btn pri" disabled={busy || !(company ? personId : name.trim())}>
              Make a key
            </button>
          </form>
        )}
        {error && <div className="error">{error}</div>}
        {keys.error && <div className="error">{keys.error}</div>}
        {made && <NewKey made={made} onClose={() => setMade(null)} />}
        {company && (
          <div className="mk-find">
            <label className="field">
              <span className="sr">Find a person</span>
              <input
                type="search"
                placeholder="Find a person"
                value={find}
                onChange={(e) => setFind(e.target.value)}
              />
            </label>
            <div className="hth-seg" role="group" aria-label="Which keys">
              {FILTERS.map((f) => {
                const n = all.filter(f.has).length;
                if (!n && f.id === "revoked") return null;
                return (
                  <button key={f.id} type="button" aria-pressed={chosen.id === f.id} onClick={() => setFilter(f.id)}>
                    {f.name} {n}
                  </button>
                );
              })}
            </div>
          </div>
        )}
        <section className="card scroll" aria-label="Keys">
          <table className="t">
            <thead>
              <tr>
                <th scope="col">Person</th>
                <th scope="col">Key</th>
                <th scope="col">Made</th>
                <th scope="col">Last used</th>
                <th scope="col">Status</th>
                <th scope="col">
                  <span className="sr">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {shown.map((k) => (
                <tr key={k.id} className={k.revoked_at ? "mk-revoked" : undefined}>
                  <th scope="row" className="long wide" style={{ fontWeight: 600 }}>
                    {k.user_name}
                    {k.note && (
                      <div className="muted" style={{ fontWeight: 400, fontSize: 12.5 }}>
                        {k.note}
                      </div>
                    )}
                  </th>
                  <td className="mono">{k.prefix}…</td>
                  <td>
                    {fmtWhen(k.created_at)} by {k.by_themselves ? "themselves" : k.created_by}
                  </td>
                  <td>{k.last_used_at ? fmtWhen(k.last_used_at) : <span className="muted">Never</span>}</td>
                  <td>
                    <Status k={k} />
                    <div className="muted" style={{ fontSize: 12.5 }}>
                      <Until k={k} />
                    </div>
                    {k.revoked_at && (
                      <div className="muted" style={{ fontSize: 12.5 }}>
                        {fmtWhen(k.revoked_at)} by {k.revoked_by}
                      </div>
                    )}
                  </td>
                  <td style={{ whiteSpace: "nowrap" }}>
                    {!k.revoked_at &&
                      (confirm === k.id ? (
                        <span className="mk-confirm">
                          <button className="lk red" onClick={() => revoke(k.id)}>
                            Revoke for good
                          </button>
                          <button className="lk" onClick={() => setConfirm(null)}>
                            Keep
                          </button>
                        </span>
                      ) : (
                        <button className="lk" onClick={() => setConfirm(k.id)}>
                          Revoke
                        </button>
                      ))}
                  </td>
                </tr>
              ))}
              {keys.data && !shown.length && (
                <tr>
                  <td colSpan={6} className="muted" style={{ padding: 18 }}>
                    {all.length
                      ? "No key like this."
                      : here
                        ? "No keys yet. Make one for each person who wants to use LUMINA from an AI assistant."
                        : "No keys yet. People make them on the page MCP guide."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </section>
      </div>
    </>
  );
}
