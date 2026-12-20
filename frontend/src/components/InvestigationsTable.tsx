import { Link } from "react-router-dom";
import { AGENT_LABELS, type InvestigationBrief, type InvestigationStatus } from "../api";
import { fmtBytes, fmtWhen } from "../format";
import { LabelChip } from "./LabelChip";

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
  empty,
}: {
  items: InvestigationBrief[];
  showProject?: boolean;
  empty: string;
}) {
  if (!items.length) return <div className="empty">{empty}</div>;
  return (
    <div className="ecard tbox">
      <table className="et">
        <thead>
          <tr>
            <th scope="col">Investigation</th>
            <th scope="col">Status</th>
            <th scope="col">Root cause</th>
            {showProject && <th scope="col">Project</th>}
            <th scope="col">Started by</th>
            <th scope="col">Started</th>
            <th scope="col">Agent</th>
            <th scope="col" className="num">
              Inputs
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((i) => (
            <tr key={i.id}>
              <th scope="row">
                <Link to={`/investigations/${i.id}`} className="inv-link">
                  <span className="mono">{i.ticket_key ?? "Local"}</span>
                  <span>{i.title}</span>
                </Link>
              </th>
              <td>
                <StatusChip status={i.status} />
              </td>
              <td className="rc-cell">
                {i.root_cause_label ? (
                  <Link to={`/investigations/${i.id}/report/${i.report_version}`} className="rc-link">
                    <LabelChip label={i.root_cause_label} />
                    <span title={i.root_cause ?? ""}>{i.root_cause}</span>
                    <span className="mono muted">v{i.report_version}</span>
                  </Link>
                ) : (
                  <span className="muted">No report yet</span>
                )}
              </td>
              {showProject && <td>{i.project_name}</td>}
              <td>{i.started_by}</td>
              <td className="mono">{fmtWhen(i.created_at)}</td>
              <td>
                <span className="tag-ag">{AGENT_LABELS[i.agent]}</span>
              </td>
              <td className="num mono">
                {i.file_count} · {fmtBytes(i.input_bytes)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
