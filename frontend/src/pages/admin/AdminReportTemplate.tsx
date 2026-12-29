import { useEffect, useRef, useState } from "react";
import {
  reportLayoutsApi,
  type OlderAgent,
  type ReportLayout,
  type ReportLayoutPreview,
  type ReportLayouts,
} from "../../api";
import { ReportFrame } from "../../components/ReportFrame";
import { fmtBytes, fmtWhen } from "../../format";
import { useAsync } from "../../useAsync";

/** Which reports a template can be for. The keys are those of the agents before 0.37: the one flow's
 * reports have the same parts. */
const KINDS: OlderAgent[] = ["rca_fta", "fta", "rca"];
const KIND_TEXT: Record<OlderAgent, string> = {
  rca_fta: "Reports with logs",
  fta: "Reports without logs",
  rca: "Older RCA reports",
};
const OWN = "LUMINA's own layout";

/** /admin/report-template: the HTML template that decides how new reports look (docs/19). */
export function AdminReportTemplate() {
  const saved = useAsync(reportLayoutsApi.list);
  const [page, setPage] = useState<ReportLayouts>();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [previewed, setPreviewed] = useState<{ number: number | null } | null>(null);
  const [confirm, setConfirm] = useState<number | null>(null);

  useEffect(() => setPage(saved.data), [saved.data]);

  async function act(what: () => Promise<ReportLayouts | void>) {
    setBusy(true);
    setError(null);
    try {
      const next = await what();
      if (next) setPage(next);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function download(l: ReportLayout) {
    const url = URL.createObjectURL(await reportLayoutsApi.file(l.number));
    const a = document.createElement("a");
    a.href = url;
    a.download = l.filename;
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
  }

  const layouts = page?.layouts ?? [];
  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Report template</h1>
          <p>
            Your own HTML file decides how reports look. What a report says stays the same, and reports that exist
            keep the look they were made in.
          </p>
        </div>
      </div>
      {(error ?? saved.error) && <div className="error">{error ?? saved.error}</div>}
      {page && (
        <>
          <div className="rt-top">
            <section className="card" aria-labelledby="rt-live">
              <h2 id="rt-live">New reports use</h2>
              {KINDS.map((a) => (
                <LiveRow
                  key={a}
                  agent={a}
                  live={page.live[a] ?? null}
                  layouts={layouts}
                  busy={busy}
                  onSet={(n) => act(() => reportLayoutsApi.setLive(a, n))}
                />
              ))}
            </section>
            <Upload
              onSaved={(l) => {
                saved.reload();
                setPreviewed({ number: l.number });
              }}
            />
          </div>
          <section className="card scroll" aria-label="Templates">
            <table className="t">
              <thead>
                <tr>
                  <th scope="col">Template</th>
                  <th scope="col">Uploaded</th>
                  <th scope="col">Live for</th>
                  <th scope="col">Reports</th>
                  <th scope="col">Notes</th>
                  <th scope="col">
                    <span className="sr">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {layouts.map((l) => (
                  <tr key={l.number}>
                    <th scope="row">
                      {l.number} · {l.filename}
                      <div className="muted rt-small">{fmtBytes(l.size)}</div>
                    </th>
                    <td>
                      {fmtWhen(l.created_at)} by {l.uploaded_by}
                    </td>
                    <td>
                      <LiveFor agents={l.live_for} />
                    </td>
                    <td>{l.reports}</td>
                    <td className="rt-notes">
                      <Notes layout={l} />
                    </td>
                    <td className="rt-acts">
                      <button className="lk" onClick={() => setPreviewed({ number: l.number })}>
                        Preview
                      </button>
                      <button className="lk" disabled={busy} onClick={() => act(() => download(l))}>
                        Download
                      </button>
                      {!l.live_for.length &&
                        (confirm === l.number ? (
                          <>
                            <button
                              className="lk red"
                              disabled={busy}
                              onClick={() => act(() => reportLayoutsApi.remove(l.number))}
                            >
                              Delete for good
                            </button>
                            <button className="lk" onClick={() => setConfirm(null)}>
                              Keep
                            </button>
                          </>
                        ) : (
                          <button className="lk" onClick={() => setConfirm(l.number)}>
                            Delete
                          </button>
                        ))}
                    </td>
                  </tr>
                ))}
                <tr>
                  <th scope="row">
                    {OWN}
                    <div className="muted rt-small">Comes with every release</div>
                  </th>
                  <td>
                    <span className="muted">-</span>
                  </td>
                  <td>
                    <LiveFor agents={KINDS.filter((a) => page.live[a] == null)} />
                  </td>
                  <td>
                    <span className="muted">-</span>
                  </td>
                  <td className="rt-notes">Used when no template is chosen, or when one fails on a report.</td>
                  <td className="rt-acts">
                    <button className="lk" onClick={() => setPreviewed({ number: null })}>
                      Preview
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </section>
        </>
      )}
      {previewed && <Preview number={previewed.number} onClose={() => setPreviewed(null)} />}
    </>
  );
}

function LiveFor({ agents }: { agents: OlderAgent[] }) {
  if (!agents.length) return <span className="muted">-</span>;
  return (
    <span className="rt-live">
      {agents.map((a) => (
        <span key={a} className="tag ok">
          {KIND_TEXT[a]}
        </span>
      ))}
    </span>
  );
}

function Notes({ layout }: { layout: ReportLayout }) {
  const { warnings, leaves_out: out } = layout;
  if (!warnings.length && !out.length) return <span className="muted">Shows every section</span>;
  return (
    <ul>
      {out.length > 0 && <li>Doesn't show: {out.join(", ")}</li>}
      {warnings.map((w) => (
        <li key={w}>{w}</li>
      ))}
    </ul>
  );
}

function LiveRow({
  agent,
  live,
  layouts,
  busy,
  onSet,
}: {
  agent: OlderAgent;
  live: number | null;
  layouts: ReportLayout[];
  busy: boolean;
  onSet: (number: number | null) => void;
}) {
  const [chosen, setChosen] = useState(live);
  // Follows a new live template while rendering, not in an effect: that also ran just after the row
  // came up, and could take back a choice made at once.
  const [shown, setShown] = useState(live);
  if (shown !== live) {
    setShown(live);
    setChosen(live);
  }
  return (
    <div className="rt-row">
      <label className="field">
        {KIND_TEXT[agent]}
        <select value={chosen ?? ""} onChange={(e) => setChosen(e.target.value ? Number(e.target.value) : null)}>
          <option value="">{OWN}</option>
          {layouts.map((l) => (
            <option key={l.number} value={l.number}>
              {l.number} · {l.filename}
            </option>
          ))}
        </select>
      </label>
      <button
        className="btn pri"
        aria-label={`Make live for: ${KIND_TEXT[agent]}`}
        disabled={busy || chosen === live}
        onClick={() => onSet(chosen)}
      >
        {chosen === live ? "Live" : "Make live"}
      </button>
    </div>
  );
}

function Upload({ onSaved }: { onSaved: (layout: ReportLayout) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [problems, setProblems] = useState<{ file: string; errors: string[] } | null>(null);
  const [saved, setSaved] = useState<ReportLayout | null>(null);

  async function send(file: File) {
    setBusy(true);
    setProblems(null);
    setSaved(null);
    try {
      const done = await reportLayoutsApi.upload(file);
      if (done.layout) {
        setSaved(done.layout);
        onSaved(done.layout);
      } else setProblems({ file: file.name, errors: done.errors });
    } catch (e) {
      setProblems({ file: file.name, errors: [(e as Error).message] });
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  return (
    <section className="card" aria-labelledby="rt-up">
      <h2 id="rt-up">Upload a template</h2>
      <p>
        One HTML file with LUMINA's fields in it, such as <code>{"{{ summary | rich }}"}</code>. LUMINA tries it on
        made-up reports first. It isn't used until you make it live. The fields are
        listed in <code>docs/19-report-template.md</code> of LUMINA's repository.
      </p>
      <input
        ref={input}
        type="file"
        accept=".html,.htm,.j2,.jinja"
        aria-label="Template file"
        disabled={busy}
        onChange={(e) => e.target.files?.[0] && void send(e.target.files[0])}
      />
      {busy && <p role="status">Trying it on made-up reports…</p>}
      {saved && (
        <p role="status">
          <span className="tag ok">Saved</span> {saved.filename} is template {saved.number}. Make it live when the
          preview looks right.
        </p>
      )}
      {problems && (
        <div role="alert">
          <p className="error">{problems.file} was not saved:</p>
          <ul className="rt-errors">
            {problems.errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

/** A made-up report that fills the window, as readers would see it. */
function Preview({ number, onClose }: { number: number | null; onClose: () => void }) {
  const [agent, setAgent] = useState<OlderAgent>("rca_fta");
  const [small, setSmall] = useState(false);
  const shown = useAsync<ReportLayoutPreview>(
    () => reportLayoutsApi.preview(number, agent, small),
    [number, agent, small],
  );
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="rt-prev" role="dialog" aria-modal="true" aria-label="Preview">
      <div className="rt-prev-h">
        <strong>Preview: {number === null ? OWN : `template ${number}`}</strong>
        <span className="muted">Everything in it is made up.</span>
        <label className="toggle">
          Sample
          <select value={agent} onChange={(e) => setAgent(e.target.value as OlderAgent)}>
            {KINDS.map((a) => (
              <option key={a} value={a}>
                {KIND_TEXT[a]}
              </option>
            ))}
          </select>
        </label>
        <label className="toggle">
          <input type="checkbox" checked={small} onChange={(e) => setSmall(e.target.checked)} />
          Only what every report has
        </label>
        <button className="btn" autoFocus onClick={onClose}>
          Close
        </button>
      </div>
      {shown.error && <div className="error pad">{shown.error}</div>}
      {shown.data && <ReportFrame title="Preview" html={shown.data.html} scripts={shown.data.scripts} />}
    </div>
  );
}
