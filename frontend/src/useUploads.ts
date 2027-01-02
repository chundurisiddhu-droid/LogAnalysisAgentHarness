import { useEffect, useRef, useState } from "react";
import { api, type FileTree, type Upload } from "./api";
import { defaultTicks, parsePickKey, pickKey } from "./components/FileTree";
import { toUpload } from "./splitZip";
import { uploadFile } from "./uploader";

/** A file from this computer on its way to LUMINA. */
export interface LocalUpload {
  localId: string;
  name: string;
  /** Of a split zip: how many parts it has. */
  parts?: number;
  size: number;
  sent: number;
  state: "uploading" | "processing" | "ready" | "failed";
  error: string;
  upload?: Upload;
  tree?: FileTree;
  /** The missing item of the report it is for. */
  gap?: string;
  /** Someone chose it as a log of a run that worked. */
  good?: boolean;
}

/** What a file that isn't ready is doing. */
export function uploadStatus(u: LocalUpload): string {
  if (u.state === "uploading") return `Uploading ${Math.round((u.sent / Math.max(1, u.size)) * 100)}%`;
  return u.state === "processing" ? "Looking inside…" : `Failed: ${u.error}`;
}

let nextLocal = 1;

/** Files that someone uploads on a page, until they press Start or Send: how far each one is, what is
 * inside, and which files of it are ticked. */
export function useUploads(projectKey: string | undefined) {
  const [items, setItems] = useState<LocalUpload[]>([]);
  const [ticks, setTicks] = useState<Set<string>>(new Set());

  const now = useRef(items);
  now.current = items;
  const stopped = useRef(new Set<string>()); // taken out while they were on their way

  // Follow uploads until LUMINA has looked inside them.
  const waiting = items.filter((u) => u.state === "processing").map((u) => u.upload?.id).join(",");
  useEffect(() => {
    if (!waiting) return;
    let timer = 0;
    let live = true;
    async function look() {
      for (const item of now.current.filter((u) => u.state === "processing" && u.upload)) await follow(item);
      if (live) timer = window.setTimeout(look, 1000);
    }
    timer = window.setTimeout(look, 1000);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [waiting]);

  async function follow(item: LocalUpload) {
    let up: Upload;
    let tree: FileTree | undefined;
    try {
      up = await api.upload(item.upload!.id);
      const done = up.status === "failed" || up.inventory_status === "ready" || up.inventory_status === "failed";
      if (!done) return;
      tree = up.status === "ready" ? await api.uploadTree(up.id) : undefined;
    } catch {
      return; // no answer this time: ask again in a second
    }
    setItems((all) =>
      all.map((u) =>
        u.localId === item.localId
          ? {
              ...u,
              upload: up,
              tree,
              state: tree?.state === "ready" ? "ready" : "failed",
              error: tree?.error || up.error || up.inventory_error || (up.status === "failed" ? "Upload failed" : ""),
            }
          : u,
      ),
    );
    // It may have been taken out while LUMINA answered.
    if (tree?.tree && now.current.some((u) => u.localId === item.localId)) {
      // Your own plain files always go in (unless they can't be used yet); archives get
      // LUMINA's usual ticks.
      const keys =
        tree.tree.type === "file"
          ? tree.tree.locked
            ? []
            : [pickKey("upload", tree.id, "")]
          : defaultTicks(tree);
      setTicks((prev) => new Set([...prev, ...keys]));
    }
  }

  // Nobody can use them any more when the page is closed.
  useEffect(
    () => () => now.current.forEach((u) => u.state === "uploading" && stopped.current.add(u.localId)),
    [],
  );

  function add(files: FileList | File[], gap?: string, good = false) {
    if (!projectKey) return;
    for (const { file, parts } of toUpload(Array.from(files))) {
      const localId = `l${nextLocal++}`;
      setItems((all) => [
        ...all,
        { localId, name: file.name, parts: parts?.length, size: file.size, sent: 0, state: "uploading", error: "", gap, good },
      ]);
      const update = (patch: Partial<LocalUpload>) =>
        setItems((all) => all.map((u) => (u.localId === localId ? { ...u, ...patch } : u)));
      uploadFile(projectKey, file, (p) => update({ sent: p.sent }), () => stopped.current.has(localId), parts).then(
        (up) => update({ upload: up, state: "processing" }),
        (err: Error) => update({ state: "failed", error: err.message }),
      );
    }
  }

  function remove(item: LocalUpload) {
    setItems((all) => all.filter((u) => u.localId !== item.localId));
    if (item.state === "uploading") stopped.current.add(item.localId);
    if (item.upload) {
      const id = item.upload.id;
      setTicks((prev) => new Set([...prev].filter((k) => parsePickKey(k).id !== id)));
      api.removeUpload(id).catch(() => undefined);
    }
  }

  /** Forget them here. What is uploaded stays: an investigation uses it now. */
  function clear() {
    now.current.forEach((u) => u.state === "uploading" && stopped.current.add(u.localId));
    setItems([]);
    setTicks(new Set());
  }

  const busy = items.some((u) => u.state === "uploading" || u.state === "processing");
  return { items, ticks, setTicks, add, remove, clear, busy };
}
