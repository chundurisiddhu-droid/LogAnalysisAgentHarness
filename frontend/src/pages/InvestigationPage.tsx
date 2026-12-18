import { useEffect, useRef } from "react";
import { Link, useParams } from "react-router-dom";
import { AGENT_LABELS, api } from "../api";
import { useShell } from "../components/AppShell";
import { StatusChip } from "../components/InvestigationsTable";
import { fmtBytes, fmtWhen } from "../format";
import { useAsync } from "../useAsync";

const WHY: Record<string, string> = {
  name: "Name rule",
  log: "Looks like a log",
  excl: "Excluded by rule, ticked by hand",
  none: "Ticked by hand",
  later: "Planned for later",
  "": "",
};

/** One investigation. Phase 2 shows its inputs; the run, chat and reports come in phase 3. */
export function InvestigationPage() {
  const { id = "" } = useParams();
  const inv = useAsync(() => api.investigation(id), [id]);
  const preparing = inv.data?.status === "preparing";

  useEffect(() => {
    if (!preparing) return;
    const timer = window.setInterval(inv.reload, 1500);
    return () => window.clearInterval(timer);
  }, [preparing, inv.reload]);

  // Keep the sidebar's list in step when this investigation changes status.
  const { reloadInvestigations } = useShell();
  const status = inv.data?.status;
  const seen = useRef(status);
  useEffect(() => {
    if (status && seen.current && status !== seen.current) reloadInvestigations();
    seen.current = status;
  }, [status, reloadInvestigations]);

  if (!inv.data) {
    return (
      <main className="page">
        {inv.error ? <div className="notice">{inv.error}</div> : <p className="muted">Loading…</p>}
      </main>
    );
  }
  const i = inv.data;
  return (
    <main className="page">
      <div className="page-head">
        <div style={{ minWidth: 0 }}>
          <div className="mono" style={{ fontSize: 13, color: "var(--red)", fontWeight: 500 }}>
            {i.ticket_key ?? "Local files"} · {i.project_name}
          </div>
          <h1>{i.title}</h1>
          <p>
            Started by <strong style={{ color: "var(--ink)" }}>{i.started_by}</strong> ·{" "}
            {fmtWhen(i.created_at)} · <span className="tag-ag">{AGENT_LABELS[i.agent]}</span> ·{" "}
            {i.model_name}
            {i.ticket_url?.startsWith("http") && (
              <>
                {" "}
                · <a href={i.ticket_url}>Open the ticket</a>
              </>
            )}
          </p>
        </div>
        <StatusChip status={i.status} />
      </div>
      <div className="notice" role="status">
        {i.status_detail}
      </div>
      <div className="inv-grid">
        <section className="ecard inv-text" aria-labelledby="h-desc">
          <h2 id="h-desc">Bug description</h2>
          <p>{i.description}</p>
          {i.additional_request && (
            <>
              <h2>Additional request</h2>
              <p>{i.additional_request}</p>
            </>
          )}
          <h2>Comments sent to the agent</h2>
          <p className="muted">
            {i.comment_ids.length ? `${i.comment_ids.length} picked from the ticket` : "None"}
          </p>
        </section>
        <section className="ecard tbox" aria-labelledby="h-files">
          <div className="tbox-h">
            <h2 id="h-files">Input files</h2>
            <span className="muted">
              {i.file_count} files · {fmtBytes(i.input_bytes)} after unpacking
            </span>
          </div>
          <table className="et">
            <thead>
              <tr>
                <th scope="col">File</th>
                <th scope="col">From</th>
                <th scope="col">Why</th>
                <th scope="col" className="num">
                  Size
                </th>
              </tr>
            </thead>
            <tbody>
              {i.files.map((f) => (
                <tr key={f.input_path}>
                  <td className="mono" style={{ wordBreak: "break-all" }}>
                    {f.input_path}
                  </td>
                  <td>
                    {f.source === "attachment" ? "Ticket" : "Upload"} · {f.source_name}
                  </td>
                  <td className="muted">{WHY[f.why] ?? f.why}</td>
                  <td className="num mono">{fmtBytes(f.size)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
      <p className="muted" style={{ margin: 0, fontSize: 13 }}>
        <Link to={`/new?project=${i.project_key}`}>Start another investigation in {i.project_name}</Link>
      </p>
    </main>
  );
}
