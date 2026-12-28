import type { ReactNode } from "react";
import { parseCitation } from "../logPlace";
import { LogLink, LogText } from "./LogLink";

/** Inline marks: **bold**, `code`. Everything else is plain text (no HTML from the model).
 * With an investigation's id, cited lines open its log. */
function inline(text: string, key: string, id?: string): ReactNode[] {
  const out: ReactNode[] = [];
  let i = 0;
  // A path in `code` may have spaces: there the whole text is the citation.
  const code = (t: string) => (id && parseCitation(t) ? <LogLink id={id} at={t} /> : id ? <LogText id={id} text={t} /> : t);
  const plain = (t: string) => (id ? <LogText key={`${key}-${i++}`} id={id} text={t} /> : t);
  const rx = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = rx.exec(text))) {
    if (m.index > last) out.push(plain(text.slice(last, m.index)));
    const tok = m[0];
    if (tok.startsWith("**")) out.push(<strong key={`${key}-${i++}`}>{plain(tok.slice(2, -2))}</strong>);
    else out.push(<code key={`${key}-${i++}`}>{code(tok.slice(1, -1))}</code>);
    last = m.index + tok.length;
  }
  if (last < text.length) out.push(plain(text.slice(last)));
  return out;
}

/** One line of it. */
export function Inline({ text }: { text: string }) {
  return <>{inline(text, "l")}</>;
}

/** A small, safe Markdown subset for agent replies and notes: headings, lists, code
 * blocks, paragraphs, bold and inline code. With ``log``, the id of an investigation, cited lines
 * open its log. */
export function Md({ text, log }: { text: string; log?: string }) {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  let k = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (line.startsWith("```")) {
      const body: string[] = [];
      i++;
      while (i < lines.length && !lines[i].startsWith("```")) body.push(lines[i++]);
      i++;
      const code = body.join("\n");
      blocks.push(<pre key={k++}>{log ? <LogText id={log} text={code} /> : code}</pre>);
      continue;
    }
    const h = /^(#{1,4})\s+(.*)$/.exec(line);
    if (h) {
      blocks.push(
        <p key={k++} className={`md-h md-h${h[1].length}`}>
          {inline(h[2], `h${k}`, log)}
        </p>,
      );
      i++;
      continue;
    }
    if (/^\s*([-*]|\d+\.)\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*([-*]|\d+\.)\s+/, ""));
        i++;
      }
      blocks.push(
        <ul key={k++}>
          {items.map((it, j) => (
            <li key={j}>{inline(it, `l${k}-${j}`, log)}</li>
          ))}
        </ul>,
      );
      continue;
    }
    if (!line.trim()) {
      i++;
      continue;
    }
    const para: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].startsWith("```") &&
      !/^(#{1,4})\s+/.test(lines[i]) &&
      !/^\s*([-*]|\d+\.)\s+/.test(lines[i])
    ) {
      para.push(lines[i++]);
    }
    blocks.push(<p key={k++}>{inline(para.join("\n"), `p${k}`, log)}</p>);
  }
  return <div className="md">{blocks}</div>;
}
