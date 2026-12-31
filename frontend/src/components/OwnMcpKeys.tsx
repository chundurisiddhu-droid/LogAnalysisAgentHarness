// The person's own MCP keys, on the page MCP guide: make one, see when it is used, remove it (F-59).
// Only with company sign-in on; with typed names a LUMINA Admin makes them.

import { useEffect, useRef, useState } from "react";
import { useAccess } from "../access";
import { ownMcpKeysApi, type OwnMcpKey, type OwnMcpKeyCreated } from "../api";
import { fmtDay, fmtWhen } from "../format";
import { AskDialog } from "./AskAccess";
import { Icon } from "./Icon";
import { Snippet } from "./Snippet";

const LOOK_EVERY = 3_000;
const AND = new Intl.ListFormat("en-GB");

/** Which projects the key opens, for someone who can't open all of them. */
function Projects() {
  const { state } = useAccess();
  const [asking, setAsking] = useState(false);
  if (!state) return null;
  const open = state.projects.filter((p) => p.open).map((p) => p.name);
  const more = open.length < state.projects.length;
  return (
    <>
      {" "}
      {open.length === 0 ? (
        <>It opens the same projects as you, and you have none yet.</>
      ) : (
        <>
          It opens the same projects as you:{" "}
          <strong>{open.length > 4 ? `${open.length} projects` : AND.format(open)}</strong>.
        </>
      )}
      {more && (
        <>
          {" "}
          {open.length > 0 && "You need another project? "}
          <button type="button" className="elk mky-ask" onClick={() => setAsking(true)}>
            Ask for {open.length ? "it" : "one"}
          </button>
        </>
      )}
      {asking && <AskDialog state={state} onClose={() => setAsking(false)} />}
    </>
  );
}

const nameOf = (k: OwnMcpKey) => k.note || "Key without a name";

function Table({ keys, onRemoved }: { keys: OwnMcpKey[]; onRemoved: (k: OwnMcpKey) => void }) {
  const [confirm, setConfirm] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function remove(k: OwnMcpKey) {
    setError(null);
    try {
      await ownMcpKeysApi.remove(k.id);
      setConfirm(null);
      onRemoved(k);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <>
      <div className="gd-scroll">
        <table className="gd-t mky-t" aria-label="Your keys">
          <thead>
            <tr>
              <th scope="col">Key</th>
              <th scope="col">Starts with</th>
              <th scope="col">Made</th>
              <th scope="col">Last used</th>
              <th scope="col">
                <span className="sr">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {keys.map((k) => (
              <tr key={k.id}>
                <th scope="row" className="long">
                  {nameOf(k)}
                </th>
                <td>
                  <code>{k.prefix}…</code>
                </td>
                <td>{fmtDay(k.created_at)}</td>
                <td>{k.last_used_at ? fmtWhen(k.last_used_at) : "Never"}</td>
                <td>
                  {confirm === k.id ? (
                    <span className="mky-rm">
                      <button type="button" className="elk mky-red" onClick={() => void remove(k)}>
                        Remove for good
                      </button>
                      <button type="button" className="elk" onClick={() => setConfirm(null)}>
                        Keep
                      </button>
                    </span>
                  ) : (
                    <button
                      type="button"
                      className="elk"
                      aria-label={`Remove ${nameOf(k)}`}
                      onClick={() => setConfirm(k.id)}
                    >
                      Remove
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
    </>
  );
}

function Form({ first, onMade }: { first: boolean; onMade: (made: OwnMcpKeyCreated) => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function make(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onMade(await ownMcpKeysApi.make(note.trim()));
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <>
      <form className="mky-make" onSubmit={(e) => void make(e)}>
        <label className="field">
          Name of the key (optional)
          <input
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="For example: my laptop"
            maxLength={80}
            autoFocus={!first}
          />
        </label>
        <button className="btn-red" disabled={busy}>
          Make my key
        </button>
      </form>
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
    </>
  );
}

function Fresh({ made, onDone }: { made: OwnMcpKeyCreated; onDone: () => void }) {
  return (
    <div className="mky-new">
      <div className="mky-new-h" role="status">
        <b>
          <Icon name="check" size={18} />
          Your key is ready
        </b>
        <button type="button" className="ebtn" onClick={onDone}>
          Done
        </button>
      </div>
      <p>LUMINA shows it only now. Treat it like a password: whoever has it acts under your name.</p>
      <Snippet title={made.note ? `Key "${made.note}"` : "Key"} text={made.key} />
    </div>
  );
}

/** The section "Your key" of the guide. ``made``: the key that was just made, until the person is done
 * with it or leaves the page. */
export function OwnMcpKeys({
  keys,
  canMake,
  made,
  setMade,
  reload,
}: {
  keys: OwnMcpKey[];
  canMake: boolean;
  made: OwnMcpKeyCreated | null;
  setMade: (made: OwnMcpKeyCreated | null) => void;
  reload: () => void;
}) {
  const [more, setMore] = useState(false);
  const [gone, setGone] = useState<string | null>(null);
  if (made)
    return (
      <Fresh
        made={made}
        onDone={() => {
          setMade(null);
          reload();
        }}
      />
    );
  return (
    <>
      {canMake && (
        <p>
          Your assistant needs a key, so that LUMINA knows it works for you. Make it here. Nobody has to approve it.
          <Projects />
        </p>
      )}
      {keys.length > 0 && (
        <Table
          keys={keys}
          onRemoved={(k) => {
            setGone(nameOf(k));
            reload();
          }}
        />
      )}
      {gone && (
        <div className="mky-live" role="status">
          <Icon name="check" size={17} />
          <span>"{gone}" is removed. An assistant that used it can't open LUMINA any more.</span>
        </div>
      )}
      {canMake &&
        (keys.length > 0 && !more ? (
          <button type="button" className="ebtn mky-more" onClick={() => setMore(true)}>
            Make another key
          </button>
        ) : (
          <Form
            first={!keys.length}
            onMade={(m) => {
              setMore(false);
              setGone(null);
              setMade(m);
            }}
          />
        ))}
    </>
  );
}

/** Under the command with the new key: says when the assistant has really used it. */
export function FirstCall({ made }: { made: OwnMcpKeyCreated }) {
  const [used, setUsed] = useState(false);
  const asking = useRef(false);
  useEffect(() => {
    if (used) return;
    async function look() {
      if (document.hidden || asking.current) return;
      asking.current = true;
      try {
        const { keys } = await ownMcpKeysApi.list();
        if (keys.find((k) => k.id === made.id)?.last_used_at) setUsed(true);
      } catch {
        // The next look may get an answer. Nothing here depends on it.
      } finally {
        asking.current = false;
      }
    }
    const now = () => void look();
    const timer = window.setInterval(now, LOOK_EVERY);
    // Back from the terminal: the answer is there at once.
    document.addEventListener("visibilitychange", now);
    window.addEventListener("focus", now);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", now);
      window.removeEventListener("focus", now);
    };
  }, [made.id, used]);
  return (
    <div className={used ? "mky-live yes" : "mky-live"} role="status">
      {used ? <Icon name="check" size={18} /> : <span className="mky-dot" aria-hidden="true" />}
      <span>
        {used ? "It works. Your assistant used this key just now." : "LUMINA is waiting for the first call with this key."}
      </span>
    </div>
  );
}
