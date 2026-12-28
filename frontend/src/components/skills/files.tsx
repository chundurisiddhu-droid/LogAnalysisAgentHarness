// The files that people add for a skill, several at once: before the first message, with a later
// one, or to the project. LUMINA reads each one as soon as it is there.

import { useEffect, useRef, useState } from "react";
import { skillsApi, type SkillDocument } from "../../api";
import { Icon } from "../Icon";
import { cantRead, factsOf, kindOf, KINDS, missingOf } from "./words";

const READING = 1200;

export interface Added {
  key: number;
  name: string;
  /** Once the server has it. */
  doc?: SkillDocument;
  /** Why it can't be used. The others go on. */
  problem: string;
}

/** Asks again and again while LUMINA still reads one of them. */
export function useReading(projectKey: string, docs: SkillDocument[], show: (docs: SkillDocument[]) => void) {
  const reads = docs.some((d) => d.status === "reading");
  const latest = useRef(show);
  useEffect(() => {
    latest.current = show;
  });
  useEffect(() => {
    if (!reads) return;
    const timer = window.setInterval(
      () => void skillsApi.documents(projectKey).then((all) => latest.current(all)).catch(() => undefined),
      READING,
    );
    return () => window.clearInterval(timer);
  }, [projectKey, reads]);
}

/** Files that go along with the next message. One is sent after the other, in their order. */
export function useAdded(projectKey: string) {
  const [added, setAdded] = useState<Added[]>([]);
  const count = useRef(0);
  const line = useRef(Promise.resolve());
  const gone = useRef(new Set<number>());

  const change = (key: number, more: Partial<Added>) =>
    setAdded((now) => now.map((a) => (a.key === key ? { ...a, ...more } : a)));

  async function send(key: number, file: File) {
    if (gone.current.has(key)) return;
    try {
      const doc = await skillsApi.addDocument(projectKey, file);
      if (gone.current.has(key)) await skillsApi.removeDocument(projectKey, doc.id);
      else change(key, { doc });
    } catch (e) {
      change(key, { problem: (e as Error).message });
    }
  }

  useReading(
    projectKey,
    added.flatMap((a) => a.doc ?? []),
    (all) => setAdded((now) => now.map((a) => ({ ...a, doc: all.find((d) => d.id === a.doc?.id) ?? a.doc }))),
  );

  return {
    added,
    /** One of them isn't on the server yet. */
    sending: added.some((a) => !a.doc && !a.problem),
    ids: added.flatMap((a) => (a.doc && a.doc.status !== "failed" ? a.doc.id : [])),
    add(files: File[]) {
      const given = files.map((file) => ({ key: count.current++, name: file.name, problem: cantRead(file.name), file }));
      setAdded((now) => [...now, ...given.map(({ key, name, problem }) => ({ key, name, problem }))]);
      for (const g of given) if (!g.problem) line.current = line.current.then(() => send(g.key, g.file));
    },
    /** Not wanted after all: it doesn't stay with the project either. */
    remove(a: Added) {
      gone.current.add(a.key);
      setAdded((now) => now.filter((x) => x.key !== a.key));
      if (a.doc) void skillsApi.removeDocument(projectKey, a.doc.id).catch(() => undefined);
    },
    /** They went with the message. */
    clear: () => setAdded([]),
  };
}

/** Files dropped anywhere on the page. True while someone holds them over it. */
export function useDrop(onFiles: ((files: File[]) => void) | null): boolean {
  const [over, setOver] = useState(false);
  const take = useRef(onFiles);
  useEffect(() => {
    take.current = onFiles;
  });
  useEffect(() => {
    const files = (e: DragEvent) => take.current !== null && (e.dataTransfer?.types.includes("Files") ?? false);
    const onOver = (e: DragEvent) => {
      if (!files(e)) return;
      e.preventDefault();
      setOver(true);
    };
    const onLeave = (e: DragEvent) => !e.relatedTarget && setOver(false); // out of the window
    const onDrop = (e: DragEvent) => {
      setOver(false);
      if (!files(e)) return;
      e.preventDefault();
      take.current?.([...(e.dataTransfer?.files ?? [])]);
    };
    document.addEventListener("dragover", onOver);
    document.addEventListener("dragleave", onLeave);
    document.addEventListener("drop", onDrop);
    return () => {
      document.removeEventListener("dragover", onOver);
      document.removeEventListener("dragleave", onLeave);
      document.removeEventListener("drop", onDrop);
    };
  }, []);
  return over;
}

export function DropHere() {
  return (
    <div className="kb-over" aria-hidden="true">
      <div>
        <div>
          <Icon name="up" size={26} />
          <b>Drop all your files here</b>
          <span>Word, PDF, HTML, Markdown, text or pictures</span>
        </div>
      </div>
    </div>
  );
}

/** What opens when someone clicks on "Add files". */
export function useChoose(onFiles: (files: File[]) => void) {
  const ref = useRef<HTMLInputElement>(null);
  const input = (
    <input
      ref={ref}
      type="file"
      multiple
      hidden
      accept={KINDS.join(",")}
      aria-label="Files"
      onChange={(e) => {
        onFiles([...(e.target.files ?? [])]);
        e.target.value = "";
      }}
    />
  );
  return { input, choose: () => ref.current?.click() };
}

function says({ doc, problem }: Added): string {
  if (problem) return problem;
  if (!doc) return "Uploading…";
  if (doc.status === "reading") return "LUMINA reads it…";
  if (doc.status === "scanned") return "Pages from a scanner: the model reads them";
  return missingOf(doc) || factsOf(doc) || "Ready";
}

export function Chips({ added, onRemove }: { added: Added[]; onRemove: (a: Added) => void }) {
  if (!added.length) return null;
  return (
    <div className="kb-chips" role="list" aria-label="Files that go along">
      {added.map((a) => (
        <span key={a.key} role="listitem" className={a.problem || a.doc?.status === "failed" ? "kb-chip bad" : "kb-chip"}>
          <i>{kindOf(a.name)}</i>
          <span>
            <b title={a.name}>{a.name}</b>
            <small>{says(a)}</small>
          </span>
          <button type="button" aria-label={`Take out ${a.name}`} onClick={() => onRemove(a)}>
            <Icon name="x" size={14} />
          </button>
        </span>
      ))}
    </div>
  );
}
