import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { adminApi, api, skillsApi, type SkillNumbers, type SkillSum } from "../../api";
import { count, fmtCount } from "../../format";
import { useAsync } from "../../useAsync";
import { costOf } from "./Usage";
import { STATUS } from "./words";

const DAYS: Record<string, string> = { "7": "Last 7 days", "30": "Last 30 days", "365": "Last 12 months" };

/** What the skill builder costs, for a LUMINA Admin, and the model that each project starts with. */
export function SkillCost() {
  const [search, setSearch] = useSearchParams();
  const days = search.get("days") ?? "30";
  const project = search.get("project") ?? "";
  const loaded = useAsync(() => skillsApi.numbers(days, project), [days, project]);
  const projects = useAsync(adminApi.projects);
  const [error, setError] = useState("");
  const page = loaded.data;

  const set = (name: string, value: string) => {
    const next = new URLSearchParams(search);
    if (value) next.set(name, value);
    else next.delete(name);
    setSearch(next, { replace: true });
  };
  async function choose(key: string, model: string) {
    setError("");
    try {
      await skillsApi.startModel(key, model || null);
    } catch (e) {
      setError((e as Error).message);
    }
    loaded.reload();
  }

  return (
    <>
      <div className="kb-filt">
        <label>
          Time
          <select value={days} onChange={(e) => set("days", e.target.value)}>
            {Object.entries(DAYS).map(([value, name]) => (
              <option key={value} value={value}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Project
          <select value={project} onChange={(e) => set("project", e.target.value)}>
            <option value="">All projects</option>
            {projects.data
              ?.filter((p) => p.status !== "deleted")
              .map((p) => (
                <option key={p.key} value={p.key}>
                  {p.name}
                </option>
              ))}
          </select>
        </label>
        <span className="muted">Only the skill builder, without the investigations.</span>
      </div>
      {(error || loaded.error) && <div className="error">{error || loaded.error}</div>}
      {page && (
        <div className="adm-scroll">
          <Tiles page={page} />
          <Projects page={page} onChoose={choose} />
          <Models page={page} />
          <Skills page={page} />
          <p className="muted kb-note">
            The cost is what your LLM proxy reports, as in investigations.
            {page.total.cost_missing && " *: the proxy didn't report the cost of some calls."}
          </p>
        </div>
      )}
    </>
  );
}

function Tiles({ page: { total: t, skills } }: { page: SkillNumbers }) {
  const tiles = [
    ["Cost", costOf(t), count(skills.length, "skill")],
    ["Model calls", fmtCount(t.calls), ""],
    ["Tokens in", fmtCount(t.input_tokens), `${fmtCount(t.cached_tokens)} from the cache`],
    ["Tokens out", fmtCount(t.output_tokens), ""],
  ];
  return (
    <div className="kb-tiles">
      {tiles.map(([name, value, more]) => (
        <div key={name} className="card">
          <span>{name}</span>
          <b>{value}</b>
          {more && <small>{more}</small>}
        </div>
      ))}
    </div>
  );
}

const HEAD = (
  <>
    <th scope="col">Calls</th>
    <th scope="col">Tokens in</th>
    <th scope="col">Tokens out</th>
    <th scope="col">Cost</th>
  </>
);
const cells = (s: SkillSum) => (
  <>
    <td>{fmtCount(s.calls)}</td>
    <td>{fmtCount(s.input_tokens)}</td>
    <td>{fmtCount(s.output_tokens)}</td>
    <td>
      <b>{costOf(s)}</b>
    </td>
  </>
);

function Projects({ page, onChoose }: { page: SkillNumbers; onChoose: (key: string, model: string) => Promise<void> }) {
  const models = useAsync(api.models);
  const known = models.data ?? [];
  return (
    <section className="card kb-cost by-project" aria-labelledby="kc-p">
      <div className="kb-cost-h">
        <h2 id="kc-p">Projects, and the model each one starts with</h2>
        <span className="muted">People can choose another model for a skill.</span>
      </div>
      <table>
        <thead>
          <tr>
            <th scope="col">Project</th>
            <th scope="col">Model for new skills</th>
            <th scope="col">Skills</th>
            {HEAD}
          </tr>
        </thead>
        <tbody>
          {page.projects.map((p) => {
            const chosen = p.skill_model;
            // Turned off since: new skills start with the default until an admin turns it on again.
            const off = chosen && models.data && !known.some((m) => m.id === chosen.id) ? chosen : null;
            return (
              <tr key={p.key}>
                <th scope="row">{p.name}</th>
                <td>
                  <select
                    aria-label={`Model for new skills of ${p.name}`}
                    value={chosen?.id ?? ""}
                    onChange={(e) => void onChoose(p.key, e.target.value)}
                  >
                    <option value="">Project default ({p.default_model?.name ?? "none yet"})</option>
                    {off && <option value={off.id}>{off.name} (turned off)</option>}
                    {known.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name}
                      </option>
                    ))}
                  </select>
                </td>
                <td>{fmtCount(p.skills)}</td>
                {cells(p)}
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}

function Models({ page }: { page: SkillNumbers }) {
  return (
    <section className="card kb-cost by-model" aria-labelledby="kc-m">
      <div className="kb-cost-h">
        <h2 id="kc-m">Models</h2>
      </div>
      {page.models.length ? (
        <table>
          <thead>
            <tr>
              <th scope="col">Model</th>
              <th scope="col">Skills</th>
              {HEAD}
            </tr>
          </thead>
          <tbody>
            {page.models.map((m) => (
              <tr key={m.model_name}>
                <th scope="row">{m.model_name}</th>
                <td>{fmtCount(m.skills)}</td>
                {cells(m)}
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="muted kb-none">No model was called in this time.</p>
      )}
    </section>
  );
}

const statusText = (status: SkillNumbers["skills"][number]["status"]) =>
  status === "none" ? "No skill yet" : status === "thrown_away" ? "Thrown away" : STATUS[status][0];

function Skills({ page }: { page: SkillNumbers }) {
  if (!page.skills.length) return null;
  return (
    <section className="card kb-cost by-skill" aria-labelledby="kc-s">
      <div className="kb-cost-h">
        <h2 id="kc-s">Skills</h2>
        <span className="muted">Also the ones that were not sent or were thrown away.</span>
      </div>
      <table>
        <thead>
          <tr>
            <th scope="col">Skill</th>
            <th scope="col">Project</th>
            <th scope="col">Model</th>
            {HEAD}
          </tr>
        </thead>
        <tbody>
          {page.skills.map((s, i) => (
            <tr key={i}>
              <th scope="row">
                {s.name ? <span className="mono">{s.name}</span> : "A chat"}
                <small>
                  {statusText(s.status)}, by {s.started_by}
                </small>
              </th>
              <td>{s.project_name}</td>
              <td>{s.models.join(", ")}</td>
              {cells(s)}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
