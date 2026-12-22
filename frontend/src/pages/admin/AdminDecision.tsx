import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  adminApi,
  decisionApi,
  type DecisionMode,
  type DecisionProject,
  type DecisionSettings,
  type OutputCheck,
  type OutputCheckFilter,
} from "../../api";
import { Dialog } from "../../components/Dialog";
import { money } from "../../components/RunPanels";
import { fmtWhen } from "../../format";
import { useAsync } from "../../useAsync";

const TOOL_TEXT: Record<string, string> = { scripts: "run_python and project scripts" };
const MODE_TEXT: Record<DecisionMode, string> = {
  off: "Off",
  watch: "Watch only",
  on: "On, hides results",
};
const SHOW_TEXT: [OutputCheckFilter, string][] = [
  ["wrong", "Wrong: it was evidence"],
  ["nothing", "Nothing relevant"],
  ["unsure", "Not sure"],
  ["failed", "Failed"],
  ["all", "All checked results"],
];

const num = (n: number) => n.toLocaleString();

/** /admin/decision-model: the small model that reads tool results before the agent does. */
export function AdminDecision() {
  const state = useAsync(decisionApi.get);
  const models = useAsync(adminApi.models);
  const [form, setForm] = useState<DecisionSettings | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const saved: DecisionSettings | null = state.data ? settingsOf(state.data) : null;
  useEffect(() => {
    if (state.data) setForm(settingsOf(state.data));
  }, [state.data]);

  const set = <K extends keyof DecisionSettings>(k: K, v: DecisionSettings[K]) =>
    setForm((f) => (f ? { ...f, [k]: v } : f));
  const changed = !!form && !!saved && JSON.stringify(form) !== JSON.stringify(saved);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    setBusy(true);
    setMsg(null);
    try {
      await decisionApi.save(form);
      state.reload();
      setMsg({ ok: true, text: "Saved. Turns that start from now on use it." });
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Decision model</h1>
          <p>A small model that reads big tool results before the agent does, and leaves out the ones that don't help.</p>
        </div>
      </div>
      {state.error && <div className="error">{state.error}</div>}
      {form && state.data && (
        <div className="dm">
          <div className="dm-top">
            <section className="card" aria-labelledby="dm-s">
              <h2 id="dm-s">Settings</h2>
              <form onSubmit={save}>
                <div className="sb-row">
                  <label className="field">
                    Model
                    <select value={form.model_id ?? ""} onChange={(e) => set("model_id", e.target.value || null)}>
                      <option value="">None: no result is checked</option>
                      {(models.data ?? []).map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.name}
                          {m.enabled ? "" : " (not for engineers)"}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field">
                    Projects without their own setting
                    <select
                      value={form.default_mode}
                      onChange={(e) => set("default_mode", e.target.value as "off" | "watch")}
                    >
                      <option value="watch">{MODE_TEXT.watch}</option>
                      <option value="off">{MODE_TEXT.off}</option>
                    </select>
                  </label>
                </div>
                <div className="dm-three">
                  <Num label="Check from (tokens)" value={form.min_tokens} on={(v) => set("min_tokens", v)} />
                  <Num label="Up to (tokens)" value={form.max_tokens} on={(v) => set("max_tokens", v)} />
                  <Num label="Time limit (seconds)" value={form.timeout_seconds} on={(v) => set("timeout_seconds", v)} />
                </div>
                <fieldset className="dm-tools">
                  <legend>Tools whose results are checked</legend>
                  {state.data.all_tools.map((t) => (
                    <label key={t}>
                      <input
                        type="checkbox"
                        checked={form.tools.includes(t)}
                        onChange={(e) =>
                          set(
                            "tools",
                            state.data!.all_tools.filter((x) => (x === t ? e.target.checked : form.tools.includes(x))),
                          )
                        }
                      />
                      <span className={TOOL_TEXT[t] ? undefined : "mono"}>{TOOL_TEXT[t] ?? t}</span>
                    </label>
                  ))}
                </fieldset>
                <div className="proxy-actions">
                  {msg && <span className={msg.ok ? "tag ok" : "error"}>{msg.text}</span>}
                  <button type="submit" className="btn pri" disabled={busy || !changed}>
                    Save
                  </button>
                </div>
              </form>
            </section>
            <section className="card dm-how" aria-labelledby="dm-h">
              <h2 id="dm-h">How it works</h2>
              <p>
                <strong>Watch only:</strong> the model answers and LUMINA records it. The agent still gets every
                result, so you can see what would have been hidden before anything is.
              </p>
              <p>
                <strong>On:</strong> when nothing in a result helps, the agent gets a short note with the reason and
                goes on. It can open the full result at any time.
              </p>
              <p>
                <strong>Never hidden:</strong> crashes, stack traces, fatal lines, failed scripts, and lines the
                agent's notes already cite. If the model isn't sure, takes too long or fails, the agent gets the
                result.
              </p>
              <p>
                <strong>Wrong answers:</strong> when an investigation has a report, LUMINA looks up whether the agent
                cited something the model called irrelevant. A project is ready for hiding after{" "}
                {num(state.data.needed)} “nothing relevant” answers without a wrong one.
              </p>
            </section>
          </div>
          <Projects rows={state.data.projects} hasModel={!!state.data.model_id} reload={state.reload} />
          <Checks projects={state.data.projects} />
        </div>
      )}
    </>
  );
}

function settingsOf(d: DecisionSettings): DecisionSettings {
  const { model_id, default_mode, min_tokens, max_tokens, timeout_seconds, tools } = d;
  return { model_id, default_mode, min_tokens, max_tokens, timeout_seconds, tools };
}

function Num({ label, value, on }: { label: string; value: number; on: (v: number) => void }) {
  return (
    <label className="field">
      {label}
      <input type="number" value={String(value)} onChange={(e) => on(Number(e.target.value))} />
    </label>
  );
}

function Projects({
  rows,
  hasModel,
  reload,
}: {
  rows: DecisionProject[];
  hasModel: boolean;
  reload: () => void;
}) {
  const [asking, setAsking] = useState<DecisionProject | null>(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function apply(p: DecisionProject, mode: DecisionMode | null, why = "") {
    setBusy(true);
    setError(null);
    try {
      await decisionApi.setProject(p.id, mode, why);
      setAsking(null);
      setReason("");
      reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card dm-list" aria-labelledby="dm-p">
      <h2 id="dm-p">Projects</h2>
      {!hasModel && <p className="muted">Pick a model above first. Until then no result is checked.</p>}
      {error && !asking && <div className="error">{error}</div>}
      <div className="dm-scroll">
        <table className="t">
          <thead>
            <tr>
              <th scope="col">Project</th>
              <th scope="col">Decision model</th>
              <th scope="col" className="num">
                Checked
              </th>
              <th scope="col" className="num">
                Nothing relevant
              </th>
              <th scope="col" className="num">
                Wrong
              </th>
              <th scope="col" className="num">
                Hidden
              </th>
              <th scope="col" className="num">
                Tokens saved
              </th>
              <th scope="col" className="num">
                Cost
              </th>
              <th scope="col">Ready for hiding</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((p) => (
              <tr key={p.id}>
                <th scope="row" style={{ fontWeight: 600 }}>
                  {p.name}
                </th>
                <td>
                  <select
                    aria-label={`Decision model for ${p.name}`}
                    value={p.setting ?? ""}
                    disabled={busy}
                    onChange={(e) => {
                      const mode = (e.target.value || null) as DecisionMode | null;
                      setError(null);
                      if (mode === "on") setAsking(p);
                      else void apply(p, mode);
                    }}
                  >
                    <option value="">As set above</option>
                    <option value="off">{MODE_TEXT.off}</option>
                    <option value="watch">{MODE_TEXT.watch}</option>
                    <option value="on" disabled={!hasModel}>
                      {MODE_TEXT.on}
                    </option>
                  </select>
                  {p.paused && (
                    <div className="dm-paused">
                      Watching only: the model or its instructions changed since you turned it on.{" "}
                      <button className="lk" onClick={() => setAsking(p)}>
                        Turn on again
                      </button>
                    </div>
                  )}
                </td>
                <td className="num">{num(p.checked)}</td>
                <td className="num">{num(p.nothing)}</td>
                <td className="num">{p.wrong ? <span className="tag fail">{num(p.wrong)}</span> : 0}</td>
                <td className="num">
                  {num(p.hidden)}
                  {p.opened > 0 && <div className="dm-sub">{num(p.opened)} opened later</div>}
                </td>
                <td className="num">
                  {num(p.saved_tokens)}
                  {p.saved_tokens > 0 && p.hidden === 0 && <div className="dm-sub">if it had been on</div>}
                </td>
                <td className="num">
                  {money(p.cost)}
                  {p.cost_missing && " *"}
                </td>
                <td>
                  {p.blocker ? <span className="muted">{p.blocker}</span> : <span className="tag ok">Ready</span>}
                </td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={9} className="muted" style={{ padding: 18 }}>
                  No projects yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {rows.some((p) => p.cost_missing) && (
        <p className="muted">* The proxy didn't report a cost for some calls; they count as 0.</p>
      )}
      {asking && (
        <Dialog
          title={`Hide results in ${asking.name}?`}
          onClose={() => {
            setAsking(null);
            setError(null);
          }}
        >
          <p>
            From the next turn on, the agent gets a short note instead of a result in which the model finds nothing
            relevant. It can still open the full result.
          </p>
          {asking.blocker && (
            <>
              <p>
                <span className="tag warn">Not ready yet</span> {asking.blocker}
              </p>
              <label className="field">
                Why turn it on anyway? (goes into the audit log)
                <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
              </label>
            </>
          )}
          {error && <div className="error">{error}</div>}
          <div className="dlg-actions">
            <button className="btn" onClick={() => setAsking(null)}>
              Keep it as it is
            </button>
            <button
              className="btn pri"
              disabled={busy || (!!asking.blocker && !reason.trim())}
              onClick={() => void apply(asking, "on", reason)}
            >
              Turn hiding on
            </button>
          </div>
        </Dialog>
      )}
    </section>
  );
}

function Checks({ projects }: { projects: DecisionProject[] }) {
  const [show, setShow] = useState<OutputCheckFilter>("nothing");
  const [project, setProject] = useState("");
  const [older, setOlder] = useState<{ checks: OutputCheck[]; more: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const first = useAsync(() => decisionApi.checks(show, project || null), [show, project]);
  useEffect(() => setOlder(null), [first.data]);

  const rows = [...(first.data?.checks ?? []), ...(older?.checks ?? [])];
  const more = older ? older.more : !!first.data?.more;

  async function load() {
    setError(null);
    try {
      const next = await decisionApi.checks(show, project || null, rows[rows.length - 1].id);
      setOlder({ checks: [...(older?.checks ?? []), ...next.checks], more: next.more });
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <section className="card dm-list" aria-labelledby="dm-c">
      <div className="dm-list-h">
        <h2 id="dm-c">Checked results</h2>
        <div className="filters">
          <label className="field">
            Answer
            <select value={show} onChange={(e) => setShow(e.target.value as OutputCheckFilter)}>
              {SHOW_TEXT.map(([k, text]) => (
                <option key={k} value={k}>
                  {text}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Project
            <select value={project} onChange={(e) => setProject(e.target.value)}>
              <option value="">All</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
        </div>
      </div>
      {(first.error || error) && <div className="error">{first.error ?? error}</div>}
      <ul className="dm-checks">
        {rows.map((c) => (
          <li key={c.id}>
            <div className="dm-check-h">
              <Answer c={c} />
              <Link to={`/investigations/${c.investigation_id}`}>
                {c.project_key} · {c.ticket_key ?? c.title}
              </Link>
              <span className="mono">
                #{c.call_number} {c.tool}
              </span>
              {c.agent !== "main" && <span className="act-agent">{c.agent}</span>}
              <span className="muted dm-when">
                {fmtWhen(c.created_at)} · {c.model_name}
              </span>
            </div>
            {typeof c.args.looking_for === "string" && <p className="muted">Looking for: {c.args.looking_for}</p>}
            <p>{c.reason || "No reason given."}</p>
            {c.noticed && <p>Also noticed: {c.noticed}</p>}
            {c.wrong && (
              <p className="dm-wrong">
                The agent later cited <span className="mono">{c.wrong_refs.join(", ")}</span>
              </p>
            )}
          </li>
        ))}
        {first.data && rows.length === 0 && <li className="muted">Nothing here yet.</li>}
      </ul>
      {more && (
        <div>
          <button className="btn" onClick={load}>
            Show older ones
          </button>
        </div>
      )}
    </section>
  );
}

function Answer({ c }: { c: OutputCheck }) {
  if (c.wrong) return <span className="tag fail">Wrong</span>;
  if (c.answer === "nothing") {
    if (!c.hidden) return <span className="tag warn">Would be hidden</span>;
    return <span className="tag warn">{c.opened ? "Hidden, opened later" : "Hidden"}</span>;
  }
  if (c.answer === "relevant") return <span className="tag ok">Relevant</span>;
  if (c.answer === "unsure") return <span className="tag old">Not sure</span>;
  return <span className="tag fail">Failed</span>;
}
