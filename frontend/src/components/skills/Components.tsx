import { useEffect, useState } from "react";
import { skillsApi, type ComponentDetails, type ProjectComponent, type SkillChat } from "../../api";
import { count } from "../../format";
import { useAsync } from "../../useAsync";
import { Icon } from "../Icon";
import { STATUS } from "./words";

/** The parts of the project's software, by the names that people use. */
export function Components({
  chat,
  onCreate,
  onChanged,
}: {
  chat: SkillChat;
  /** Asks LUMINA for the skill, when this chat has none yet. */
  onCreate?: (name: string) => void;
  onChanged: () => void;
}) {
  const [open, setOpen] = useState<string | null>(null); // the id, or "new"
  const listed = chat.components;
  const one = listed.find((c) => c.id === open);
  if (one || open === "new")
    return (
      <Component
        key={open}
        chat={chat}
        component={one ?? null}
        onCreate={onCreate}
        onBack={() => setOpen(null)}
        onChanged={onChanged}
      />
    );
  const working = chat.status === "working";
  if (!listed.length)
    return (
      <div className="kb-wait">
        {working && <i className="kb-dot" />}
        <b>{working ? "LUMINA looks for the components" : "No components yet"}</b>
        <p>{working ? `The components of ${chat.project_name} appear here.` : "They come from the code graph, or from the SWAD."}</p>
        {!working && !chat.why_not && (
          <button type="button" className="ebtn sm" onClick={() => setOpen("new")}>
            <Icon name="plus" size={16} />
            Add one
          </button>
        )}
      </div>
    );
  const undecided = listed.filter((c) => !c.decided).length;
  return (
    <div className="kb-comp">
      <div className="kb-ch">
        <p>
          {count(listed.length, "component")} of {chat.project_name}
          {undecided > 0 && `, ${undecided} to decide`}. Click one to correct it.
        </p>
        <button type="button" className="ebtn sm" onClick={() => setOpen("new")}>
          <Icon name="plus" size={16} />
          Add one
        </button>
      </div>
      <div className="kb-scroll">
        <table className="kb-t">
          <thead>
            <tr>
              <th scope="col" style={{ width: "27%" }}>
                Component
              </th>
              <th scope="col" style={{ width: "30%" }}>
                Code and log tags
              </th>
              <th scope="col" style={{ width: "18%" }}>
                Found in
              </th>
              <th scope="col" style={{ width: "25%" }}>
                Skill
              </th>
            </tr>
          </thead>
          <tbody>
            {listed.map((c) => (
              <tr key={c.id} className={c.decided ? "" : "ask"} onClick={() => setOpen(c.id)}>
                <th scope="row">
                  <button type="button" className="kb-name">
                    {c.name}
                  </button>
                  {c.also.length > 0 && <small>{c.also.join(", ")}</small>}
                </th>
                <td>
                  {c.folders.map((f) => (
                    <span key={f} className="mono kb-dir">
                      {f}
                    </span>
                  ))}
                  {c.tags.length > 0 && <small className="mono">{c.tags.join(", ")}</small>}
                  {!c.folders.length && !c.tags.length && <span className="muted">No code in the graph</span>}
                </td>
                <td>
                  <span className="kb-from">
                    {c.folders.length > 0 && <span className="kb-s">Code</span>}
                    {c.chapters.map((x) => (
                      <span key={x.ref} className="kb-s s">
                        {x.label}
                      </span>
                    ))}
                    {!c.folders.length && !c.chapters.length && <span className="muted">{c.changed_by}</span>}
                  </span>
                </td>
                <td>
                  <SkillOf component={c} onCreate={onCreate} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function SkillOf({ component: c, onCreate }: { component: ProjectComponent; onCreate?: (name: string) => void }) {
  if (c.skill && c.skill_status) {
    const [text, look] = STATUS[c.skill_status];
    return (
      <>
        <span className={`chip ${look}`}>{text}</span>
        <small className="mono">{c.skill}</small>
      </>
    );
  }
  if (!c.decided) return <span className="chip warn">To decide</span>;
  if (!onCreate) return <span className="muted">None yet</span>;
  return (
    <button
      type="button"
      className="elk"
      aria-label={`Create the skill for ${c.name}`}
      onClick={(e) => {
        e.stopPropagation();
        onCreate(c.name);
      }}
    >
      Create
    </button>
  );
}

const listOf = (text: string) => text.split(",").map((t) => t.trim()).filter(Boolean);

function Component({
  chat,
  component: c,
  onCreate,
  onBack,
  onChanged,
}: {
  chat: SkillChat;
  component: ProjectComponent | null;
  onCreate?: (name: string) => void;
  onBack: () => void;
  onChanged: () => void;
}) {
  const saved = { name: c?.name ?? "", also: c?.also.join(", ") ?? "", folders: c?.folders.join(", ") ?? "", tags: c?.tags.join(", ") ?? "" };
  const [now, setNow] = useState(saved);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState(false);
  const changed = (Object.keys(saved) as (keyof typeof saved)[]).filter((k) => saved[k] !== now[k]);
  const key = chat.project_key;
  const details = useAsync<ComponentDetails | null>(
    () => (c ? skillsApi.component(key, c.id) : Promise.resolve(null)),
    [key, c?.id, saved.folders, saved.tags],
  );
  // LUMINA can change it while someone looks at it.
  const stored = JSON.stringify(saved);
  useEffect(() => setNow(JSON.parse(stored) as typeof saved), [stored]);

  async function act(what: () => Promise<unknown>, after?: () => void) {
    setBusy(true);
    setError("");
    try {
      await what();
      onChanged();
      after?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const save = () => {
    const values: Record<string, string | string[]> = {};
    for (const k of c ? changed : (["name", "also", "folders", "tags"] as const)) values[k] = k === "name" ? now.name : listOf(now[k]);
    return act(() => skillsApi.putComponent(key, c?.id ?? null, values), c ? undefined : onBack);
  };
  const field = (k: keyof typeof saved, label: string, hint: string, mono = false) => (
    <label className="field">
      {label}
      <input className={mono ? "mono" : ""} value={now[k]} onChange={(e) => setNow({ ...now, [k]: e.target.value })} />
      <span className="hint">{hint}</span>
    </label>
  );
  const d = details.data;
  return (
    <div className="kb-one">
      <button type="button" className="elk kb-back" onClick={onBack}>
        <Icon name="back" size={15} />
        All components
      </button>
      <h2>{c ? c.name : "Add a component"}</h2>
      {c?.what && (
        <p className="kb-what">
          {c.what}{" "}
          {c.chapters.map((x) => (
            <span key={x.ref} className="kb-s s">
              {x.label}
            </span>
          ))}
        </p>
      )}
      <div className="kb-f">
        {field("name", "Name", "As people in the project call it.")}
        {field("also", "Other names for it", "Also the words that people write in tickets, with commas between them.")}
        {field("folders", "Code folders", d?.files ? `${count(d.files, "file")} in the code graph.` : "As in the code graph, for example perception/detect/.", true)}
        {field("tags", "Log tags", "The tags of its log messages.", true)}
      </div>
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      {(changed.length > 0 || !c) && (
        <div className="kb-sendrow">
          <button type="button" className="ebtn dark sm" disabled={busy || !now.name.trim()} onClick={() => void save()}>
            Save
          </button>
          <button type="button" className="ebtn sm" onClick={() => (c ? setNow(saved) : onBack())}>
            Cancel
          </button>
        </div>
      )}
      {c && (c.gets_from.length > 0 || c.gives_to.length > 0) && (
        <div className="kb-flow" aria-label="What it works with">
          <div>
            <small>Gets data from</small>
            <b>{c.gets_from.join(", ") || "-"}</b>
          </div>
          <Icon name="right" />
          <div className="me">
            <b>{c.name}</b>
          </div>
          <Icon name="right" />
          <div>
            <small>Gives data to</small>
            <b>{c.gives_to.join(", ") || "-"}</b>
          </div>
        </div>
      )}
      {d && d.first.length > 0 && (
        <div className="kb-msgs">
          <h3>
            Its log messages{" "}
            <span>
              {d.first.length < d.messages ? `${d.first.length} of ${d.messages.toLocaleString("en-GB")}` : d.messages}, errors and
              warnings first
            </span>
          </h3>
          <ul>
            {d.first.map((m) => (
              <li key={m.text}>
                <span className={`kb-lv ${m.level === "F" ? "E" : (m.level ?? "")}`}>{m.level || "?"}</span>
                <code>{m.text}</code>
                <span className="mono">{m.label}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {c && (
        <div className="kb-foot">
          {confirm ? (
            <>
              <span className="hint">Take {c.name} out of the list? Its code and its skill stay.</span>
              <span className="kb-sp" />
              <button type="button" className="ebtn sm" onClick={() => setConfirm(false)}>
                Keep it
              </button>
              <button
                type="button"
                className="ebtn red sm"
                disabled={busy}
                onClick={() => void act(() => skillsApi.removeComponent(key, c.id), onBack)}
              >
                Take it out
              </button>
            </>
          ) : (
            <>
              <span className="hint">LUMINA keeps this list with the project, so the next skill starts from it.</span>
              <span className="kb-sp" />
              <button type="button" className="ebtn sm" onClick={() => setConfirm(true)}>
                Take it out
              </button>
              {onCreate && !c.skill && (
                <button type="button" className="ebtn red sm" onClick={() => onCreate(c.name)}>
                  Create its skill
                </button>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
