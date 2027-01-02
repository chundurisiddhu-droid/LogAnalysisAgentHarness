import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { setupApi, skillsApi, type SkillCheck as Check } from "../../api";
import { count, inText } from "../../format";
import { useAsync } from "../../useAsync";
import { Dialog } from "../Dialog";
import { Icon } from "../Icon";
import { Inline } from "../Md";
import { Switch } from "./AllSkills";
import { EditText } from "./EditText";
import { HowToShow, SkillDoc } from "./SkillDoc";
import { STATUS } from "./words";

type Ask = "approve" | "reject" | "edit" | "try" | { use: number } | null;

/** One skill from a chat, for an admin: what it says and why, what to look at twice, and the
 * decision. */
export function SkillCheck({
  projectKey,
  name,
  back,
  onDecided,
}: {
  projectKey: string;
  name: string;
  back: string;
  /** Approved or rejected: the list says so. */
  onDecided: (said: string) => void;
}) {
  const loaded = useAsync(() => skillsApi.check(projectKey, name), [projectKey, name]);
  const [now, setNow] = useState<Check | null>(null);
  const [raw, setRaw] = useState(false);
  const [ask, setAsk] = useState<Ask>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [on, setOn] = useState<boolean | null>(null);
  const page = now ?? loaded.data;
  if (!page)
    return (
      <>
        <div className="adm-head">
          <div>
            <Link className="back" to={back}>
              <Icon name="back" size={15} />
              All skills
            </Link>
            <h1 className="mono">{name}</h1>
          </div>
        </div>
        {loaded.error ? (
          <div className="error" role="alert">
            {loaded.error}
          </div>
        ) : (
          <p className="muted" role="status">
            Opening the skill…
          </p>
        )}
      </>
    );

  const { row, skill } = page;
  const waits = skill.status === "waiting";
  const change = row.in_use && skill.number !== page.in_use;
  const isOn = on ?? row.on;
  const [status, look] = STATUS[change ? row.change || "draft" : row.in_use ? (isOn ? "approved" : "off") : row.status];

  async function act(what: () => Promise<unknown>, done?: () => void) {
    setBusy(true);
    setError("");
    try {
      await what();
      done?.();
    } catch (e) {
      setError((e as Error).message);
      setAsk(null);
      loaded.reload();
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="adm-head">
        <div>
          <Link className="back" to={back}>
            <Icon name="back" size={15} />
            All skills
          </Link>
          <div className="pr-title">
            <h1 className="mono">{name}</h1>
            <span className="kb-for">{row.project_name}</span>
            <span className={`tag ${look}`}>{change ? `Change: ${status.toLowerCase()}` : status}</span>
          </div>
        </div>
        <div className="head-acts">
          {waits && (
            <>
              <button type="button" className="btn" disabled={busy} onClick={() => setAsk("reject")}>
                Reject
              </button>
              <button type="button" className="btn" disabled={busy} onClick={() => setAsk("edit")}>
                Edit the text
              </button>
              <button type="button" className="btn pri" disabled={busy} onClick={() => setAsk("approve")}>
                <Icon name="check" size={16} />
                {change ? "Approve the change" : "Approve"}
              </button>
            </>
          )}
          {row.in_use && !waits && (
            <span className="kb-swr">
              <Switch
                on={isOn}
                label={`Turn ${name} on or off`}
                disabled={busy}
                onFlip={() => void act(() => skillsApi.switch(projectKey, name, !isOn), () => setOn(!isOn))}
              />
              {isOn ? "Turned on" : "Turned off"}
            </span>
          )}
        </div>
      </div>
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      <div className="kb-ck">
        <section className="card kb-skill" aria-label="The skill">
          <div className="kb-sh">
            <p>
              {change
                ? `Version ${skill.number}. Marked: what is different from version ${page.in_use}, which is in use.`
                : "Click a source to see what it says."}
            </p>
            <HowToShow raw={raw} onRaw={setRaw} />
          </div>
          <SkillDoc skill={skill} raw={raw} projectKey={projectKey} documents={page.documents} />
        </section>
        <section className="card kb-about" aria-label="About this skill">
          <About page={page} onUse={(use) => setAsk({ use })} />
          <h2>Worth a second look</h2>
          <Looks look={page.look} />
          <p className="kb-rest">Everything else comes from the code or from a document. Click a source to check it.</p>
          <h2>Does it help?</h2>
          <p className="kb-rest">
            Run a finished investigation of {row.project_name} again with this skill, and compare the two reports.
          </p>
          <div>
            <button type="button" className="btn" onClick={() => setAsk("try")}>
              Try it first
            </button>
          </div>
        </section>
      </div>
      {ask === "approve" && (
        <Approve
          page={page}
          change={change}
          busy={busy}
          onClose={() => setAsk(null)}
          onApprove={(turnOn) =>
            void act(
              () => skillsApi.approve(projectKey, name, skill, turnOn),
              () =>
                onDecided(
                  change
                    ? `You approved the change of ${name}. ${row.project_name} uses version ${skill.number} now.`
                    : `You approved ${name}. It is one of the skills of ${row.project_name} now, turned ${turnOn ? "on" : "off"}.`,
                ),
            )
          }
        />
      )}
      {ask === "reject" && (
        <Reject
          by={skill.sent_by}
          change={change}
          busy={busy}
          onClose={() => setAsk(null)}
          onReject={(reason) =>
            void act(
              () => skillsApi.reject(projectKey, name, skill, reason),
              () => onDecided(`You rejected ${change ? "the change of " : ""}${name}. ${skill.sent_by} sees why in the chat.`),
            )
          }
        />
      )}
      {ask === "edit" && (
        <EditText
          skill={skill}
          admin
          onClose={() => setAsk(null)}
          onSave={async (useWhen, text) => {
            setNow(await skillsApi.editWaiting(projectKey, name, skill, useWhen, text));
            setAsk(null);
          }}
        />
      )}
      {ask === "try" && <TryIt projectKey={projectKey} name={name} onClose={() => setAsk(null)} />}
      {ask && typeof ask === "object" && (
        <Dialog title={`Use version ${ask.use} again?`} onClose={() => setAsk(null)}>
          <p className="dlg-p">
            The agent gets version {ask.use} instead of version {page.in_use ?? "none"} from the next answer on. The other
            versions stay here.
          </p>
          <div className="dlg-actions">
            <button type="button" className="btn" onClick={() => setAsk(null)}>
              Cancel
            </button>
            <button
              type="button"
              className="btn pri"
              disabled={busy}
              onClick={() =>
                void act(async () => {
                  setNow(await skillsApi.useVersion(projectKey, name, ask.use));
                  setOn(null);
                  setAsk(null);
                })
              }
            >
              Use version {ask.use}
            </button>
          </div>
        </Dialog>
      )}
    </>
  );
}

const SOURCE: Record<string, string> = { code: "the code graph", person: "what people said" };

function About({ page, onUse }: { page: Check; onUse: (number: number) => void }) {
  const { row, skill } = page;
  const earlier = page.versions.filter((v) => v.status === "approved" && v.number !== page.in_use);
  const items: [string, ReactNode][] = [];
  if (page.in_use)
    items.push([
      "In use",
      <>
        Version {page.in_use}
        {earlier.map((v) => (
          <button key={v.number} type="button" className="lk" onClick={() => onUse(v.number)}>
            Use version {v.number} again
          </button>
        ))}
      </>,
    ]);
  else if (row.status === "gone")
    items.push([
      "In use",
      <>
        No, an admin took it out
        {earlier.map((v) => (
          <button key={v.number} type="button" className="lk" onClick={() => onUse(v.number)}>
            Use version {v.number} again
          </button>
        ))}
      </>,
    ]);
  if (row.chat_id)
    items.push([
      "Built by",
      <>
        {row.started_by}, in a chat{" "}
        <Link className="lk" to={`/skill-builder/${row.project_key}/${row.chat_id}`}>
          Read the chat
        </Link>
      </>,
    ]);
  if (skill.sent_by) items.push(["Sent by", `${skill.sent_by}, ${inText(skill.sent_at)}`]);
  items.push(["For", `Only ${row.project_name}${page.component ? `, component ${page.component}` : ""}`]);
  const from = page.sources.map((s) => SOURCE[s] ?? s).join(", ");
  if (from) items.push(["From", from]);
  if (skill.note) items.push([`${skill.sent_by} says`, `“${skill.note}”`]);
  if (skill.status === "rejected") items.push([`${skill.decided_by} rejected it`, `“${skill.reason}”`]);
  if (skill.status === "approved") items.push(["Approved by", `${skill.decided_by}, ${inText(skill.decided_at)}`]);
  return (
    <dl>
      {items.map(([k, v], i) => (
        <div key={i}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** What the sources can't show by themselves (services/project_skills.py). */
export function lookText(x: Check["look"][number]): [string, string] {
  const who = x.names.join(" and ");
  switch (x.kind) {
    case "person":
      return [`“${x.text}”`, `Only ${who} said it. Neither the code nor a document has it.`];
    case "more_person":
      return [`${count(x.count, "more line")} from people only`, "Their sources are green."];
    case "answer":
      return [`${who} answered: ${x.text}`, x.detail];
    case "gone":
      return ["A line is gone", `“${x.text}”`];
    case "by_hand":
      return [
        "An admin changed the text in use by hand",
        "This version may not have that change. Compare them before you approve it.",
      ];
    case "unknown":
      return [
        `${count(x.count, "name")} that LUMINA can't find`,
        `Not in the code graph, not in a document: ${x.names.join(", ")}. Check the spelling.`,
      ];
    case "not_compared":
      return [
        "LUMINA couldn't look up the names",
        "So it doesn't say which ones are neither in the code graph nor in a document. The server log has the reason.",
      ];
    case "no_graph":
      return ["Written without a code graph", "So nothing in it was compared with the code."];
    case "no_document":
      return ["Written without the SWAD", "It says what the code and people say."];
    default:
      return [x.text, x.detail];
  }
}

function Looks({ look }: { look: Check["look"] }) {
  if (!look.length) return <p className="kb-rest">Nothing stands out.</p>;
  return (
    <ul className="kb-look">
      {look.map((x, i) => {
        const [title, text] = lookText(x);
        return (
          <li key={i}>
            <b>
              <Inline text={title} />
            </b>
            <span>{text}</span>
          </li>
        );
      })}
    </ul>
  );
}

function Approve({
  page,
  change,
  busy,
  onApprove,
  onClose,
}: {
  page: Check;
  change: boolean;
  busy: boolean;
  onApprove: (on: boolean) => void;
  onClose: () => void;
}) {
  const [on, setOn] = useState(true);
  const { row, skill } = page;
  return (
    <Dialog title={change ? `Approve the change of ${row.name}?` : `Approve the skill ${row.name}?`} onClose={onClose}>
      <p className="dlg-p">
        {change
          ? `Version ${skill.number} replaces version ${page.in_use}. You can go back to it at any time.`
          : `It becomes one of the skills of ${row.project_name}, and only investigations of ${row.project_name} use it.`}{" "}
        An answer that LUMINA works on now finishes with what it started with. {skill.sent_by} sees that you approved it.
      </p>
      {!change && (
        <label className="kb-ch1">
          <input type="checkbox" checked={on} onChange={(e) => setOn(e.target.checked)} />
          <span>
            <b>Turn it on now</b>
            <small>You can turn it off and on at any time, in All skills.</small>
          </span>
        </label>
      )}
      <div className="dlg-actions">
        <button type="button" className="btn" onClick={onClose}>
          Not yet
        </button>
        <button type="button" className="btn pri" disabled={busy} onClick={() => onApprove(on)}>
          {change ? "Approve the change" : "Approve"}
        </button>
      </div>
    </Dialog>
  );
}

function Reject({
  by,
  change,
  busy,
  onReject,
  onClose,
}: {
  by: string;
  change: boolean;
  busy: boolean;
  onReject: (reason: string) => void;
  onClose: () => void;
}) {
  const [reason, setReason] = useState("");
  return (
    <Dialog title={change ? "Reject the change?" : "Reject the skill?"} onClose={onClose}>
      <label className="field">
        Why? What should {by} change?
        <textarea rows={4} value={reason} onChange={(e) => setReason(e.target.value)} />
        <span className="hint">
          {by} sees this in the chat, and can change the skill and send it again.
          {change && " The version in use stays."}
        </span>
      </label>
      <div className="dlg-actions">
        <button type="button" className="btn" onClick={onClose}>
          Cancel
        </button>
        <button type="button" className="btn pri" disabled={busy || !reason.trim()} onClick={() => onReject(reason)}>
          Reject
        </button>
      </div>
    </Dialog>
  );
}

/** A copy of an investigation runs with this skill, before anyone gets it. */
function TryIt({ projectKey, name, onClose }: { projectKey: string; name: string; onClose: () => void }) {
  const [q, setQ] = useState("");
  const found = useAsync(() => setupApi.candidates(projectKey, q), [projectKey, q]);
  const [pick, setPick] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [started, setStarted] = useState("");
  async function start() {
    setBusy(true);
    setError("");
    try {
      setStarted((await skillsApi.tryIt(projectKey, name, pick)).id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (started)
    return (
      <Dialog title="The test run has started" onClose={onClose}>
        <p className="dlg-p">
          LUMINA works on a copy of the investigation, with {name}. It isn't in the lists or the numbers. When it is done,
          compare its report with the one of the original.
        </p>
        <div className="dlg-actions">
          <button type="button" className="btn" onClick={onClose}>
            Close
          </button>
          <Link className="btn pri" to={`/investigations/${started}`}>
            Open the test run
          </Link>
        </div>
      </Dialog>
    );
  return (
    <Dialog title={`Try ${name} on a past investigation`} onClose={onClose}>
      <p className="dlg-p">LUMINA runs a copy of it with the skills of the project and with this one, as it is now.</p>
      <label className="field">
        Find an investigation
        <input value={q} placeholder="Ticket, title, root cause…" onChange={(e) => setQ(e.target.value)} />
      </label>
      <ul className="as-cands kb-cands" aria-label="Investigations">
        {(found.data ?? []).map((c) => (
          <li key={c.id}>
            <label className={`as-cand${pick === c.id ? " on" : ""}`}>
              <input type="radio" name="cand" checked={pick === c.id} onChange={() => setPick(c.id)} />
              <span className="mono">{c.ticket_key ?? "local"}</span>
              <span className="as-cand-t" title={c.title}>
                {c.title}
              </span>
            </label>
          </li>
        ))}
        {found.data?.length === 0 && <li className="muted">This project has no investigation that fits.</li>}
      </ul>
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      <div className="dlg-actions">
        <button type="button" className="btn" onClick={onClose}>
          Cancel
        </button>
        <button type="button" className="btn pri" disabled={!pick || busy} onClick={() => void start()}>
          Start the test run
        </button>
      </div>
    </Dialog>
  );
}
