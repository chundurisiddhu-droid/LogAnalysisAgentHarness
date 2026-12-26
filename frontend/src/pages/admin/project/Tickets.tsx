import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  adminApi,
  ApiError,
  trackersApi,
  type AdminProject,
  type FileRules,
  type FileRulesState,
  type Tracker,
} from "../../../api";
import { Icon } from "../../../components/Icon";
import { TrackerSelect, trackerChange, trackerValue } from "../../../components/TrackerSelect";
import { inText } from "../../../format";
import { useAsync } from "../../../useAsync";

export const prefixesOf = (text: string) => text.split(/[,\s]+/).filter(Boolean);

interface Said {
  ok: boolean;
  text: string;
}

function Result({ msg }: { msg: Said | null }) {
  if (!msg) return null;
  return (
    <div className={`trk-result ${msg.ok ? "ok" : "fail"}`} role="status">
      {msg.text}
    </div>
  );
}

/** Which Jira or RTC connection the project uses, and which tickets there are its own. */
function Connection({
  project,
  trackers,
  onSaved,
  onTested,
}: {
  project: AdminProject;
  trackers: Tracker[];
  onSaved: () => void;
  onTested: () => void;
}) {
  const [value, setValue] = useState(trackerValue(project));
  const [prefixes, setPrefixes] = useState(project.ticket_prefixes.join(", "));
  const [msg, setMsg] = useState<Said | null>(null);
  const [busy, setBusy] = useState(false);
  const chosen = trackers.find((t) => t.id === value);
  const jira = (chosen?.tracker_type ?? value) === "jira";

  async function run(action: () => Promise<Said>) {
    setBusy(true);
    setMsg(null);
    try {
      setMsg(await action());
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  const save = () =>
    run(async () => {
      await adminApi.updateProject(project.id, { ...trackerChange(value), ticket_prefixes: prefixesOf(prefixes) });
      onSaved();
      return { ok: true, text: "Saved." };
    });
  const test = (id: string) =>
    run(async () => {
      const r = await trackersApi.test(id);
      onTested();
      return { ok: r.ok, text: r.message };
    });

  return (
    <form
      className="card pad"
      aria-labelledby="trk-h"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <div>
        <h2 id="trk-h">Where tickets come from</h2>
        <p className="sub">
          The address and the login are kept once for all projects, on the page{" "}
          <Link to="/admin/trackers">Jira and RTC</Link>.
        </p>
      </div>
      <label className="field">
        Connection
        <TrackerSelect trackers={trackers} value={value} onChange={setValue} />
        {chosen && (
          <span className="hint trk-at">
            {chosen.mode === "demo" ? "Made-up tickets, no server" : chosen.base_url}
            {chosen.mode === "live" && chosen.username && `, as ${chosen.username}`}
          </span>
        )}
      </label>
      {chosen?.state && !chosen.state.ok && !msg && (
        <Result msg={{ ok: false, text: `Since ${inText(chosen.state.since)}: ${chosen.state.message}` }} />
      )}
      {jira && (
        <label className="field">
          Only tickets that start with
          <input value={prefixes} onChange={(e) => setPrefixes(e.target.value.toUpperCase())} placeholder="Any ticket" />
          <span className="hint">For example SUZ, TCU. Empty: every ticket there.</span>
        </label>
      )}
      <Result msg={msg} />
      <div className="dlg-actions">
        <button type="button" className="btn" onClick={() => chosen && test(chosen.id)} disabled={busy || !chosen}>
          Test the connection
        </button>
        <button type="submit" className="btn pri" disabled={busy}>
          Save
        </button>
      </div>
    </form>
  );
}

/** The tag that a ticket gets once its analysis is done. */
function TicketTag({ project, onSaved }: { project: AdminProject; onSaved: () => void }) {
  const [tag, setTag] = useState(project.ticket_tag);
  const [auto, setAuto] = useState(project.auto_tag);
  const [bad, setBad] = useState("");
  const [msg, setMsg] = useState<Said | null>(null);
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const jira = project.tracker_type === "jira";
  const empty = !tag.trim();
  const on = auto && !empty;

  // In a low window the answer would come up below what people see.
  useEffect(() => {
    if (msg) end.current?.scrollIntoView?.({ block: "nearest" });
  }, [msg]);

  async function save() {
    setBusy(true);
    setBad("");
    setMsg(null);
    try {
      const saved = await adminApi.updateProject(project.id, { ticket_tag: tag, auto_tag: on });
      setTag(saved.ticket_tag);
      onSaved();
      // Saved, whatever the tracker says now.
      const said = await adminApi
        .checkTicketTag(project.id)
        .catch((err: Error) => ({ ok: false, message: err.message }));
      setMsg({ ok: said.ok, text: `Saved. ${said.message}` });
    } catch (err) {
      const text = (err as Error).message;
      if (err instanceof ApiError && err.status === 422) setBad(text);
      else setMsg({ ok: false, text });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="card pad"
      aria-labelledby="tag-h"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <div>
        <h2 id="tag-h">Tag on analysed tickets</h2>
        <p className="sub">
          LUMINA adds it to the {jira ? "Jira" : "RTC"} ticket, so everyone sees there that the analysis is done. The
          ticket's other tags stay.
        </p>
      </div>
      <label className="field">
        Tag for this project
        <input
          className={bad ? "mono bad" : "mono"}
          value={tag}
          maxLength={100}
          placeholder="No tag"
          aria-invalid={!!bad}
          onChange={(e) => {
            setTag(e.target.value);
            setBad("");
            setMsg(null);
          }}
        />
        {bad ? (
          <span className="tg-bad" role="alert">
            {bad}
          </span>
        ) : (
          <span className="hint">
            {jira ? "In Jira it is a label: no spaces." : "No spaces."} Leave it empty and LUMINA adds no tag.
          </span>
        )}
      </label>
      <label className={on ? "choice on" : empty ? "choice dim" : "choice"}>
        <input
          type="checkbox"
          checked={on}
          disabled={empty}
          onChange={(e) => {
            setAuto(e.target.checked);
            setMsg(null);
          }}
        />
        <span>
          <b>Add the tag automatically</b>
          <small>
            {empty
              ? "Type a tag first."
              : on
                ? "As soon as a report is ready. If the ticket has the tag already, for example from report v1, nothing is added."
                : "Off: people press Add tag in the investigation."}
          </small>
        </span>
      </label>
      <Result msg={msg} />
      <div className="dlg-actions" ref={end}>
        <button type="submit" className="btn pri" disabled={busy}>
          Save
        </button>
      </div>
    </form>
  );
}

/** A list of short patterns that one adds to by typing. Several lines can be pasted at once. */
export function Patterns({
  label,
  hint,
  add,
  values,
  ok = false,
  onChange,
}: {
  label: string;
  hint?: string;
  /** What the field for a new one is called. */
  add: string;
  values: string[];
  /** In green: these are let in. */
  ok?: boolean;
  onChange: (values: string[]) => void;
}) {
  const [text, setText] = useState("");
  function more(lines: string) {
    const added = lines
      .split("\n")
      .map((l) => l.trim())
      .filter((l) => l && !values.includes(l));
    if (added.length) onChange([...values, ...new Set(added)]);
    setText("");
  }
  return (
    <div className="pats" role="group" aria-label={label}>
      <b>{label}</b>
      {hint && <span className="hint">{hint}</span>}
      <div className="pats-in">
        {values.map((v) => (
          <span key={v} className={`pat${ok ? " ok" : ""}`}>
            {v}
            <button type="button" aria-label={`Remove ${v}`} title="Remove" onClick={() => onChange(values.filter((x) => x !== v))}>
              <Icon name="x" size={12} />
            </button>
          </span>
        ))}
        <input
          className="mono"
          aria-label={add}
          placeholder="Add, then Enter"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault();
            more(text);
          }}
          onBlur={() => more(text)}
          onPaste={(e) => {
            const pasted = e.clipboardData.getData("text");
            if (!pasted.includes("\n")) return;
            e.preventDefault();
            more(pasted);
          }}
        />
      </div>
    </div>
  );
}

/** Which files of a ticket are ticked for the agent. */
function Rules({
  projectId,
  rules,
  onSaved,
}: {
  projectId: string;
  rules: FileRulesState;
  onSaved: (r: FileRulesState) => void;
}) {
  const [include, setInclude] = useState(rules.include);
  const [exclude, setExclude] = useState(rules.exclude);
  const [formats, setFormats] = useState(rules.log_patterns.join("\n"));
  const [peek, setPeek] = useState(rules.peek);
  const [msg, setMsg] = useState<Said | null>(null);

  useEffect(() => {
    setInclude(rules.include);
    setExclude(rules.exclude);
    setFormats(rules.log_patterns.join("\n"));
    setPeek(rules.peek);
  }, [rules]);

  async function run(action: () => Promise<FileRulesState>, ok: string) {
    setMsg(null);
    try {
      onSaved(await action());
      setMsg({ ok: true, text: ok });
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    }
  }

  const body: FileRules = {
    include,
    exclude,
    log_patterns: formats
      .split("\n")
      .map((l) => l.trim())
      .filter(Boolean),
    peek,
  };
  return (
    <form
      className="card pad rules"
      aria-labelledby="rules-h"
      onSubmit={(e) => {
        e.preventDefault();
        void run(() => adminApi.saveFileRules(projectId, body), "Saved. The next ticket that someone fetches uses these rules.");
      }}
    >
      <div>
        <h2 id="rules-h">
          Which files go to the agent {rules.is_default && <span className="tag old">LUMINA's rules</span>}
        </h2>
        <p className="sub">
          When someone fetches a ticket, LUMINA ticks these files for them. They can still change the ticks.
          Write <code>*.log</code> for a name, <code>FS/</code> for a folder anywhere, or <code>logs/**/*.txt</code> for a path.
        </p>
      </div>
      <div className="rules-in">
        <Patterns label="Tick files named" add="Add a file name to tick" values={include} ok onChange={setInclude} />
        <Patterns
          label="Never tick"
          hint="This wins, also when a file is in the list above."
          add="Add a file name never to tick"
          values={exclude}
          onChange={setExclude}
        />
        <label className="toggle">
          <input type="checkbox" checked={peek} onChange={(e) => setPeek(e.target.checked)} />
          Also tick a file when its first lines look like a log
        </label>
        <details open={rules.log_patterns.length > 0}>
          <summary>Our own log formats</summary>
          <label className="field">
            One pattern on each line
            <textarea
              className="mono"
              rows={3}
              value={formats}
              onChange={(e) => setFormats(e.target.value)}
              placeholder={"^#\\d+ \\[\\w+\\]"}
            />
            <span className="hint">Regular expressions, only for formats that LUMINA doesn't know.</span>
          </label>
        </details>
      </div>
      <Result msg={msg} />
      <div className="dlg-actions">
        <button
          type="button"
          className="btn"
          disabled={rules.is_default}
          onClick={() => void run(() => adminApi.resetFileRules(projectId), "These are LUMINA's own rules again.")}
        >
          Back to LUMINA's rules
        </button>
        <button type="submit" className="btn pri">
          Save
        </button>
      </div>
    </form>
  );
}

/** A project's tickets, and which of their files the agent gets. */
export function Tickets({
  project,
  trackers,
  onSaved,
  onTested,
}: {
  project: AdminProject;
  trackers: Tracker[];
  onSaved: () => void;
  onTested: () => void;
}) {
  const rules = useAsync(() => adminApi.fileRules(project.id), [project.id]);
  const [saved, setSaved] = useState<FileRulesState | null>(null);
  const now = saved ?? rules.data;
  return (
    <>
      {rules.error && <div className="error">{rules.error}</div>}
      <div className="pr-two tickets">
        <div className="tg-left">
          <Connection project={project} trackers={trackers} onSaved={onSaved} onTested={onTested} />
          <TicketTag project={project} onSaved={onSaved} />
        </div>
        {now && <Rules projectId={project.id} rules={now} onSaved={setSaved} />}
      </div>
    </>
  );
}
