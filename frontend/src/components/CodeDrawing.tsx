import { useEffect, useMemo, useRef } from "react";
import type { CodeEntry } from "../api";
import { BOX, layout, nameParts, place, type DrawnLink } from "../codeAnswer";

const WORDS: Record<string, string> = {
  calls: "calls",
  dispatches_to: "is implemented by",
  method: "has",
  inherits: "inherits from",
  extends: "extends",
  implements: "implements",
  uses: "uses",
  instantiates: "creates",
  indirect_call: "can call",
};

export const relationWords = (relation: string) => WORDS[relation] ?? relation.replaceAll("_", " ");

function cut(text: string, most: number) {
  return text.length <= most ? text : `${text.slice(0, most - 1)}…`;
}

/** The code of an answer as boxes and arrows: callers on the left, what they call on the right.
 *  A click on a box selects it. */
export function CodeDrawing({
  code,
  links,
  selected,
  onSelect,
}: {
  code: CodeEntry[];
  links: DrawnLink[];
  selected: string | null;
  onSelect: (ref: string) => void;
}) {
  const { placed, width, height } = useMemo(() => layout(code, links), [code, links]);
  const at = new Map(placed.map((p) => [p.entry.ref, p]));
  const canvas = useRef<HTMLDivElement>(null);
  // Boxes move when more are opened: the selected one stays in view.
  useEffect(() => {
    const el = canvas.current;
    const p = placed.find((x) => x.entry.ref === selected);
    if (!el || !p) return;
    const inside = (from: number, size: number, scroll: number, view: number) =>
      from >= scroll && from + size <= scroll + view;
    if (inside(p.x, BOX.width, el.scrollLeft, el.clientWidth) && inside(p.y, BOX.height, el.scrollTop, el.clientHeight))
      return;
    el.scrollLeft = p.x + BOX.width / 2 - el.clientWidth / 2;
    el.scrollTop = p.y + BOX.height / 2 - el.clientHeight / 2;
  }, [placed, selected]);
  return (
    <div className="ans-canvas" ref={canvas} tabIndex={0} aria-label="Drawing">
      <svg className="cd" width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="group" aria-label="The code of the answer">
        <defs>
          {["", "-on"].map((s) => (
            <marker key={s} id={`cd-arrow${s}`} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
              <path d="M0 0L8 4L0 8z" className={`cd-head${s}`} />
            </marker>
          ))}
        </defs>
        {links.map((l) => {
          const a = at.get(l.from);
          const b = at.get(l.to);
          if (!a || !b || a === b) return null;
          const on = l.from === selected || l.to === selected;
          const y1 = a.y + BOX.height / 2;
          const y2 = b.y + BOX.height / 2;
          let d: string;
          if (b.x > a.x) {
            const x1 = a.x + BOX.width;
            const bend = BOX.gapX * 0.55;
            d = `M${x1} ${y1}C${x1 + bend} ${y1} ${b.x - bend} ${y2} ${b.x - 1} ${y2}`;
          } else {
            // Back to the left, or within a column: out at the right side and around.
            const x1 = a.x + BOX.width;
            const x2 = b.x + BOX.width;
            const far = Math.max(x1, x2) + BOX.gapX * 0.6;
            d = `M${x1} ${y1 + 6}C${far} ${y1 + 6} ${far} ${y2 - 6} ${x2 + 1} ${y2 - 6}`;
          }
          return (
            <path
              key={`${l.from} ${l.to}`}
              d={d}
              className={`cd-link${l.inferred ? " guess" : ""}${on ? " on" : ""}`}
              markerEnd={`url(#cd-arrow${on ? "-on" : ""})`}
            >
              <title>
                {`${a.entry.name} ${relationWords(l.relation)} ${b.entry.name}` +
                  (l.line ? `, line ${l.line}` : "") +
                  (l.inferred ? " (inferred)" : "")}
              </title>
            </path>
          );
        })}
        {placed.map(({ entry, x, y }) => {
          const [owner, name] = nameParts(entry.name);
          return (
            <g
              key={entry.ref}
              className={`cd-box${entry.cited ? " cited" : ""}${entry.ref === selected ? " on" : ""}`}
              transform={`translate(${x} ${y})`}
              role="button"
              tabIndex={0}
              aria-pressed={entry.ref === selected}
              aria-label={`${entry.name}, ${place(entry)}`}
              onClick={() => onSelect(entry.ref)}
              onKeyDown={(e) => {
                if (e.key !== "Enter" && e.key !== " ") return;
                e.preventDefault();
                onSelect(entry.ref);
              }}
            >
              <title>{`${entry.full_name}\n${entry.file}${entry.line ? `:${entry.line}` : ""}`}</title>
              <rect width={BOX.width} height={BOX.height} rx={3} />
              <text className="cd-owner" x={10} y={18}>
                {cut(owner || place(entry), entry.n ? 25 : 29)}
              </text>
              <text className="cd-name" x={10} y={36}>
                {cut(name, 25)}
              </text>
              {entry.n > 0 && (
                <text className="cd-n" x={BOX.width - 8} y={18} textAnchor="end">
                  {entry.n}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}
