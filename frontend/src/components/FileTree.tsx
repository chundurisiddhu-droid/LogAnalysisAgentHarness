import { useEffect, useRef, useState } from "react";
import type { FileTree as Tree, TreeNode } from "../api";
import { fmtBytes } from "../format";

/** A ticked file: which attachment or upload, and the path inside it ("" = the whole file). */
export function pickKey(source: string, id: string, member: string) {
  return `${source}|${id}|${member}`;
}

export function parsePickKey(key: string) {
  const [source, id, ...rest] = key.split("|");
  return { source: source as "attachment" | "upload", id, member: rest.join("|") };
}

export function leaves(node: TreeNode): TreeNode[] {
  return node.type === "file" ? [node] : node.children.flatMap(leaves);
}

/** The files LUMINA ticks for you (name rules and "looks like a log"). */
export function defaultTicks(tree: Tree): string[] {
  if (!tree.tree) return [];
  return leaves(tree.tree)
    .filter((l) => l.ticked && !l.locked)
    .map((l) => pickKey(tree.source, tree.id, l.id));
}

function Check({
  state,
  label,
  disabled,
  onClick,
}: {
  state: "on" | "some" | "off";
  label: string;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className={`ck${state === "off" ? "" : ` ${state}`}`}
      aria-label={label}
      aria-pressed={state === "on" ? "true" : state === "some" ? "mixed" : "false"}
      disabled={disabled}
      onClick={onClick}
    >
      <span className="bx">
        {state === "on" && (
          <svg width="12" height="12" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M5 12.5l4.5 4.5L19 7" stroke="#fff" strokeWidth="3" fill="none" />
          </svg>
        )}
        {state === "some" && <span className="dash" />}
      </span>
    </button>
  );
}

export function KindIcon({ type }: { type: TreeNode["type"] }) {
  const path =
    type === "archive"
      ? "M4 4h16v16H4zM10 4v4h4V4M10 10h4M10 13h4"
      : type === "dir"
        ? "M3 6h7l2 2h9v11H3z"
        : "M6 3h9l4 4v14H6zM14 3v5h5";
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" className="ki">
      <path d={path} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
    </svg>
  );
}

function Row({
  node,
  depth,
  source,
  id,
  ticked,
  setTicked,
  open,
  toggleOpen,
}: {
  node: TreeNode;
  depth: number;
  source: string;
  id: string;
  ticked: Set<string>;
  setTicked: (keys: string[], on: boolean) => void;
  open: Set<string>;
  toggleOpen: (nodeId: string) => void;
}) {
  const nodeLeaves = leaves(node).filter((l) => !l.locked);
  const keys = nodeLeaves.map((l) => pickKey(source, id, l.id));
  // A folder where every file is locked (images, video): say why instead of "0 of 0".
  const lockedWhy = keys.length ? undefined : leaves(node).find((l) => l.locked);
  const count = keys.filter((k) => ticked.has(k)).length;
  const all = keys.length > 0 && count === keys.length;
  const state = all ? "on" : count > 0 ? "some" : "off";
  const parent = node.type !== "file";
  const isOpen = open.has(`${id}|${node.id}`);
  const dim = state === "off" && (node.why === "excl" || node.why === "later" || node.why === "none");
  const note =
    node.error ||
    (parent ? `${node.files} ${node.files === 1 ? "file" : "files"}` : "");
  return (
    <>
      <div
        role="treeitem"
        aria-expanded={parent ? isOpen : undefined}
        aria-level={depth + 1}
        className={`trow${depth ? " sub" : ""}`}
      >
        <div className="trow-l" style={{ paddingLeft: 8 + depth * 26 }}>
          {parent ? (
            <button
              type="button"
              className="cr"
              aria-label={`${isOpen ? "Collapse" : "Expand"} ${node.name}`}
              onClick={() => toggleOpen(`${id}|${node.id}`)}
            >
              <svg
                width="14"
                height="14"
                viewBox="0 0 24 24"
                aria-hidden="true"
                style={{ transform: `rotate(${isOpen ? 90 : 0}deg)` }}
              >
                <path d="M9 5l7 7-7 7" fill="none" stroke="currentColor" strokeWidth="2.2" />
              </svg>
            </button>
          ) : (
            <span style={{ width: 26, flex: "0 0 26px" }} />
          )}
          <Check
            state={state}
            label={`${all ? "Untick" : "Tick"} ${node.name}`}
            disabled={node.locked || keys.length === 0}
            onClick={() => setTicked(keys, !all)}
          />
        </div>
        <KindIcon type={node.type} />
        <div className="trow-n">
          <span className={`nm${dim ? " dim" : ""}`}>{node.name}</span>
          {note && <span className="note">{note}</span>}
        </div>
        {parent && keys.length ? (
          <span className="wtag excl">
            {count} of {keys.length} ticked
          </span>
        ) : parent ? (
          <span className={`wtag ${lockedWhy?.why || "none"}`}>{lockedWhy?.why_text || "Nothing to tick"}</span>
        ) : (
          <span className={`wtag ${node.why || "none"}`}>{node.why_text}</span>
        )}
        <span className="sz">{fmtBytes(node.size)}</span>
      </div>
      {parent &&
        isOpen &&
        node.children.map((child) => (
          <Row
            key={child.id}
            node={child}
            depth={depth + 1}
            source={source}
            id={id}
            ticked={ticked}
            setTicked={setTicked}
            open={open}
            toggleOpen={toggleOpen}
          />
        ))}
    </>
  );
}

/** Opens the top archive, and folders with a few ticked files in them. */
function initialOpen(trees: Tree[]): Set<string> {
  const open = new Set<string>();
  for (const t of trees) {
    if (!t.tree) continue;
    open.add(`${t.id}|${t.tree.id}`);
    for (const child of t.tree.children) {
      const ls = leaves(child);
      if (child.type !== "file" && ls.length <= 12 && ls.some((l) => l.ticked)) {
        open.add(`${t.id}|${child.id}`);
      }
    }
  }
  return open;
}

export function FileTreeView({
  trees,
  ticked,
  onChange,
  label,
}: {
  trees: Tree[];
  ticked: Set<string>;
  onChange: (next: Set<string>) => void;
  label: string;
}) {
  const [open, setOpen] = useState(() => initialOpen(trees));
  // Trees arrive one by one while attachments download: open each new one once.
  const seen = useRef(new Set(trees.filter((t) => t.tree).map((t) => t.id)));
  useEffect(() => {
    const fresh = trees.filter((t) => t.tree && !seen.current.has(t.id));
    if (!fresh.length) return;
    fresh.forEach((t) => seen.current.add(t.id));
    setOpen((prev) => new Set([...prev, ...initialOpen(fresh)]));
  }, [trees]);
  const toggleOpen = (key: string) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  const setTicked = (keys: string[], on: boolean) => {
    const next = new Set(ticked);
    for (const k of keys) {
      if (on) next.add(k);
      else next.delete(k);
    }
    onChange(next);
  };

  return (
    <div role="tree" aria-label={label} className="tree">
      {trees.map((t) =>
        t.tree ? (
          <Row
            key={t.id}
            node={t.tree}
            depth={0}
            source={t.source}
            id={t.id}
            ticked={ticked}
            setTicked={setTicked}
            open={open}
            toggleOpen={toggleOpen}
          />
        ) : null,
      )}
    </div>
  );
}
