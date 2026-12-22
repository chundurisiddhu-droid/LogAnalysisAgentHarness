import { useState } from "react";
import { mcpKeysApi, type McpKey, type McpKeyCreated } from "../../api";
import { fmtWhen } from "../../format";
import { useAsync } from "../../useAsync";

/** The address MCP clients connect to: this server's /mcp. */
function mcpUrl() {
  return `${window.location.origin}/mcp`;
}

function NewKey({ made, onClose }: { made: McpKeyCreated; onClose: () => void }) {
  const [copied, setCopied] = useState<string | null>(null);
  const url = mcpUrl();
  const claudeCode = `claude mcp add --transport http lumina ${url} --header "Authorization: Bearer ${made.key}"`;
  const json = JSON.stringify(
    { mcpServers: { lumina: { type: "http", url, headers: { Authorization: `Bearer ${made.key}` } } } },
    null,
    2,
  );

  function copy(what: string, text: string) {
    navigator.clipboard?.writeText(text).then(
      () => setCopied(what),
      () => setCopied(null),
    );
  }

  return (
    <section className="card mk-new" aria-label="The new key">
      <div className="mk-new-h">
        <div>
          <h2>Key for {made.user_name}</h2>
          <p className="muted">
            Give it to {made.user_name} now: LUMINA shows it only this once and keeps only a hash. Whatever their
            assistant does with it is recorded under their name.
          </p>
        </div>
        <button className="btn" onClick={onClose}>
          Done
        </button>
      </div>
      <div className="mk-snip">
        <div className="mk-snip-h">
          <b>Key</b>
          <button className="lk" onClick={() => copy("key", made.key)}>
            {copied === "key" ? "Copied" : "Copy"}
          </button>
        </div>
        <code className="mono mk-key">{made.key}</code>
      </div>
      <div className="mk-snip">
        <div className="mk-snip-h">
          <b>Claude Code</b>
          <button className="lk" onClick={() => copy("cc", claudeCode)}>
            {copied === "cc" ? "Copied" : "Copy"}
          </button>
        </div>
        <pre className="mono">{claudeCode}</pre>
      </div>
      <div className="mk-snip">
        <div className="mk-snip-h">
          <b>Other MCP clients (Streamable HTTP)</b>
          <button className="lk" onClick={() => copy("json", json)}>
            {copied === "json" ? "Copied" : "Copy"}
          </button>
        </div>
        <pre className="mono">{json}</pre>
      </div>
    </section>
  );
}

function Status({ k }: { k: McpKey }) {
  if (k.revoked_at) return <span className="tag old">Revoked</span>;
  return <span className="tag ok">Active</span>;
}

/** /admin/mcp-keys: one key per person for LUMINA's MCP server (F-28). */
export function AdminMcpKeys() {
  const keys = useAsync(mcpKeysApi.list);
  const [name, setName] = useState("");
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
      setMade(await mcpKeysApi.create(name, note));
      setName("");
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

  const active = (keys.data ?? []).filter((k) => !k.revoked_at).length;
  return (
    <>
      <div className="adm-head">
        <div>
          <h1>MCP keys</h1>
          <p>
            AI assistants (Claude Code and other MCP clients) use LUMINA at{" "}
            <span className="mono">{mcpUrl()}</span> with a person's key. One key per person; revoke it when they
            leave or lose it. {active} active.
          </p>
        </div>
      </div>
      <div className="adm-scroll">
        <form className="card mk-form" onSubmit={create} aria-label="Make a key">
          <label className="field">
            Person
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Their name, as they type it in LUMINA"
              maxLength={80}
              required
            />
          </label>
          <label className="field wide">
            Note
            <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Optional: which laptop, why" />
          </label>
          <button className="btn pri" disabled={busy || !name.trim()}>
            Make a key
          </button>
        </form>
        {error && <div className="error">{error}</div>}
        {keys.error && <div className="error">{keys.error}</div>}
        {made && <NewKey made={made} onClose={() => setMade(null)} />}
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
              {(keys.data ?? []).map((k) => (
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
                    {fmtWhen(k.created_at)} by {k.created_by}
                  </td>
                  <td>{k.last_used_at ? fmtWhen(k.last_used_at) : <span className="muted">Never</span>}</td>
                  <td>
                    <Status k={k} />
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
              {keys.data?.length === 0 && (
                <tr>
                  <td colSpan={6} className="muted" style={{ padding: 18 }}>
                    No keys yet. Make one for each person who wants to use LUMINA from an AI assistant.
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
