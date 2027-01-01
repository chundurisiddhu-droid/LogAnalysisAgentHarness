// Reads the text of a guide, a .md file next to this one, into its sections. A small part of Markdown,
// and a few things of our own; docs/22-guides.md says how to write one.

import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { EVENT_LABEL_TEXT, type EventLabel } from "../api";
import { LabelChip } from "../components/LabelChip";
import { ExampleReport } from "./ExampleReport";
import { Pic, type Picture } from "./Pic";

export interface GuideSection {
  id: string;
  name: string;
  /** The heading over a few sections, in the list of them. */
  group: string;
  body: ReactNode;
}

export interface GuideText {
  title: string;
  lead: ReactNode;
  sections: GuideSection[];
}

const MARK = /\*\*(.+?)\*\*|\*(.+?)\*|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)|<kbd>(.+?)<\/kbd>|\{(\w+)(?::([^}]+))?\}/g;

/** One line of text: **bold**, *slanted*, `code`, [a link](#section), <kbd>Enter</kbd>, a label such as
 * {confirmed}, and {ok:Live} for the small tags of the page Code graph. */
function inline(text: string): ReactNode {
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(MARK)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    last = m.index + m[0].length;
    const key = out.length;
    const [, bold, slanted, code, name, to, kbd, label, tag] = m;
    if (bold) out.push(<strong key={key}>{inline(bold)}</strong>);
    else if (slanted) out.push(<em key={key}>{slanted}</em>);
    else if (code) out.push(<code key={key}>{code}</code>);
    else if (kbd) out.push(<kbd key={key}>{kbd}</kbd>);
    else if (name)
      out.push(
        to.startsWith("/") ? (
          <Link key={key} to={to}>
            {inline(name)}
          </Link>
        ) : (
          <a key={key} href={to}>
            {inline(name)}
          </a>
        ),
      );
    else if (tag) out.push(<span key={key} className={`tag ${label}`}>{tag}</span>);
    else if (label in EVENT_LABEL_TEXT) out.push(<LabelChip key={key} label={label as EventLabel} />);
    else out.push(m[0]);
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const NUMBERED = /^\d+\.\s+/;
const DOT = /^-\s+/;
const PICTURE = /^!\[([^\]]+)\]\(([\w-]+)\)$/;
const cells = (row: string) =>
  row
    .replace(/^\||\|$/g, "")
    .split("|")
    .map((c) => c.trim());

function Table({ rows }: { rows: string[] }) {
  const [head, , ...body] = rows.map(cells);
  return (
    <div className="gd-scroll">
      <table className="gd-t">
        <thead>
          <tr>
            {head.map((h) => (
              <th key={h} scope="col">
                {inline(h)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {body.map((row, i) => (
            <tr key={i}>
              <th scope="row">{inline(row[0])}</th>
              {row.slice(1).map((c, k) => (
                <td key={k}>{inline(c)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Blocks are apart by an empty line. */
function block(lines: string[], key: number): ReactNode {
  const [first, ...rest] = lines;
  if (first === "[example report]") return <ExampleReport key={key} />;
  const picture = PICTURE.exec(first);
  if (picture) {
    // Under a picture: a line of text, and what the numbers in it are.
    const text = rest.filter((l) => !NUMBERED.test(l)).join(" ");
    const marks = rest.filter((l) => NUMBERED.test(l)).map((l) => inline(l.replace(NUMBERED, "")));
    return (
      <Pic key={key} name={picture[2] as Picture} alt={picture[1]} marks={marks}>
        {text && inline(text)}
      </Pic>
    );
  }
  if (first.startsWith("```"))
    return (
      <pre key={key}>
        <code>{lines.slice(1, -1).join("\n")}</code>
      </pre>
    );
  if (first.startsWith("### ")) return <h3 key={key}>{inline(first.slice(4))}</h3>;
  if (first.startsWith("|")) return <Table key={key} rows={lines} />;
  if (first.startsWith("> "))
    return (
      <p key={key} className="gd-note">
        {inline(lines.map((l) => l.replace(/^>\s?/, "")).join(" "))}
      </p>
    );
  const items = (mark: RegExp) => lines.map((l, i) => <li key={i}>{inline(l.replace(mark, ""))}</li>);
  if (NUMBERED.test(first)) return <ol key={key}>{items(NUMBERED)}</ol>;
  if (DOT.test(first)) return <ul key={key}>{items(DOT)}</ul>;
  return <p key={key}>{inline(lines.join(" "))}</p>;
}

function blocks(text: string): ReactNode[] {
  return text
    .split(/\n{2,}/)
    .map((b) => b.split("\n").filter(Boolean))
    .filter((b) => b.length > 0)
    .map(block);
}

const SECTION = /^## (.+?) \{#([\w-]+)\}$/;
const GROUP = /^<!-- (.+) -->$/;

/** "# title", a lead, then "<!-- group -->" and "## name {#id}" before each part of the text. */
export function readGuide(text: string): GuideText {
  const guide = { title: "", lead: "", sections: [] as (Omit<GuideSection, "body"> & { text: string })[] };
  let group = "";
  for (const line of text.replace(/\r\n/g, "\n").split("\n")) {
    const section = SECTION.exec(line);
    if (section) guide.sections.push({ id: section[2], name: section[1], group, text: "" });
    else if (GROUP.test(line)) group = line.replace(GROUP, "$1");
    else if (line.startsWith("# ")) guide.title = line.slice(2);
    else if (guide.sections.length) guide.sections[guide.sections.length - 1].text += `${line}\n`;
    else guide.lead += `${line} `;
  }
  return {
    title: guide.title,
    lead: inline(guide.lead.trim()),
    sections: guide.sections.map(({ text: t, ...s }) => ({ ...s, body: blocks(t) })),
  };
}
