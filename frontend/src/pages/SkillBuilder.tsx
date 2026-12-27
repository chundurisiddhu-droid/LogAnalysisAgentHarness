import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { skillsApi, type SkillBuilderHome, type SkillProject, type SkillRow } from "../api";
import { moreOf, STATUS } from "../components/skills/words";
import { count, fmtDay, inText } from "../format";
import { useAsync } from "../useAsync";

export const chatPath = (key: string, id: string) => `/skill-builder/${key}/${id}`;

/** What the chat about this project begins with. */
function saysOf(p: SkillProject | undefined): string {
  if (!p) return "A skill belongs to one project. Only investigations of that project use it.";
  if (p.why_not) return p.why_not;
  if (p.components) return `LUMINA knows ${count(p.components, "component")} of it already. The chat starts with them.`;
  if (p.graph) return `LUMINA has its code graph of ${fmtDay(p.graph.code_date)}. The chat starts with its components.`;
  return "It has no code graph yet. LUMINA can still build a skill from the SWAD.";
}

/** /skill-builder: choose a project and start a chat, and what became of the skills. */
export function SkillBuilder() {
  const { data, error } = useAsync<SkillBuilderHome>(skillsApi.home);
  const [params, setParams] = useSearchParams();
  const key = params.get("project") ?? "";
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState("");
  const project = data?.projects.find((p) => p.key === key);

  async function start(e: FormEvent) {
    e.preventDefault();
    if (!project) return;
    setBusy(true);
    setFailed("");
    try {
      const chat = await skillsApi.start(project.key);
      navigate(chatPath(project.key, chat.id));
    } catch (err) {
      setFailed((err as Error).message);
      setBusy(false);
    }
  }

  const skills = (data?.skills ?? []).filter((s) => !project || s.project_key === project.key);
  const unfinished = (data?.unfinished ?? []).filter((c) => !project || c.project_key === project.key);
  return (
    <div className="page kb-page kb-u">
      <div className="page-head">
        <div>
          <h1>Skill builder</h1>
          <p>
            A skill tells the agent what an expert of your project knows: where to look, and what a good run looks like.
          </p>
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      {data && !data.on && (
        <div className="kb-state off">
          <div>
            <b>The skill builder is turned off</b>
            <p>An admin turned it off. The skills that were built stay as they are.</p>
          </div>
        </div>
      )}
      {data?.on && (
        <form className="ecard kb-pick" aria-label="Choose the project" onSubmit={(e) => void start(e)}>
          <label className="field" htmlFor="kb-pj">
            Which project is the skill for?
          </label>
          <div className="kb-pick-r">
            <select
              id="kb-pj"
              className="fld"
              value={project?.key ?? ""}
              onChange={(e) => setParams(e.target.value ? { project: e.target.value } : {}, { replace: true })}
            >
              <option value="">Choose a project</option>
              {data.projects.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.name}
                </option>
              ))}
            </select>
            <button className="btn-red" disabled={!project || project.why_not !== "" || busy}>
              Start the chat
            </button>
          </div>
          <p className="hint">{saysOf(project)}</p>
          {failed && (
            <div className="error" role="alert">
              {failed}
            </div>
          )}
        </form>
      )}
      {data?.on && (
        <ol className="kb-how" aria-label="How a skill gets to the agent">
          <li>
            <span className="kb-num">1</span>
            <div>
              <b>You build it here</b>
              <p>In a chat, from the code graph and your SWAD. You review every line.</p>
            </div>
          </li>
          <li>
            <span className="kb-num">2</span>
            <div>
              <b>An admin approves it</b>
              <p>Then it is one of the skills of the project. Or the admin rejects it and says why.</p>
            </div>
          </li>
          <li>
            <span className="kb-num">3</span>
            <div>
              <b>The agent uses it</b>
              <p>Only in investigations of this project. The admin can turn it off and on.</p>
            </div>
          </li>
        </ol>
      )}
      {unfinished.length > 0 && (
        <section className="ecard kb-list" aria-labelledby="kb-open">
          <h2 id="kb-open">Your chats without a skill yet</h2>
          <ul className="kb-open">
            {unfinished.map((c) => (
              <li key={c.id}>
                <Link to={chatPath(c.project_key, c.id)}>
                  {c.component ? `${c.project_name}: ${c.component}` : c.project_name}
                </Link>
                <span className="muted">{inText(c.updated_at)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {data && (
        <section className="ecard kb-list" aria-labelledby="kb-l">
          <h2 id="kb-l">{project ? `Skills of ${project.name}` : "Skills of all projects"}</h2>
          {skills.length ? (
            <table className="kb-t">
              <thead>
                <tr>
                  <th scope="col" style={{ width: "21%" }}>
                    Skill
                  </th>
                  <th scope="col" style={{ width: "16%" }}>
                    Project
                  </th>
                  <th scope="col" style={{ width: "39%" }}>
                    The agent uses it when
                  </th>
                  <th scope="col" style={{ width: "24%" }}>
                    Status
                  </th>
                </tr>
              </thead>
              <tbody>
                {skills.map((s) => (
                  <Skill key={`${s.project_key}/${s.name}`} skill={s} />
                ))}
              </tbody>
            </table>
          ) : (
            <p className="muted pad">No skill yet.</p>
          )}
        </section>
      )}
    </div>
  );
}

function Skill({ skill: s }: { skill: SkillRow }) {
  const [text, look] = STATUS[s.status];
  const more = moreOf(s);
  return (
    <tr>
      <th scope="row">
        {s.chat_id ? (
          <Link className="kb-name" to={chatPath(s.project_key, s.chat_id)}>
            {s.name}
          </Link>
        ) : (
          <span className="kb-name">{s.name}</span>
        )}
        <small>{s.chat_id ? `By ${s.started_by}` : "Added by an admin"}</small>
      </th>
      <td>{s.project_name}</td>
      <td>{s.use_when}</td>
      <td>
        <span className={`chip ${look}`}>{text}</span>
        {s.news && <span className="kb-badge">New</span>}
        {more && <small>{more}</small>}
      </td>
    </tr>
  );
}
