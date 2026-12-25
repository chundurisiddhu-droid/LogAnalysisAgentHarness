import { useState } from "react";
import { Link } from "react-router-dom";
import { AGENT_LABELS, api, type DeleteMode, type Investigation } from "../api";
import { fmtBytes, fmtWhen } from "../format";
import { useShell } from "./AppShell";
import { useDeleteInvestigation } from "./DeleteInvestigation";
import { GraphLine } from "./GraphLine";
import { StatusChip } from "./InvestigationsTable";
import type { Run } from "../trace";
import { Menu } from "./Menu";
import { CancelDialog, useMayRedirect } from "./Redirect";
import { ReportLink } from "./ReportLink";
import { RunAgainDialog, RunMenu, whyNotAgain } from "./Runs";
import { ShellHeader } from "./ShellHeader";

const ACTIVE = new Set(["queued", "running", "waiting"]);

interface Action {
  label: string;
  title?: string;
  disabled?: boolean;
  run: () => void;
}

/** What can be done with the run now: cancel it, try it again, run the investigation again from the
 * start, or add a fault tree. */
function useRunActions(inv: Investigation, now: Run, reload: () => void) {
  const mayRedirect = useMayRedirect(inv);
  const [asking, setAsking] = useState(false);
  const [again, setAgain] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const actions: Action[] = [];
  if (inv.status === "running" && now.cancelling) {
    actions.push({ label: "Cancelling…", disabled: true, run: () => undefined });
  } else if (ACTIVE.has(inv.status)) {
    actions.push({
      label: "Cancel turn",
      title: "Ends this turn without a report",
      // Only while it works is there something to lose. Who may not cancel gets the reason at once.
      run: () => (inv.status === "running" && mayRedirect ? setAsking(true) : run(() => api.cancel(inv.id))),
    });
  } else if (inv.status === "preparing") {
    actions.push({ label: "Cancel", run: () => run(() => api.cancel(inv.id)) });
  }
  if ((inv.status === "failed" || inv.status === "cancelled") && !inv.files_deleted_at) {
    actions.push({ label: "Try again", run: () => run(() => api.retry(inv.id, null)) });
  }
  const several = (inv.runs?.length ?? 0) > 1; // then it is in the menu with the runs
  const ended = !ACTIVE.has(inv.status) && inv.status !== "preparing";
  if (ended && !several && !inv.test_run && whyNotAgain(inv) === null) {
    actions.push({
      label: "Run again",
      title: "Investigates the same ticket and files again, from the start, with a model you pick",
      run: () => setAgain(true),
    });
  }
  if (
    inv.agent === "rca" &&
    !inv.test_run &&
    !inv.files_deleted_at &&
    ended
  ) {
    actions.push({
      label: "Add FTA",
      title:
        "Adds a fault tree: the next turn builds it from what the agent found, and the next report is RCA + FTA. This can't be undone.",
      run: () => {
        if (window.confirm("Add a fault tree (FTA) to this investigation? It becomes RCA + FTA for good.")) {
          run(() => api.addFta(inv.id, null));
        }
      },
    });
  }
  const dialog = again ? (
    <RunAgainDialog inv={inv} onClose={() => setAgain(false)} />
  ) : asking && inv.status === "running" ? (
    <CancelDialog
      onClose={() => setAsking(false)}
      onStop={() => {
        setAsking(false);
        if (!now.stop) run(() => api.stopAndReport(inv.id));
      }}
      onCancel={() => {
        setAsking(false);
        run(() => api.cancel(inv.id));
      }}
    />
  ) : null;
  return { actions, busy, error, dialog, again: () => setAgain(true) };
}

/** The one row on top of an investigation (Siddhu, 23 Dec: the conversation gets the height).
 * Title, status, report and the run's buttons are in it; what is needed less often is in "…". */
export function InvestigationHeader({
  inv,
  run,
  reload,
  starting,
  panel,
  togglePanel,
  onDeleted,
}: {
  inv: Investigation;
  /** What the agent does now. */
  run: Run;
  reload: () => void;
  /** The start screen is shown: it has the status and the buttons itself. */
  starting: boolean;
  panel: boolean;
  togglePanel: () => void;
  onDeleted: (mode: DeleteMode, onlyRun: boolean) => void;
}) {
  const { sidebar, toggleSidebar } = useShell();
  const { actions: all, busy, error, dialog, again } = useRunActions(inv, run, reload);
  const actions = starting ? [] : all;
  const del = useDeleteInvestigation(inv, onDeleted, true);
  const source = inv.ticket_key ?? (inv.file_count ? "Local files" : "No ticket");
  const rest = `${inv.project_name} · ${AGENT_LABELS[inv.agent]} · ${inv.started_by}, ${fmtWhen(inv.created_at)}`;
  return (
    <>
      <ShellHeader sidebar={sidebar} toggleSidebar={toggleSidebar} slim>
        <div className="ph-h">
          <h1 className="ph-t" title={inv.title}>
            {inv.title}
          </h1>
          <div className="ph-s" title={`${source} · ${rest}`}>
            {inv.ticket_url?.startsWith("http") ? (
              <a href={inv.ticket_url} title={`Open ${source} in the tracker`}>
                {source}
              </a>
            ) : (
              <b>{source}</b>
            )}{" "}
            · {rest}
          </div>
        </div>
        {!starting && <StatusChip status={inv.status} />}
        {inv.report_version && (
          <ReportLink className="ebtn red" id={inv.id} version={inv.report_version}>
            Report v{inv.report_version}
          </ReportLink>
        )}
        <RunMenu inv={inv} again={again} />
        {actions.map((a) => (
          <button key={a.label} type="button" className="ebtn roomy" disabled={busy || a.disabled} title={a.title} onClick={a.run}>
            {a.label}
          </button>
        ))}
        {!starting && (
          <button
            type="button"
            className="ebtn icon"
            aria-label={panel ? "Hide the side panel" : "Show the side panel"}
            title={panel ? "Hide the side panel" : "Show the side panel: plan, notes, files and cost"}
            aria-expanded={panel}
            aria-controls="side-panel"
            onClick={togglePanel}
          >
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="M3 5h18v14H3zM15 5v14" />
            </svg>
            <span className="roomy">{panel ? "Hide panel" : "Show panel"}</span>
          </button>
        )}
        <Menu
          label="More actions"
          className="ebtn icon"
          button={
            <svg width="17" height="17" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <circle cx="5" cy="12" r="2" />
              <circle cx="12" cy="12" r="2" />
              <circle cx="19" cy="12" r="2" />
            </svg>
          }
        >
          {/* In a narrow window these leave the row, so they are here too. */}
          {actions.map((a) => (
            <button key={a.label} type="button" className="mn-i tight" disabled={busy || a.disabled} title={a.title} onClick={a.run}>
              {a.label}
            </button>
          ))}
          <Link
            className="mn-i"
            to={`/projects/${inv.project_key}/ask${inv.file_count && !inv.files_deleted_at ? `?investigation=${inv.id}` : ""}`}
          >
            Ask the code
          </Link>
          <button type="button" className="mn-i" disabled={del.why !== null} onClick={del.ask}>
            Delete
            {del.why && <small>{del.why}</small>}
          </button>
          <dl className="mn-d">
            <dt>Started</dt>
            <dd>
              {fmtWhen(inv.created_at)} by {inv.started_by}
              {inv.started_via === "mcp" && " via MCP"}
            </dd>
            <dt>Model</dt>
            <dd>{inv.model_name}</dd>
            <dt>Input</dt>
            <dd>{inv.file_count ? `${inv.file_count} files, ${fmtBytes(inv.input_bytes)}` : "no log files"}</dd>
            <dt>Code</dt>
            <dd>
              <GraphLine graph={inv.graph} />
            </dd>
          </dl>
        </Menu>
      </ShellHeader>
      {error && (
        <div className="inv-error" role="alert">
          {error}
        </div>
      )}
      {dialog}
      {del.dialog}
    </>
  );
}
