// A zip that somebody split into parts, such as logs.001, logs.002 and logs.zip, goes up as one
// file. The server puts the parts together (backend: files/split_zip.py, with the same names).

import type { UploadPart } from "./api";

const NUMBERED = /^(.+)\.(?:z(\d{2,4})|(\d{3,4}))$/i;
const ARCHIVE = /\.(zip|7z|tar|tar\.(gz|bz2|xz)|tgz|tbz2?|txz|gz|bz2|xz)$/i;

/** One file to upload: a file as it is, or all parts of a split zip one after the other. */
export interface ToUpload {
  file: File;
  parts?: UploadPart[];
}

/** What these files are for LUMINA: the parts of each split zip together, all others alone. */
export function toUpload(files: File[]): ToUpload[] {
  const byName = new Map(files.map((f) => [f.name.toLowerCase(), f]));
  const groups = new Map<string, { name: string; zip?: File; parts: { n: number; file: File }[] }>();
  for (const file of byName.values()) {
    const m = NUMBERED.exec(file.name);
    if (!m) continue;
    const [, stem, z, n] = m;
    const archive = ARCHIVE.test(stem);
    const name = archive ? stem : `${stem}.zip`;
    const zip = /\.zip$/i.test(name) ? byName.get(name.toLowerCase()) : undefined;
    // Old logs are numbered too: trace.001 is a part only when there is a trace.zip.
    if (/\.rar$/i.test(stem) || !(z || archive || zip)) continue;
    const key = `${z ? "z" : "n"}|${name.toLowerCase()}`;
    const group = groups.get(key) ?? { name: zip?.name ?? name, zip, parts: [] };
    group.parts.push({ n: Number(z ?? n), file });
    groups.set(key, group);
  }
  const whole = new Map<File, ToUpload>(); // by the first part that is in the list
  const inside = new Set<File>();
  for (const [, group] of [...groups].sort(([a], [b]) => (a < b ? 1 : -1))) {
    if (group.zip && inside.has(group.zip)) continue; // logs.z01 and logs.001: the .zip has its parts
    const sorted = group.parts.sort((a, b) => a.n - b.n).map((p) => p.file);
    if (group.zip) sorted.push(group.zip);
    sorted.forEach((f) => inside.add(f));
    whole.set(files.find((f) => sorted.includes(f))!, {
      // The browser only notes where the parts are; it doesn't read them into memory.
      file: new File(sorted, group.name),
      parts: sorted.map((f) => ({ name: f.name, size: f.size })),
    });
  }
  return files.flatMap((f) => whole.get(f) ?? (inside.has(f) ? [] : { file: f }));
}
