import { useEffect, useRef, useState } from "react";
import type { SkillChat, SkillVersion } from "../../api";
import { Inline } from "../Md";
import { SourceText, sourceLabel } from "./SkillDoc";
import { skillText } from "./words";

type Line = SkillVersion["sections"][number]["lines"][number];

/** The skill to review: each line with where it comes from, in small letters. A click on a line
 * shows what its sources say. */
export function SkillPaper({
  chat,
  skill,
  onChange,
}: {
  chat: SkillChat;
  skill: SkillVersion;
  /** Change this line in the chat. None: it can't be changed now. */
  onChange?: (line: string) => void;
}) {
  const [open, setOpen] = useState("");
  const paper = useRef<HTMLDivElement>(null);
  // The first change stays in sight.
  const version = `${skill.number} ${skill.changed_at}`;
  useEffect(() => {
    const first = paper.current?.querySelector<HTMLElement>("li.new");
    const box = paper.current?.parentElement;
    if (box && first) box.scrollTop = first.offsetTop - 140;
    setOpen("");
  }, [version]);

  return (
    <div className="kb-paper" ref={paper}>
      <h2 className="mono">{chat.skill_name}</h2>
      <p className="muted">{skillText(chat)}</p>
      <div className={skill.use_when_changed ? "kb-when new" : "kb-when"}>
        <b>The agent uses it when</b>
        {skill.use_when_changed && <em className="kb-tag">Changed</em>}
        <p>{skill.use_when}</p>
      </div>
      {skill.sections.map((s, i) => (
        <section key={i} aria-label={s.title}>
          <h3>{s.title}</h3>
          <ul>
            {s.lines.map((line, j) => {
              const at = `${i}.${j}`;
              return (
                <Row
                  key={j}
                  line={line}
                  number={s.numbered ? j + 1 : null}
                  open={open === at}
                  onToggle={() => setOpen(open === at ? "" : at)}
                  chat={chat}
                  onChange={
                    onChange &&
                    (() => {
                      setOpen("");
                      onChange(line.text);
                    })
                  }
                />
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}

function Row({
  line,
  number,
  open,
  onToggle,
  chat,
  onChange,
}: {
  line: Line;
  number: number | null;
  open: boolean;
  onToggle: () => void;
  chat: SkillChat;
  onChange?: () => void;
}) {
  const [first, ...more] = line.sources;
  const block = line.text.startsWith("```");
  return (
    <li className={open ? "open" : line.fresh ? "new" : first ? undefined : "ask"}>
      <button type="button" className="kb-l" aria-expanded={open} onClick={onToggle}>
        {number && <span className="kb-ln">{number}</span>}
        <span className={block ? "kb-lt kb-block" : "kb-lt"}>
          {block ? line.text.replace(/^```\w*\n|\n?```$/g, "") : <Inline text={line.text} />}
          {line.fresh && <em className="kb-tag">Changed</em>}
          {!first && <em className="kb-tag q">Open</em>}
        </span>
        <span className="kb-from">
          {first?.label}
          {more.length > 0 && `  +${more.length}`}
        </span>
      </button>
      {open && (
        <div className="kb-why">
          {line.sources.map((source, k) => (
            <div key={k}>
              <b>{sourceLabel(source)}</b>
              <SourceText source={source} projectKey={chat.project_key} documents={chat.documents} />
            </div>
          ))}
          {!first && (
            <div>
              <b>No source yet</b>
              <p>Neither the code nor a file says it, and nobody has answered it. If you know it, change the line.</p>
            </div>
          )}
          {onChange && (
            <button type="button" className="ebtn sm" onClick={onChange}>
              Change this line
            </button>
          )}
        </div>
      )}
    </li>
  );
}
