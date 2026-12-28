import { useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, skillsApi, type ProjectComponent, type SkillBuilderHome, type SkillProjectPage, type SkillRow } from "../api";
import { Icon } from "../components/Icon";
import { Chips, DropHere, useAdded, useChoose, useDrop } from "../components/skills/files";
import { FilesDrawer } from "../components/skills/FilesDrawer";
import { moreOf, STATUS } from "../components/skills/words";
import { inText, shorten } from "../format";
import { useAsync } from "../useAsync";

export const chatPath = (key: string, id: string) => `/skill-builder/${key}/${id}`;

/** /skill-builder: say which skill you need, with your files. Or see what became of the skills. */
export function SkillBuilder() {
  const home = useAsync<SkillBuilderHome>(skillsApi.home);
  const [params, setParams] = useSearchParams();
  const data = home.data;
  const project = data?.projects.find((p) => p.key === params.get("project"));
  const page = useAsync(async () => (project ? await skillsApi.project(project.key) : undefined), [project?.key]);
  const ready = page.data?.key === project?.key ? page.data : undefined;
  const [files, setFiles] = useState(false);
  const mine = (list: { project_key: string }) => !project || list.project_key === project.key;

  return (
    <>
      <div className="kb-page kb-u">
        <div className="kb-top">
          <h1>
            <label htmlFor="kb-pj">Build a skill for</label>
          </h1>
          <select
            id="kb-pj"
            className="fld"
            value={project?.key ?? ""}
            disabled={!data}
            onChange={(e) => setParams(e.target.value ? { project: e.target.value } : {}, { replace: true })}
          >
            <option value="">Choose a project</option>
            {data?.projects.map((p) => (
              <option key={p.key} value={p.key}>
                {p.name}
              </option>
            ))}
          </select>
          <span className="kb-sp" />
          {ready && (
            <button type="button" className="ebtn kb-fbtn" onClick={() => setFiles(true)}>
              <Icon name="file" size={16} />
              Files of this project
              <span className="kb-n">{ready.documents.length}</span>
            </button>
          )}
        </div>
        {(home.error || page.error) && <div className="error">{home.error ?? page.error}</div>}
        {data && !data.on && (
          <div className="kb-state">
            <b>The skill builder is turned off</b>
            <p>An admin turned it off. The skills that were built stay as they are.</p>
          </div>
        )}
        {data && !project && (
          <>
            <p className="kb-then">
              A skill tells the agent what an expert of your project knows. It belongs to one project, and only
              investigations of that project use it.
            </p>
            <Unfinished chats={data.unfinished} />
            <List title="Skills of all projects" skills={data.skills} />
          </>
        )}
        {data && project && ready && (
          <Start
            key={project.key}
            page={ready}
            skills={data.skills.filter(mine)}
            unfinished={<Unfinished chats={data.unfinished.filter(mine)} />}
            dropping={!files}
          />
        )}
      </div>
      {files && project && ready && (
        <FilesDrawer
          projectKey={project.key}
          projectName={project.name}
          graph={ready.graph}
          mayAdd={!project.why_not}
          onClose={() => {
            setFiles(false);
            page.reload();
          }}
        />
      )}
    </>
  );
}

function Start({
  page,
  skills,
  unfinished,
  dropping,
}: {
  page: SkillProjectPage;
  skills: SkillRow[];
  unfinished: ReactNode;
  /** Files can be dropped here, and not into the list of files. */
  dropping: boolean;
}) {
  const navigate = useNavigate();
  const models = useAsync(api.models);
  const files = useAdded(page.key);
  const [text, setText] = useState("");
  const [component, setComponent] = useState("");
  const [model, setModel] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  const { input, choose } = useChoose(files.add);
  const over = useDrop(dropping && !page.why_not ? files.add : null);

  async function build() {
    setBusy(true);
    setFailed("");
    try {
      const chat = await skillsApi.start(page.key, {
        text,
        documents: files.ids,
        model_id: model || null,
        component: text.includes(component) ? component : "",
      });
      navigate(chatPath(page.key, chat.id));
    } catch (e) {
      setFailed((e as Error).message);
      setBusy(false);
    }
  }

  if (page.why_not)
    return (
      <>
        <div className="kb-state">
          <b>No skills can be built here now</b>
          <p>{page.why_not}</p>
        </div>
        <List title={`Skills of ${page.name}`} skills={skills} />
      </>
    );
  return (
    <>
      <section className="kb-box big" aria-label="What to build">
        <textarea
          ref={box}
          aria-label="Which skill do you need?"
          rows={2}
          value={text}
          autoFocus
          placeholder="Which skill do you need? For example: create the detection skill"
          onChange={(e) => setText(e.target.value)}
        />
        <Chips added={files.added} onRemove={files.remove} />
        <div className="kb-row">
          <button type="button" className="ebtn sm" onClick={choose}>
            <Icon name="plus" size={16} />
            Add files
          </button>
          <span className="muted">
            {page.documents.length ? "The files of this project are used too." : "Several at once: SWAD, interfaces, diagrams."}
          </span>
          <span className="kb-sp" />
          <label className="kb-mod">
            Model
            <select value={model} onChange={(e) => setModel(e.target.value)}>
              <option value="">{page.model?.name} (default)</option>
              {models.data
                ?.filter((m) => m.id !== page.model?.id)
                .map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
            </select>
          </label>
          <button type="button" className="btn-red" disabled={!text.trim() || busy || files.sending} onClick={() => void build()}>
            Build the skill
          </button>
        </div>
        {input}
      </section>
      {failed && (
        <div className="error" role="alert">
          {failed}
        </div>
      )}
      <p className="kb-then">
        You review every line. Then an admin approves the skill, and the agent uses it in investigations of {page.name}.
      </p>
      {unfinished}
      {!page.graph && (
        <section className="ecard kb-first">
          <b>No code graph yet</b>
          <p>
            LUMINA can still build a skill from your files. It then can't name log messages or places in the code. An admin
            adds the code graph.
          </p>
        </section>
      )}
      <Components
        page={page}
        skills={skills}
        onBuild={(name) => {
          setText(`Create the skill for ${name}.`);
          setComponent(name);
          box.current?.focus();
        }}
      />
      {over && <DropHere />}
    </>
  );
}

/** The components of the project and the skills there are, in one list. */
function Components({ page, skills, onBuild }: { page: SkillProjectPage; skills: SkillRow[]; onBuild: (name: string) => void }) {
  const [find, setFind] = useState("");
  const rows = useMemo(() => {
    const read = page.components.some((c) => c.chapters.length);
    const note = (c: ProjectComponent) =>
      read && !c.chapters.length ? "Only in the code" : c.folders.length || !page.graph ? "" : "Only in the documents";
    const built = new Set(page.components.map((c) => c.skill));
    return [
      ...page.components.map((c) => ({
        name: c.name,
        also: c.also,
        note: note(c),
        tags: c.tags,
        skill: skills.find((s) => s.name === c.skill),
      })),
      // Skills about something else, or that an admin uploaded.
      ...skills.filter((s) => !built.has(s.name)).map((s) => ({ name: s.name, also: [], note: "", tags: [], skill: s })),
    ];
  }, [page, skills]);
  if (!rows.length) return null;
  const wanted = find.trim().toLowerCase();
  const shown = rows.filter((r) => [r.name, r.skill?.name ?? "", ...r.also, ...r.tags].some((t) => t.toLowerCase().includes(wanted)));
  return (
    <section className="ecard kb-comps" aria-labelledby="kb-c">
      <div className="kb-lh">
        <h2 id="kb-c">{page.components.length ? "Or start from a component" : `Skills of ${page.name}`}</h2>
        {page.components.length > 0 && (
          <span className="muted">
            {page.components.length}, from the code graph{page.documents.length > 0 && " and the documents"}
          </span>
        )}
        <span className="kb-sp" />
        <input
          className="fld"
          type="search"
          aria-label="Find a component"
          placeholder="Find a component"
          value={find}
          onChange={(e) => setFind(e.target.value)}
        />
      </div>
      <div className="kb-lscroll">
        <table className="kb-lt1">
          <thead>
            <tr>
              <th scope="col">Component</th>
              <th scope="col">Log tags</th>
              <th scope="col">Skill</th>
              <th scope="col">
                <span className="sr">What to do</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.name}>
                <th scope="row">
                  {r.name}
                  {r.note && <small>{r.note}</small>}
                </th>
                <td className="mono">{r.tags.join(", ") || "–"}</td>
                <td>{r.skill ? <Status skill={r.skill} /> : <span className="muted">None yet</span>}</td>
                <td>
                  {!r.skill ? (
                    <button type="button" className="kb-lk" aria-label={`Build a skill for ${r.name}`} onClick={() => onBuild(r.name)}>
                      Build a skill
                    </button>
                  ) : (
                    <Open skill={r.skill} />
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!shown.length && <p className="muted pad">No component is called that. You can still write it in the box above.</p>}
      </div>
    </section>
  );
}

function Status({ skill: s }: { skill: SkillRow }) {
  const [text, look] = STATUS[s.status];
  const more = moreOf(s);
  return (
    <>
      <span className={`chip ${look}`}>{text}</span>
      {s.news && <span className="kb-badge">New</span>}
      {more && <small>{more}</small>}
    </>
  );
}

function Open({ skill: s }: { skill: SkillRow }) {
  if (!s.chat_id) return <span className="muted">Added by an admin</span>;
  return (
    <Link className="kb-lk" to={chatPath(s.project_key, s.chat_id)} aria-label={`Open ${s.name} of ${s.project_name}`}>
      Open
    </Link>
  );
}

function List({ title, skills }: { title: string; skills: SkillRow[] }) {
  return (
    <section className="ecard kb-comps short" aria-labelledby="kb-l">
      <div className="kb-lh">
        <h2 id="kb-l">{title}</h2>
      </div>
      {skills.length ? (
        <table className="kb-lt1">
          <thead>
            <tr>
              <th scope="col">Skill</th>
              <th scope="col">Project</th>
              <th scope="col">Status</th>
              <th scope="col">
                <span className="sr">What to do</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {skills.map((s) => (
              <tr key={`${s.project_key}/${s.name}`}>
                <th scope="row" title={s.use_when}>
                  {s.name}
                </th>
                <td>{s.project_name}</td>
                <td>
                  <Status skill={s} />
                </td>
                <td>
                  <Open skill={s} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="muted pad">No skill yet.</p>
      )}
    </section>
  );
}

function Unfinished({ chats }: { chats: SkillBuilderHome["unfinished"] }) {
  if (!chats.length) return null;
  return (
    <section className="ecard kb-comps short" aria-labelledby="kb-u">
      <div className="kb-lh">
        <h2 id="kb-u">Your chats without a skill yet</h2>
      </div>
      <ul className="kb-open">
        {chats.map((c) => (
          <li key={c.id}>
            <Link to={chatPath(c.project_key, c.id)}>{c.asked ? shorten(c.asked, 90) : "A chat"}</Link>
            <span className="muted">
              {c.project_name}, {c.working ? "LUMINA works on it" : inText(c.updated_at)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
