// The folders of a project's source code with their ticks (LUMINA Admin, Source code). What stays
// out is a list of folders that end with "/", and no folder of the list is inside another one.

import type { LeftOut, SourceFound } from "./api";
import { count, fmtBytes } from "./format";

export type Tree = SourceFound["tree"];

const parentOf = (path: string) => path.slice(0, path.lastIndexOf("/", path.length - 2) + 1);
const inside = (path: string, folder: string) => path !== folder && path.startsWith(folder);

/** The folder itself or one above it is on the list. */
export const isOut = (path: string, out: string[]) => out.some((o) => path.startsWith(o));

export interface Folder {
  path: string;
  depth: number;
  files: number;
  /** Files that the agent may see. */
  seen: number;
  folders: Folder[];
}

/** The folders as a tree, with how much of each the agent sees. */
export function folders(tree: Tree, out: string[]): Folder[] {
  const children = new Map<string, string[]>();
  for (const path of Object.keys(tree).sort())
    if (path) children.set(parentOf(path), [...(children.get(parentOf(path)) ?? []), path]);
  const known = out.filter((o) => tree[o]);
  const make = (path: string, depth: number): Folder => {
    const files = tree[path][0];
    const gone = known.filter((o) => inside(o, path)).reduce((sum, o) => sum + tree[o][0], 0);
    return {
      path,
      depth,
      files,
      seen: isOut(path, out) ? 0 : files - gone,
      folders: (children.get(path) ?? []).map((p) => make(p, depth + 1)),
    };
  };
  return (children.get("") ?? []).map((p) => make(p, 0));
}

/** The list after a click on a folder's tick. Partly ticked becomes ticked. */
export function flip(tree: Tree, out: string[], path: string): string[] {
  const without = out.filter((o) => !o.startsWith(path));
  const above = out.find((o) => path.startsWith(o) && o !== path);
  if (above) {
    // It comes back alone: the folders next to it, on each step down to it, stay out.
    const next = without.filter((o) => o !== above);
    const all = Object.keys(tree).filter(Boolean);
    for (let at = path; at !== above; at = parentOf(at))
      next.push(...all.filter((p) => p !== at && parentOf(p) === parentOf(at)));
    return next.sort();
  }
  return without.length === out.length ? [...without, path].sort() : without.sort();
}

/** The folders that are open at first: the ones with a folder in them that stays out, and a single
 * folder that has everything else in it. */
export function openAtFirst(tree: Tree, out: string[]): string[] {
  const open = new Set<string>();
  for (const o of out)
    for (let at = parentOf(o); at; at = parentOf(at)) open.add(at);
  const paths = Object.keys(tree).filter(Boolean);
  for (let at = ""; ; ) {
    const below = paths.filter((p) => parentOf(p) === at);
    if (below.length !== 1) break;
    at = below[0];
    open.add(at);
  }
  return [...open];
}

export interface Totals {
  files: number;
  lines: number;
  bytes: number;
  outFiles: number;
  outFolders: number;
}

/** What the agent can read with these ticks. The size is known only for what was copied: for a
 * folder that comes back it is a guess. */
export function totals(found: SourceFound, copiedWithout: string[], out: string[]): Totals {
  const { tree } = found;
  const top = Object.keys(tree).filter((p) => p === "" || parentOf(p) === "");
  const add = (paths: string[], i: 0 | 1 | 2) => paths.reduce((sum, p) => sum + (tree[p]?.[i] ?? 0), 0);
  return {
    files: add(top, 0) - add(out, 0),
    lines: add(top, 1) - add(out, 1),
    bytes: Math.max(found.size + add(copiedWithout, 2) - add(out, 2), 0),
    outFiles: add(out, 0),
    outFolders: out.filter((o) => tree[o]).length,
  };
}

/** "3.2 million", "431,000", "812" */
export function fmtLines(n: number): string {
  if (n >= 999_500) return `${(n / 1e6).toFixed(n >= 99.5e6 ? 0 : 1)} million`;
  return (n >= 10_000 ? Math.round(n / 1000) * 1000 : n).toLocaleString("en-GB");
}

/** "212 files that are not text, 5 keys and certificates, 3 files over 2 MB" */
export function alwaysOut(left: SourceFound["left"]): string {
  const n = (k: LeftOut) => left[k] ?? 0;
  const keys = n("key") + n("certificate");
  return [
    n("not_text") && count(n("not_text"), "file that is not text", "files that are not text"),
    keys && count(keys, "key or certificate", "keys and certificates"),
    n("too_big") && count(n("too_big"), "file over 2 MB", "files over 2 MB"),
    n("link") && count(n("link"), "link to another place", "links to other places"),
    n("no_right") && `${n("no_right").toLocaleString("en-GB")} that LUMINA has no right to read`,
  ]
    .filter(Boolean)
    .join(", ");
}

export function whyOut(why: LeftOut, size: number): string {
  return {
    key: "Key or password",
    certificate: "Certificate",
    too_big: fmtBytes(size),
    not_text: "Not text",
    link: "Link",
    no_right: "No right to read it",
  }[why];
}

/** A path in a command that somebody copies. */
export const quoted = (path: string) => (/^[\w./@+-]+$/.test(path) ? path : `'${path.replaceAll("'", `'\\''`)}'`);

/** Gives LUMINA the right to read the folder, and to come through the ones above it. */
export function rightsCommand(folder: string, user: string): string {
  const above: string[] = [];
  for (let at = folder.lastIndexOf("/"); at > 0; at = folder.lastIndexOf("/", at - 1))
    above.unshift(quoted(folder.slice(0, at)));
  const who = quoted(user);
  return [
    above.length && `sudo setfacl -m u:${who}:x ${above.join(" ")}`,
    `sudo setfacl -R -m u:${who}:rX,d:u:${who}:rX ${quoted(folder)}`,
  ]
    .filter(Boolean)
    .join("\n");
}
