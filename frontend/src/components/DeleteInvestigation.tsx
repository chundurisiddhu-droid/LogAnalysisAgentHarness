import { useEffect, useRef, useState } from "react";
import { api, type DeleteMode, type DeletePlan, type InvestigationBrief } from "../api";
import { count, fmtBytes } from "../format";
import { cleanName, getUserName, useAdminToken } from "../identity";
import { Dialog } from "./Dialog";

const WORKING = new Set(["preparing", "queued", "running"]);

/** Asks what to delete: the log files only, or everything. The plan says how much each frees. */
export function DeleteDialog({
  title,
  load,
  filesGone = false,
  remove,
  onClose,
}: {
  title: string;
  /** What deleting would free, and what is in the way. */
  load: () => Promise<DeletePlan>;
  /** The files are deleted already, so only "everything" is left. */
  filesGone?: boolean;
  /** Deletes, and reports how far it is. ``stopped`` turns true when Stop is pressed. */
  remove: (
    mode: DeleteMode,
    onProgress: (text: string) => void,
    stopped: () => boolean,
  ) => Promise<void>;
  onClose: () => void;
}) {
  const [plan, setPlan] = useState<DeletePlan | null>(null);
  const [mode, setMode] = useState<DeleteMode>(filesGone ? "all" : "files");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState("");
  const stop = useRef(false);
  const [stopping, setStopping] = useState(false);

  useEffect(() => {
    let live = true;
    load().then(
      (p) => live && setPlan(p),
      (e: Error) => live && setError(e.message),
    );
    return () => {
      live = false;
    };
    // The plan is for the selection the dialog was opened with.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function go() {
    setBusy(true);
    setError(null);
    stop.current = false;
    try {
      await remove(mode, setProgress, () => stop.current);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
      setStopping(false);
      setProgress("");
    }
  }

  const n = plan?.investigations ?? 0;
  const several = n + (plan?.skipped.length ?? 0) > 1;
  return (
    <Dialog title={title} onClose={() => !busy && onClose()}>
      {!plan && !error && <p className="muted">Working out how much this frees…</p>}
      {plan && n > 0 && (
        <div className="del-choices" role="radiogroup" aria-label="What to delete">
          <label className={`choice${mode === "files" ? " on" : ""}${filesGone ? " off" : ""}`}>
            <input
              type="radio"
              name="delete-mode"
              checked={mode === "files"}
              disabled={busy || filesGone}
              onChange={() => setMode("files")}
            />
            <span>
              <strong>Delete the log files, keep the {several ? "reports" : "report"}</strong>
              {!filesGone && <> · frees {fmtBytes(plan.files_bytes)}</>}
              <small>
                {filesGone
                  ? "The log files are deleted already."
                  : several
                    ? "The reports, conversations and notes stay, and report links keep working. These investigations can't be continued after that."
                    : "The report, the conversation and the notes stay, and report links keep working. The investigation can't be continued after that."}
              </small>
            </span>
          </label>
          <label className={`choice${mode === "all" ? " on" : ""}`}>
            <input
              type="radio"
              name="delete-mode"
              checked={mode === "all"}
              disabled={busy}
              onChange={() => setMode("all")}
            />
            <span>
              <strong>Delete everything</strong> · frees {fmtBytes(plan.all_bytes)}
              <small>
                {plan.reports > 0
                  ? `${count(plan.reports, "report")} ${plan.reports === 1 ? "goes" : "go"} too, and links to ${
                      plan.reports === 1 ? "it" : "them"
                    } stop working for everyone.`
                  : "Nothing of it stays."}
              </small>
            </span>
          </label>
          <p className="del-note">
            There is no undo.
            {plan.test_runs > 0 &&
              ` ${count(plan.test_runs, "test run")} made from ${several ? "them" : "it"} ${
                plan.test_runs === 1 ? "goes" : "go"
              } with ${mode === "all" ? "it" : "the files"}.`}{" "}
            Files that another investigation also uses stay until that one is deleted.
          </p>
        </div>
      )}
      {plan && plan.skipped.length > 0 && <SkippedList skipped={plan.skipped} will />}
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      {progress && (
        <p className="muted" role="status">
          {progress}
        </p>
      )}
      <div className="dlg-actions">
        {!busy && (
          <button className="btn" onClick={onClose}>
            Keep
          </button>
        )}
        {busy && progress && (
          <button
            className="btn"
            disabled={stopping}
            onClick={() => {
              stop.current = true;
              setStopping(true);
            }}
          >
            {stopping ? "Stopping…" : "Stop"}
          </button>
        )}
        <button className="btn danger" disabled={busy || !plan || n === 0} onClick={go}>
          {busy
            ? "Deleting…"
            : mode === "files"
              ? "Delete the log files"
              : several
                ? `Delete ${count(n, "investigation")}`
                : "Delete everything"}
        </button>
      </div>
    </Dialog>
  );
}

/** What can't be deleted now, and why. */
export function SkippedList({
  skipped,
  will = false,
}: {
  skipped: DeletePlan["skipped"];
  /** Before deleting ("will stay") or after it ("stayed"). */
  will?: boolean;
}) {
  const shown = skipped.slice(0, 5);
  return (
    <div className="del-skipped">
      {count(skipped.length, "investigation")} {will ? "will stay" : "stayed"}:
      <ul>
        {shown.map((s) => (
          <li key={s.id}>
            <strong>{s.title}</strong> {s.reason}
          </li>
        ))}
        {skipped.length > shown.length && <li>and {skipped.length - shown.length} more</li>}
      </ul>
    </div>
  );
}

/** Why this person can't delete the investigation now; null if they can. The server decides. */
export function whyNotDelete(inv: InvestigationBrief, user: string | null, admin: boolean): string | null {
  if (!admin && cleanName(user ?? "").toLowerCase() !== cleanName(inv.started_by).toLowerCase()) {
    return `Only ${inv.started_by}, who started it, or the LUMINA Admin can delete it.`;
  }
  if (WORKING.has(inv.status)) return "It is still working. Cancel it first.";
  return null;
}

/** Deleting one investigation: why this person can't, what opens the dialog, and the dialog. */
export function useDeleteInvestigation(inv: InvestigationBrief, onDeleted: (mode: DeleteMode) => void) {
  const admin = useAdminToken() !== null;
  const [open, setOpen] = useState(false);
  const dialog = open && (
    <DeleteDialog
      title={`Delete ${inv.ticket_key ? `${inv.ticket_key}: ` : ""}${inv.title}?`}
      load={() => api.deletePlan(inv.id)}
      filesGone={Boolean(inv.files_deleted_at)}
      remove={async (mode) => {
        const done = await api.deleteInvestigation(inv.id, mode);
        if (!done.investigations) {
          throw new Error(done.skipped[0]?.reason ?? "It could not be deleted.");
        }
        setOpen(false);
        onDeleted(mode);
      }}
      onClose={() => setOpen(false)}
    />
  );
  return { why: whyNotDelete(inv, getUserName(), admin), ask: () => setOpen(true), dialog };
}

/** Delete in a list: a small link, and nothing for investigations this person can't delete. */
export function DeleteInvestigation({
  inv,
  onDeleted,
}: {
  inv: InvestigationBrief;
  onDeleted: (mode: DeleteMode) => void;
}) {
  const { why, ask, dialog } = useDeleteInvestigation(inv, onDeleted);
  if (why) return null;
  return (
    <>
      <button className="elk" aria-label={`Delete ${inv.ticket_key ?? "Local"} ${inv.title}`} onClick={ask}>
        Delete
      </button>
      {dialog}
    </>
  );
}
