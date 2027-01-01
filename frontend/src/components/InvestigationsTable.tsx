import { Link } from "react-router-dom";
import { type InvestigationBrief, type InvestigationStatus } from "../api";
import { fmtWhen } from "../format";
import { openId, runsText, startOf, statusOf } from "../runs";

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
            {showProject && <th scope="col">Project</th>}
            <th scope="col">Started by</th>
            <th scope="col">Started</th>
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
              {showProject && <td className="long">{i.project_name}</td>}
              <td className="long">{startOf(i).by}</td>
              <td className="mono nowrap when">{fmtWhen(startOf(i).at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
