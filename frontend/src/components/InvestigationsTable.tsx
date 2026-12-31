import { Link } from "react-router-dom";
import { AGENT_LABELS, type InvestigationBrief, type InvestigationStatus } from "../api";
import { fmtBytes, fmtWhen } from "../format";
import { openId, runsText, startOf, statusOf } from "../runs";
import { DeleteInvestigation } from "./DeleteInvestigation";
import { LabelChip } from "./LabelChip";
import { ReportLink } from "./ReportLink";

export const STATUS_LABELS: Record<InvestigationStatus, string> = {
  preparing: "Preparing files",
  queued: "Queued",
  running: "Running",
  waiting: "Waiting for answer",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
};

const STATUS_CHIP: Record<InvestigationStatus, string> = {
  preparing: "warn",
  queued: "old",
  running: "ok",
  waiting: "warn",
  completed: "ok",
  failed: "fail",
  cancelled: "old",
};

export function StatusChip({ status }: { status: InvestigationStatus }) {
  return <span className={`chip ${STATUS_CHIP[status]}`}>{STATUS_LABELS[status]}</span>;
}

/** A list of investigations. Only its own box scrolls. */
export function InvestigationsTable({
  items,
  showProject = true,
  short = false,
  empty,
  onDeleted,
}: {
  items: InvestigationBrief[];
  showProject?: boolean;
  /** Without the root cause, the agent and the inputs, and so without *Delete*: everywhere but on a project's page. */
  short?: boolean;
  empty: string;
  /** Given: people can delete the investigations they started from the list. */
  onDeleted?: () => void;
}) {
  if (!items.length) return <div className="empty">{empty}</div>;
  return (
    <div className="ecard tbox">
      <table className="et">
        <thead>
          <tr>
            <th scope="col">Investigation</th>
            <th scope="col">Status</th>
            {!short && <th scope="col">Root cause</th>}
            {showProject && <th scope="col">Project</th>}
            <th scope="col">Started by</th>
            <th scope="col">Started</th>
            {!short && <th scope="col">Agent</th>}
            {!short && (
              <th scope="col" className="num">
                Inputs
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {items.map((i) => (
            <tr key={i.id}>
              <th scope="row">
                <Link to={`/investigations/${openId(i)}`} className="inv-link">
                  <span className="mono">
                    {i.ticket_key ?? "Local"}
                    {i.run_group && (
                      <span className="ra-tag" title="Investigated more than once, for example with another model">
                        {runsText(i)}
                      </span>
                    )}
                  </span>
                  <span>{i.title}</span>
                </Link>
              </th>
              <td>
                <StatusChip status={statusOf(i)} />
              </td>
              {!short && (
                <td className="rc-cell">
                  {i.root_cause_label && i.report_version ? (
                    <ReportLink id={i.id} version={i.report_version} className="rc-link">
                      <LabelChip label={i.root_cause_label} />
                      <span title={i.root_cause ?? ""}>{i.root_cause}</span>
                      <span className="mono muted nowrap">
                        {i.run_group ? `run ${i.run_number}` : `v${i.report_version}`}
                      </span>
                    </ReportLink>
                  ) : (
                    <span className="muted">No report yet</span>
                  )}
                </td>
              )}
              {showProject && <td className="long">{i.project_name}</td>}
              <td className="long">{startOf(i).by}</td>
              <td className="mono nowrap when">{fmtWhen(startOf(i).at)}</td>
              {!short && (
                <>
                  <td>
                    <span className="tag-ag">{AGENT_LABELS[i.agent]}</span>
                  </td>
                  <td className="num mono">
                    {i.file_count} ·{" "}
                    {i.files_deleted_at ? (
                      <span className="muted" title={`Log files deleted ${fmtWhen(i.files_deleted_at)} by ${i.files_deleted_by}`}>
                        deleted
                      </span>
                    ) : (
                      fmtBytes(i.input_bytes)
                    )}
                    {onDeleted && <DeleteInvestigation inv={i} onDeleted={onDeleted} />}
                  </td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
