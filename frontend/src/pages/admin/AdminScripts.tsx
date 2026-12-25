import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { scriptsApi, type ApprovalStatus, type ScriptApproval } from "../../api";
import { Tabs } from "../../components/Tabs";
import { fmtBytes, fmtWhen, inText } from "../../format";
import { useAsync } from "../../useAsync";
import { useAdminHome } from "./AdminLayout";

const STATUS: Record<ApprovalStatus, { cls: string; text: string }> = {
  pending: { cls: "warn", text: "Waiting" },
  approved: { cls: "ok", text: "Approved" },
  rejected: { cls: "fail", text: "Rejected" },
};

export function ScriptTabs() {
  return (
    <Tabs
      label="Parts of this page"
      tabs={[
        { to: "/admin/scripts", name: "Approvals" },
        { to: "/admin/scripts/sandbox", name: "Where scripts run" },
      ]}
    />
  );
}

function where(s: ScriptApproval) {
  return s.scope === "global" ? "All projects" : (s.project_name ?? s.project_key ?? "A project");
}

function Detail({ id, onDecided }: { id: string; onDecided: () => void }) {
  const s = useAsync(() => scriptsApi.get(id), [id]);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setReason("");
    setError(null);
  }, [id]);

  async function decide(approve: boolean) {
    setBusy(true);
    setError(null);
    try {
      if (approve) await scriptsApi.approve(id, reason);
      else await scriptsApi.reject(id, reason);
      s.reload();
      onDecided();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const v = s.data;
  return (
    <section className="card sa-detail" aria-label="Script">
      {s.error && <div className="error">{s.error}</div>}
      {v && (
        <>
          <div className="gm-dh">
            <div>
              <h2 className="mono" style={{ fontSize: 15 }}>
                {v.path}
              </h2>
              <p className="gm-sub">
                {where(v)} · {fmtBytes(v.bytes)} · SHA-256 <span className="mono">{v.sha256.slice(0, 12)}</span>
              </p>
            </div>
            <span className={`tag ${STATUS[v.status].cls}`}>{STATUS[v.status].text}</span>
          </div>
          <p className="sa-meta">
            Added by {v.requested_by}, {inText(v.requested_at)}.{" "}
            {v.in_live ? "In the live version. " : v.in_draft ? "Not live yet. " : "No longer used. "}
            {v.decided_at && (
              <>
                {v.status === "approved" ? "Approved" : "Rejected"} by {v.decided_by}, {inText(v.decided_at)}
                {v.reason && <>: “{v.reason}”</>}.
              </>
            )}{" "}
            {v.scope === "global" ? (
              <Link to="/admin/skills?show=script">All scripts for all projects</Link>
            ) : (
              v.project_key && <Link to={`/admin/projects/${v.project_key}/skills?show=script`}>All scripts of the project</Link>
            )}
          </p>
          <pre className="gm-pre" aria-label={`Contents of ${v.path}`}>
            {v.content ?? ""}
          </pre>
          <div className="sa-actions">
            <label className="field">
              {v.status === "pending" ? "Reason (needed to reject)" : "Reason"}
              <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Shown to the Project Admin" />
            </label>
            {v.status !== "approved" && (
              <button className="btn pri" disabled={busy} onClick={() => decide(true)}>
                Approve
              </button>
            )}
            {v.status !== "rejected" && (
              <button className="btn danger" disabled={busy || !reason.trim()} onClick={() => decide(false)}>
                Reject
              </button>
            )}
          </div>
          <p className="muted" style={{ margin: 0, fontSize: 12.5 }}>
            An approval is for exactly this content. If the file changes, the new content waits
            for approval again. Scripts run in the Python sandbox, with no network, and can't change the
            files of the investigation.
          </p>
          {error && <div className="error">{error}</div>}
        </>
      )}
    </section>
  );
}

/** /admin/scripts: the Python scripts of all projects, and which of them may run. */
export function AdminScripts() {
  const [filter, setFilter] = useState<ApprovalStatus | "">("");
  const list = useAsync(() => scriptsApi.list(filter || undefined), [filter]);
  const [pick, setPick] = useState<string | null>(null);
  const { reload } = useAdminHome();
  const rows = useMemo(() => {
    const order: Record<ApprovalStatus, number> = { pending: 0, rejected: 1, approved: 2 };
    return [...(list.data ?? [])].sort(
      (a, b) => order[a.status] - order[b.status] || b.requested_at.localeCompare(a.requested_at),
    );
  }, [list.data]);
  const waiting = rows.filter((r) => r.status === "pending").length;

  useEffect(() => {
    if (rows.length && !rows.some((r) => r.id === pick)) setPick(rows[0].id);
  }, [rows, pick]);

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Python scripts</h1>
          <p>
            A script runs only after a LUMINA Admin read and approved it.{" "}
            {waiting > 0 ? `${waiting} waiting.` : "Nothing is waiting."}
          </p>
        </div>
        <div className="filters">
          <label className="field">
            Show
            <select value={filter} onChange={(e) => setFilter(e.target.value as ApprovalStatus | "")}>
              <option value="">All</option>
              <option value="pending">Waiting</option>
              <option value="approved">Approved</option>
              <option value="rejected">Rejected</option>
            </select>
          </label>
        </div>
      </div>
      <ScriptTabs />
      {list.error && <div className="error">{list.error}</div>}
      <div className="sa-grid">
        <div className="card scroll sa-list">
          {rows.length === 0 ? (
            <div className="gm-empty">
              <b>No scripts {filter ? "with this status" : "yet"}</b>
              <p>
                When a Project Admin, or you, adds a Python script to the skills and instructions, it shows
                here. The ones you add yourself are approved right away.
              </p>
            </div>
          ) : (
            <table className="t">
              <thead>
                <tr>
                  <th>Script</th>
                  <th>Where</th>
                  <th>Added by</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className={r.id === pick ? "on" : ""} onClick={() => setPick(r.id)}>
                    <th className="long wide">
                      <button className="gm-pick mono" style={{ fontWeight: 600, fontSize: 13 }} onClick={() => setPick(r.id)}>
                        {r.path.replace(/^scripts\//, "")}
                      </button>
                    </th>
                    <td>{where(r)}</td>
                    <td>
                      {r.requested_by}
                      <div className="muted nowrap" style={{ fontSize: 12 }}>
                        {fmtWhen(r.requested_at)}
                      </div>
                    </td>
                    <td>
                      <span className={`tag ${STATUS[r.status].cls}`}>{STATUS[r.status].text}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        {pick ? <Detail
            id={pick}
            onDecided={() => {
              list.reload();
              reload();
            }}
          /> : <div />}
      </div>
    </>
  );
}
