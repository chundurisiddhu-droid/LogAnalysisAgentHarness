import { useEffect, useRef, useState, type ReactNode } from "react";
import { TRACKER_LABELS, api, type FilePick, type FileTree, type Investigation, type Limits, type Project, type Ticket } from "./api";
import { ChooseFiles } from "./components/ChooseFiles";
import { leaves, parsePickKey, pickKey } from "./components/FileTree";
import { TicketDialog, type TicketSelection } from "./components/TicketDialog";
import { uploadStatus, useUploads } from "./useUploads";

/** One upload or attachment that waits in the message box. */
export interface Source {
  key: string;
  name: string;
  size: number;
  /** What it is doing, or how many of its files are ticked. */
  status: string;
  failed: boolean;
  picks: string[];
  /** The missing item of the report it is for. */
  gap?: string;
  /** It worked in this log: the others are compared with it. */
  good: boolean;
  setGood: (good: boolean) => void;
  /** Archives: tick other files in it. */
  choose?: () => void;
  remove: () => void;
}

export interface AddFiles {
  /** Can files be added now? */
  possible: boolean;
  /** The ticket, if it has one: its attachments can be added too. */
  ticketKey: string | null;
  sources: Source[];
  files: FilePick[];
  /** Why the message can't be sent yet, because of the files. */
  wait: string;
  error: string | null;
  fetching: boolean;
  /** Pick files on this computer. */
  upload: (gap?: string, good?: boolean) => void;
  /** Files were dropped on the page. */
  drop: (files: FileList) => void;
  /** Pick attachments of the ticket. */
  fromTicket: (gap?: string, good?: boolean) => void;
  /** They were sent. */
  clear: () => void;
  /** The file input and the open dialog: on the page once. */
  ui: ReactNode;
}

/** Files for an investigation that exists already. They wait here until someone sends a message or an
 * answer: the agent hears with them what they are for. */
export function useAddFiles(inv: Investigation | undefined, project: Project | undefined): AddFiles {
  const mine = useUploads(inv?.project_key);
  const [limits, setLimits] = useState<Limits | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const what = useRef<{ gap?: string; good?: boolean }>({}); // that someone picks files for
  const [chosen, setChosen] = useState<string | null>(null); // the upload whose files are ticked
  const [ticket, setTicket] = useState<Ticket | null>(null);
  // With what each attachment is for, by its id.
  const [selection, setSelection] = useState<(TicketSelection & { of: Record<string, { gap?: string; good?: boolean }> }) | null>(
    null,
  );
  const [marks, setMarks] = useState<Record<string, boolean>>({}); // "Good run" clicked, by the key of the source
  const [dialog, setDialog] = useState<1 | 2 | null>(null);
  const [fetching, setFetching] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function clear() {
    mine.clear();
    setMarks({});
    setSelection(null);
    setTicket(null);
    setDialog(null);
    setChosen(null);
    setError(null);
  }
  // Another investigation on the same page: its message starts without files.
  const of = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (of.current && of.current !== inv?.id) clear();
    of.current = inv?.id ?? of.current;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [inv?.id]);

  // The investigation's folder exists once its first turn is there (backend: turns.prepared).
  const possible = !!inv?.turns.length && !inv.files_deleted_at && project?.status !== "locked";

  async function fromTicket(gap?: string, good?: boolean) {
    if (!inv?.ticket_key || fetching) return;
    setError(null);
    what.current = { gap, good };
    if (ticket && selection) {
      setDialog(1);
      return;
    }
    setFetching(true);
    try {
      // Fresh: someone may have attached a log since the investigation started.
      const [fresh, now] = await Promise.all([
        api.fetchTicket(inv.project_key, inv.ticket_key, true),
        api.limits(),
      ]);
      setTicket(fresh);
      setLimits(now);
      setDialog(1);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setFetching(false);
    }
  }

  const goodRun = (key: string, good = false) => ({
    good: marks[key] ?? good,
    setGood: (on: boolean) => setMarks((m) => ({ ...m, [key]: on })),
  });
  const sources: Source[] = mine.items.map((u) => {
    const root = u.state === "ready" ? u.tree?.tree : undefined;
    const all = root ? leaves(root) : [];
    const used = all.filter((l) => mine.ticks.has(pickKey("upload", u.tree!.id, l.id)));
    const archive = root && root.type !== "file";
    return {
      key: u.localId,
      name: u.name,
      size: archive ? used.reduce((s, l) => s + l.size, 0) : u.size,
      status: !root ? uploadStatus(u) : archive ? ticked(used.length, all.length) : root.locked ? root.why_text : "",
      failed: u.state === "failed" || !!(root && !archive && root.locked),
      picks: used.map((l) => pickKey("upload", u.tree!.id, l.id)),
      gap: u.gap,
      ...goodRun(u.localId, u.good),
      choose: archive ? () => setChosen(u.localId) : undefined,
      remove: () => mine.remove(u),
    };
  });
  for (const [id, tree] of Object.entries(selection?.trees ?? {})) {
    const picks = new Set(selection!.ticks.filter((k) => parsePickKey(k).id === id));
    if (tree.tree && picks.size) sources.push(attachment(tree, picks));
  }

  function attachment(tree: FileTree, picks: Set<string>): Source {
    const all = leaves(tree.tree!);
    const used = all.filter((l) => picks.has(pickKey("attachment", tree.id, l.id)));
    const archive = tree.tree!.type !== "file";
    return {
      key: tree.id,
      name: tree.name,
      size: used.reduce((s, l) => s + l.size, 0),
      status: archive ? ticked(used.length, all.length) : "",
      failed: false,
      picks: [...picks],
      gap: selection!.of[tree.id]?.gap,
      ...goodRun(tree.id, selection!.of[tree.id]?.good),
      choose: archive ? () => setDialog(2) : undefined,
      remove: () =>
        setSelection((s) => {
          const ticks = s!.ticks.filter((k) => parsePickKey(k).id !== tree.id);
          return ticks.length ? { ...s!, ticks, attachmentIds: s!.attachmentIds.filter((a) => a !== tree.id) } : null;
        }),
    };
  }

  const open = mine.items.find((u) => u.localId === chosen);
  const files: FilePick[] = sources.flatMap((s) =>
    s.picks.map((k) => ({ ...parsePickKey(k), gap: s.gap ?? "", ...(s.good && { good_run: true }) })),
  );
  const none = sources.some((s) => !s.failed && !s.picks.length);
  return {
    possible,
    ticketKey: inv?.ticket_key ?? null,
    sources,
    files,
    wait: mine.busy
      ? "The files are on their way. Wait until they are there."
      : sources.some((s) => s.failed)
        ? "Take out the file that can't be used first."
        : none
          ? "Tick files in the archive, or take it out."
          : "",
    error,
    fetching,
    upload: (gap, good) => {
      what.current = { gap, good };
      input.current?.click();
    },
    drop: (list) => mine.add(list),
    fromTicket,
    clear,
    ui: (
      <>
        <input
          ref={input}
          type="file"
          multiple
          hidden
          aria-label="Files to add"
          onChange={(e) => {
            if (e.target.files) mine.add(e.target.files, what.current.gap, what.current.good);
            e.target.value = "";
            what.current = {};
          }}
        />
        {open?.tree && (
          <ChooseFiles
            tree={open.tree}
            name={open.name}
            projectName={inv?.project_name ?? "the project"}
            ticked={mine.ticks}
            onChange={mine.setTicks}
            onClose={() => setChosen(null)}
          />
        )}
        {dialog && ticket && inv && limits && (
          <TicketDialog
            ticket={ticket}
            projectName={inv.project_name}
            trackerLabel={project ? TRACKER_LABELS[project.tracker_type] : "the tracker"}
            ownBytes={mine.items.reduce((s, u) => s + u.size, 0)}
            limits={limits}
            initial={selection}
            startStep={dialog}
            adding={{
              since: inv.created_at,
              bytes: inv.input_bytes,
              used: new Set(
                inv.files.filter((f) => f.source === "attachment").map((f) => pickKey(f.source, f.source_id, f.member)),
              ),
            }}
            onClose={() => setDialog(null)}
            onComplete={(sel, t) => {
              const ids = new Set(sel.ticks.map((k) => parsePickKey(k).id));
              const of = Object.fromEntries([...ids].map((a) => [a, selection?.of[a] ?? what.current]));
              setSelection(ids.size ? { ...sel, of } : null);
              setTicket(t);
              setDialog(null);
            }}
          />
        )}
      </>
    ),
  };
}

function ticked(n: number, all: number) {
  return `${n} of ${all} ${all === 1 ? "file" : "files"}`;
}
