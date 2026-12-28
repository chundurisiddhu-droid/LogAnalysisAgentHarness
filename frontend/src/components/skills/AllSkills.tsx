import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { skillsApi, type SkillRow, type SkillsPage } from "../../api";
import { count, inText } from "../../format";
import { useAsync } from "../../useAsync";
import { Icon } from "../Icon";
import { STATUS } from "./words";

/** Turned on or off, at once. */
export function Switch({ on, label, disabled, onFlip }: { on: boolean; label: string; disabled?: boolean; onFlip: () => void }) {
  return (
    <button type="button" role="switch" className="kb-sw" aria-checked={on} aria-label={label} disabled={disabled} onClick={onFlip}>
      <i />
    </button>
  );
}

const waits = (s: SkillRow) => s.status === "waiting" || s.change === "waiting";
const id = (s: SkillRow) => `${s.project_key}/${s.name}`;

/** The skills of all projects, or of one: what waits for approval, and what is turned on. */
export function AllSkills({
  projectKey,
  said,
  checkPath,
  setupPath,
  head,
  tabs,
}: {
  /** For a Project Admin. */
  projectKey?: string;
  /** What was just done on the page someone came from. */
  said?: string;
  checkPath: (s: SkillRow) => string;
  /** Where the skills and instructions of a project are. */
  setupPath: (key: string) => string;
  head: ReactNode;
  tabs?: ReactNode;
}) {
  const loaded = useAsync<SkillsPage>(() => skillsApi.all(projectKey), [projectKey]);
  const [changed, setChanged] = useState<Record<string, boolean>>({});
  const [builder, setBuilder] = useState<boolean | null>(null);
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const page = loaded.data;
  const all = page?.skills ?? [];
  const waiting = all.filter(waits).sort((a, b) => (a.sent_at ?? "").localeCompare(b.sent_at ?? ""));
  const used = all.filter((s) => s.in_use && (!filter || s.project_key === filter));
  const isOn = (s: SkillRow) => changed[id(s)] ?? s.on;
  const built = builder ?? page?.on ?? true;

  async function act(what: () => Promise<unknown>, done: () => void) {
    setBusy(true);
    setError("");
    try {
      await what();
      done();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const flip = (s: SkillRow) =>
    act(
      () => skillsApi.switch(s.project_key, s.name, !isOn(s)),
      () => setChanged({ ...changed, [id(s)]: !isOn(s) }),
    );

  return (
    <>
      <div className="adm-head">
        {head}
        {page?.can_switch && (
          <div className="kb-fsw">
            <div>
              <b>Skill builder</b>
              <small>{built ? "Everyone can build skills in a chat" : "Nobody can build skills in a chat"}</small>
            </div>
            <Switch
              on={built}
              label="People can build skills in a chat"
              disabled={busy}
              onFlip={() => void act(() => skillsApi.switchBuilder(!built), () => setBuilder(!built))}
            />
          </div>
        )}
      </div>
      {tabs}
      {(error || loaded.error) && <div className="error">{error || loaded.error}</div>}
      {said && (
        <div className="sv-said" role="status">
          <Icon name="check" size={16} />
          <span>{said}</span>
        </div>
      )}
      {page && (
        <div className="adm-scroll">
          {waiting.length > 0 && (
            <section className="card kb-w" aria-labelledby="kw">
              <h2 id="kw">{waiting.length === 1 ? "1 skill waits for your approval" : `${waiting.length} skills wait for your approval`}</h2>
              <ul className="home-list">
                {waiting.map((s) => (
                  <li key={id(s)} className="need">
                    <span className="need-dot warn" aria-hidden="true" />
                    <span className="need-t">
                      <b>
                        {s.project_name}: <span className="mono">{s.name}</span>
                      </b>
                      <span>
                        {s.change ? "A change, sent" : "Sent"} by {s.sent_by}, {inText(s.sent_at)}
                        {s.note && `: “${s.note}”`}
                      </span>
                    </span>
                    <Link className="btn" to={checkPath(s)} aria-label={`Check ${s.name} of ${s.project_name}`}>
                      Check it
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <section className="card kb-all" aria-label="Skills in use">
            <div className="kb-ab">
              {!projectKey && (
                <label>
                  Project
                  <select value={filter} onChange={(e) => setFilter(e.target.value)}>
                    <option value="">All projects</option>
                    {page.projects.map((p) => (
                      <option key={p.key} value={p.key}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <span className="muted">
                {count(used.length, "skill")}, {used.filter(isOn).length} turned on
              </span>
              <span className="kb-sp" />
              {(projectKey ?? filter) && (
                <Link className="btn" to={setupPath(projectKey ?? filter)}>
                  Upload or write one
                </Link>
              )}
            </div>
            {used.length ? (
              <table className="kb-t">
                <thead>
                  <tr>
                    <th scope="col" style={{ width: "21%" }}>
                      Skill
                    </th>
                    <th scope="col" style={{ width: "15%" }}>
                      Project
                    </th>
                    <th scope="col" style={{ width: "48%" }}>
                      The agent uses it when
                    </th>
                    <th scope="col" style={{ width: "16%" }}>
                      Turned on
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {used.map((s) => (
                    <tr key={id(s)} className={isOn(s) ? "" : "off"}>
                      <th scope="row">
                        <Link className="kb-name" to={s.chat_id ? checkPath(s) : setupPath(s.project_key)}>
                          {s.name}
                        </Link>
                        <small>{s.chat_id ? `Built in a chat by ${s.started_by}` : "Added by an admin"}</small>
                      </th>
                      <td>{s.project_name}</td>
                      <td>{s.use_when}</td>
                      <td>
                        <span className="kb-swr">
                          <Switch
                            on={isOn(s)}
                            label={`${s.name} of ${s.project_name}`}
                            disabled={busy}
                            onFlip={() => void flip(s)}
                          />
                          {isOn(s) ? "On" : "Off"}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="muted kb-none">{filter || projectKey ? "This project has no skill in use yet." : "No project has a skill in use yet."}</p>
            )}
          </section>
          <Others skills={all.filter((s) => !s.in_use && !waits(s) && (!filter || s.project_key === filter))} checkPath={checkPath} />
        </div>
      )}
    </>
  );
}

/** Not sent yet, rejected, or taken out: nothing to do for an admin, but good to know. */
function Others({ skills, checkPath }: { skills: SkillRow[]; checkPath: (s: SkillRow) => string }) {
  if (!skills.length) return null;
  return (
    <details className="card kb-more">
      <summary>{count(skills.length, "other skill")} from chats, not in use</summary>
      <ul>
        {skills.map((s) => (
          <li key={id(s)}>
            <Link className="kb-name mono" to={checkPath(s)}>
              {s.name}
            </Link>
            <span className="muted">
              {s.project_name}, by {s.started_by}
            </span>
            <span className={`tag ${STATUS[s.status][1]}`}>{STATUS[s.status][0]}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
