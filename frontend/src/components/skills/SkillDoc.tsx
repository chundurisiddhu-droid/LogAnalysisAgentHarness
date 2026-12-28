// A skill, line by line with where each line comes from, or as the agent gets it. For the chat
// that builds it and for the admin who checks it.

import { useEffect, useRef, useState } from "react";
import { skillsApi, type SkillDocument, type SkillSource, type SkillVersion } from "../../api";
import { Icon } from "../Icon";
import { Inline } from "../Md";

const LOOK = { code: "", doc: " s", picture: " s", person: " y" };
const label = (s: SkillSource) => (s.kind === "person" ? `${s.label} said it` : s.label);

/** The switch between both. */
export function HowToShow({ raw, onRaw }: { raw: boolean; onRaw: (raw: boolean) => void }) {
  return (
    <div className="kb-seg" role="group" aria-label="How to show it">
      <button type="button" aria-pressed={!raw} onClick={() => onRaw(false)}>
        With sources
      </button>
      <button type="button" aria-pressed={raw} onClick={() => onRaw(true)}>
        As the agent gets it
      </button>
    </div>
  );
}

export function SkillDoc({
  skill,
  raw,
  projectKey,
  documents,
  onChange,
}: {
  skill: SkillVersion;
  raw: boolean;
  projectKey: string;
  documents: SkillDocument[];
  /** "Change this" at each section, when people can change it in the chat. */
  onChange?: (section: string) => void;
}) {
  const [open, setOpen] = useState<{ at: string; source: SkillSource } | null>(null);
  const doc = useRef<HTMLDivElement>(null);
  // The first change stays in sight.
  const version = `${skill.number} ${skill.changed_at}`;
  useEffect(() => {
    const first = doc.current?.querySelector<HTMLElement>("li.new");
    if (doc.current && first) doc.current.scrollTop = first.offsetTop - 120;
    setOpen(null);
  }, [version]);

  if (raw)
    return (
      <pre className="kb-raw" tabIndex={0} aria-label="The skill as the agent gets it">
        {skill.text}
      </pre>
    );
  return (
    <>
      <div className="kb-doc" ref={doc} tabIndex={0} role="region" aria-label="The skill with its sources">
        <div className={skill.use_when_changed ? "kb-use new" : "kb-use"}>
          <b>The agent uses it when</b>
          {skill.use_when_changed && <span className="kb-newtag">Changed</span>}
          <p>{skill.use_when}</p>
        </div>
        {skill.sections.map((s, i) => (
          <section key={i}>
            <h3>
              {s.title}
              {onChange && (
                <button type="button" className="elk" aria-label={`Change this: ${s.title}`} onClick={() => onChange(s.title)}>
                  Change this
                </button>
              )}
            </h3>
            <ul>
              {s.lines.map((line, j) => (
                <li key={j} className={line.fresh ? "new" : undefined}>
                  {s.numbered && <span className="kb-num">{j + 1}</span>}
                  <div>
                    {line.text.startsWith("```") ? <pre>{line.text}</pre> : <Inline text={line.text} />}{" "}
                    {line.sources.map((source, k) => {
                      const at = `${i}.${j}.${k}`;
                      return (
                        <button
                          key={k}
                          type="button"
                          className={`kb-s${LOOK[source.kind]}${open?.at === at ? " on" : ""}`}
                          title="Show it"
                          aria-expanded={open?.at === at}
                          onClick={() => setOpen(open?.at === at ? null : { at, source })}
                        >
                          {label(source)}
                        </button>
                      );
                    })}
                    {line.fresh && <span className="kb-newtag">Changed</span>}
                  </div>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
      {open && (
        <SourceBox
          key={open.at}
          source={open.source}
          projectKey={projectKey}
          documents={documents}
          onClose={() => setOpen(null)}
        />
      )}
    </>
  );
}

/** Which picture of which document shows it: a diagram, or the page of a PDF. */
function pictureOf(source: SkillSource, documents: SkillDocument[]) {
  const [name, key] = source.ref.replace("doc:", "").split("/");
  const doc = documents.find((d) => d.name === name);
  if (!doc || source.kind === "code" || source.kind === "person") return null;
  if (source.kind === "picture") return { id: doc.id, key };
  const page = doc.kind === "pdf" && /(?:^| · )page (\d+)/.exec(source.place)?.[1];
  return page ? { id: doc.id, key: `p${page}` } : null;
}

function SourceBox({
  source,
  projectKey,
  documents,
  onClose,
}: {
  source: SkillSource;
  projectKey: string;
  documents: SkillDocument[];
  onClose: () => void;
}) {
  const picture = pictureOf(source, documents);
  const [shown, setShown] = useState(source.kind === "picture");
  const place = source.kind === "person" ? "" : source.place;
  return (
    <aside className="kb-src" aria-label="Where it comes from">
      <div className="kb-src-h">
        <b>{label(source)}</b>
        <button type="button" className="kb-x" aria-label="Close" onClick={onClose}>
          <Icon name="x" size={16} />
        </button>
      </div>
      {source.kind === "code" ? (
        <pre>{source.text}</pre>
      ) : source.text && (
        <p>
          “<Inline text={source.text} />”
        </p>
      )}
      {place && <p className="muted">{place}</p>}
      {picture &&
        (shown ? (
          <Picture projectKey={projectKey} id={picture.id} name={picture.key} alt={label(source)} />
        ) : (
          <button type="button" className="kb-link" onClick={() => setShown(true)}>
            Show the page
          </button>
        ))}
    </aside>
  );
}

function Picture({ projectKey, id, name, alt }: { projectKey: string; id: string; name: string; alt: string }) {
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    let made = "";
    let live = true;
    skillsApi
      .picture(projectKey, id, name)
      .then((blob) => {
        if (!live) return;
        made = URL.createObjectURL(blob);
        setUrl(made);
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
      if (made) URL.revokeObjectURL(made);
    };
  }, [projectKey, id, name]);
  if (error) return <p className="error">{error}</p>;
  return url ? <img src={url} alt={alt} /> : <p className="muted">Loading…</p>;
}
