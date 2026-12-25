import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { adminApi, trackersApi, type AgentType } from "../../api";
import { Icon } from "../../components/Icon";
import { TrackerSelect, trackerChange } from "../../components/TrackerSelect";
import { useAsync } from "../../useAsync";
import { AgentChoice } from "./project/AgentChoice";
import { prefixesOf } from "./project/Tickets";

/** A key made of a name: "Seat control" becomes SC, "Gateway" becomes GAT. */
export function keyFor(name: string): string {
  const words = name
    .normalize("NFD")
    .replace(/[^A-Za-z0-9\s]/g, "")
    .toUpperCase()
    .split(/\s+/)
    .filter(Boolean);
  // A key starts with a letter, and has at least two.
  const initials = words.map((w) => w[0]).join("").replace(/^[0-9]+/, "");
  return initials.length > 1 ? initials.slice(0, 16) : words.join("").replace(/^[0-9]+/, "").slice(0, 3);
}

/** /admin/projects/new: what a project needs at first. Its page then says what is still open. */
export function AdminNewProject() {
  const models = useAsync(adminApi.models);
  const trackers = useAsync(trackersApi.list);
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [typedKey, setTypedKey] = useState<string | null>(null);
  const [description, setDescription] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  const [prefixes, setPrefixes] = useState("");
  const [agent, setAgent] = useState<AgentType>("rca");
  const [modelId, setModelId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const enabled = (models.data ?? []).filter((m) => m.enabled);
  const key = typedKey ?? keyFor(name);
  // The only connection there is, else the admin chooses. The same for the model.
  const tracker = chosen ?? (trackers.data?.length === 1 ? trackers.data[0].id : "");
  const model = modelId ?? (enabled.length === 1 ? enabled[0].id : "");
  const type = trackers.data?.find((t) => t.id === tracker)?.tracker_type ?? tracker;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const p = await adminApi.createProject({
        key,
        name,
        description,
        ...trackerChange(tracker),
        ticket_prefixes: type === "jira" ? prefixesOf(prefixes) : [],
        default_agent: agent,
        default_model_id: model || null,
      });
      navigate(`/admin/projects/${p.key}`, { state: { said: `${p.name} is there. Below you see what it still needs.` } });
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <>
      <div className="adm-head">
        <div>
          <Link className="back" to="/admin/projects">
            <Icon name="back" size={15} />
            All projects
          </Link>
          <h1>Add a project</h1>
          <p>Only its name and its tickets for now. After that, its page shows how to add the code graph, skills and people.</p>
        </div>
      </div>
      {trackers.error && <div className="error">{trackers.error}</div>}
      <form className="card new-pr" onSubmit={submit} aria-label="New project">
        <div className="new-pr-in">
          <div>
            <h2>What is it called?</h2>
            <div className="two one">
              <label className="field">
                Name
                <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} autoFocus placeholder="Seat control" />
              </label>
              <label className="field">
                Key
                <input
                  className="mono"
                  value={key}
                  onChange={(e) => setTypedKey(e.target.value.toUpperCase())}
                  required
                  pattern="[A-Z][A-Z0-9]{1,15}"
                  title="2 to 16 letters or digits, starting with a letter"
                  placeholder="SEAT"
                />
                <span className="hint">Short. It can't be changed later.</span>
              </label>
            </div>
            <label className="field">
              Description
              <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={2} maxLength={4000} placeholder="You can leave this empty" />
            </label>
            <h2>Where do its tickets come from?</h2>
            <div className="two">
              <label className="field">
                Connection
                <TrackerSelect trackers={trackers.data ?? []} value={tracker} onChange={setChosen} />
                <span className="hint">
                  Another server? Add it once on the page <Link to="/admin/trackers">Jira and RTC</Link>.
                </span>
              </label>
              {type === "jira" && (
                <label className="field">
                  Only tickets that start with
                  <input value={prefixes} onChange={(e) => setPrefixes(e.target.value.toUpperCase())} placeholder="Any ticket" />
                  <span className="hint">For example SUZ, TCU. Empty: every ticket there.</span>
                </label>
              )}
            </div>
          </div>
          <div>
            <h2>How do its investigations start?</h2>
            <AgentChoice value={agent} onChange={setAgent} />
            <label className="field">
              Model
              <select value={model} onChange={(e) => setModelId(e.target.value)}>
                <option value="">None: people pick one each time</option>
                {enabled.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
              <span className="hint">People can pick another one.</span>
            </label>
          </div>
        </div>
        {error && <div className="error">{error}</div>}
        <div className="dlg-actions">
          <Link className="btn" to="/admin/projects">
            Cancel
          </Link>
          <button type="submit" className="btn pri" disabled={busy || !name.trim() || !key || !tracker}>
            Add the project
          </button>
        </div>
      </form>
    </>
  );
}
