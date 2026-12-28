import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { setupApi, type InvestigationBrief, type SetupPage, type SetupScope } from "../../api";
import { fmtWhen } from "../../format";
import { useAsync } from "../../useAsync";
import { LabelChip } from "../LabelChip";

const ranWith = (source: string) =>
  source.startsWith("v")
    ? `Version ${source.slice(1)}`
    : source.startsWith("the skill")
      ? `The live version and ${source}`
      : source === "live"
        ? "The live version"
        : "Changes that were not live";

/** Runs a copy of a past investigation with changes that are not live yet. */
export function TestRuns({
  scope,
  page,
  reload,
}: {
  scope: SetupScope;
  page: SetupPage;
  reload: () => void;
}) {
  const [q, setQ] = useState("");
  const cands = useAsync(() => setupApi.candidates(scope, q), [scope, q]);
  const [pick, setPick] = useState<InvestigationBrief | null>(null);
  const [source, setSource] = useState(page.has_draft ? "draft" : "live");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const running = page.test_runs.some((t) => ["queued", "running", "preparing"].includes(t.status));
  useEffect(() => {
    if (!running) return;
    const t = setInterval(reload, 4000);
    return () => clearInterval(t);
  }, [running, reload]);

  async function start() {
    if (!pick) return;
    setBusy(true);
    setError(null);
    try {
      await setupApi.startTestRun(scope, pick.id, source);
      reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="as-tests">
      <div className="card as-test-new">
        <h2>Try it on a past investigation</h2>
        <p className="muted" style={{ margin: 0, fontSize: 13 }}>
          LUMINA runs a copy of the investigation with what you pick, so that you can compare the two root causes
          before your changes go live. The copy is a test run: it isn't in the lists or the numbers.
        </p>
        <div className="as-test-form">
          <label className="field">
            Find an investigation
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ticket, title, root cause…" />
          </label>
          <label className="field">
            Run with
            <select value={source} onChange={(e) => setSource(e.target.value)}>
              {page.has_draft && <option value="draft">The changes that are not live yet</option>}
              {page.live_number !== null && <option value="live">The live version ({page.live_number})</option>}
              {page.versions
                .filter((v) => !v.live)
                .map((v) => (
                  <option key={v.number} value={String(v.number)}>
                    Version {v.number}
                  </option>
                ))}
            </select>
          </label>
          <button className="btn pri" disabled={!pick || busy} onClick={start}>
            Start the test run
          </button>
        </div>
        <ul className="as-cands" aria-label="Investigations">
          {(cands.data ?? []).map((c) => (
            <li key={c.id}>
              <label className={`as-cand${pick?.id === c.id ? " on" : ""}`}>
                <input type="radio" name="cand" checked={pick?.id === c.id} onChange={() => setPick(c)} />
                <span className="mono">{c.ticket_key ?? "local"}</span>
                <span className="as-cand-t" title={c.title}>
                  {c.title}
                </span>
                {c.root_cause_label && <LabelChip label={c.root_cause_label} />}
                {scope === "global" && <span className="muted">{c.project_key}</span>}
              </label>
            </li>
          ))}
          {cands.data && cands.data.length === 0 && <li className="muted">No investigations found.</li>}
        </ul>
        {error && <div className="error">{error}</div>}
      </div>
      <div className="card scroll">
        {page.test_runs.length === 0 ? (
          <p className="muted" style={{ padding: "14px 18px", margin: 0 }}>
            No test runs yet.
          </p>
        ) : (
          <table className="t">
            <thead>
              <tr>
                <th>Started</th>
                <th>Ran with</th>
                <th>Original</th>
                <th>Test run</th>
              </tr>
            </thead>
            <tbody>
              {page.test_runs.map((t) => (
                <tr key={t.id}>
                  <td className="nowrap">
                    {fmtWhen(t.created_at)}
                    <div className="muted" style={{ fontSize: 12 }}>{t.started_by}</div>
                  </td>
                  <td>{ranWith(t.source)}</td>
                  <td className="as-rc">
                    {t.of_id ? <Link to={`/investigations/${t.of_id}`}>{t.of_ticket_key ?? t.of_title}</Link> : "—"}
                    <div>
                      {t.of_root_cause_label && <LabelChip label={t.of_root_cause_label} />} {t.of_root_cause ?? ""}
                    </div>
                  </td>
                  <td className="as-rc">
                    <Link to={`/investigations/${t.id}`}>{t.status === "completed" ? "Open" : t.status}</Link>
                    <div>
                      {t.root_cause_label && <LabelChip label={t.root_cause_label} />} {t.root_cause ?? ""}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
