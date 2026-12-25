import { useState } from "react";
import { setupApi, type SetupDiff, type SetupPage, type SetupScope } from "../../api";
import { fmtWhen } from "../../format";
import { useAsync } from "../../useAsync";
import { Dialog } from "../Dialog";

function DiffView({ diff }: { diff: SetupDiff }) {
  if (!diff.files.length) return <p className="muted">No differences.</p>;
  return (
    <div className="as-diff">
      {diff.files.map((f) => (
        <section key={f.path}>
          <h3>
            <span className={`tag ${f.status === "added" ? "ok" : f.status === "removed" ? "fail" : "warn"}`}>
              {f.status}
            </span>{" "}
            <span className="mono">{f.path}</span>
          </h3>
          <pre>
            {f.diff
              .replace(/\n$/, "")
              .split("\n")
              .filter((l) => !l.startsWith("---") && !l.startsWith("+++"))
              .map((l, i) => (
                <span key={i} className={l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : l.startsWith("@@") ? "hunk" : ""}>
                  {l}
                </span>
              ))}
            {f.cut && <span className="hunk">… (the rest is cut)</span>}
          </pre>
        </section>
      ))}
    </div>
  );
}

/** The changed lines between two versions, or a version and what is not live yet. */
export function DiffDialog({
  scope,
  old,
  next,
  title,
  onClose,
}: {
  scope: SetupScope;
  old: string;
  next: string;
  title: string;
  onClose: () => void;
}) {
  const diff = useAsync(() => setupApi.diff(scope, old, next), [scope, old, next]);
  return (
    <Dialog title={title} onClose={onClose} wide>
      {diff.error && <div className="error">{diff.error}</div>}
      {diff.data ? <DiffView diff={diff.data} /> : <p className="muted">Loading…</p>}
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
    </Dialog>
  );
}

/** Every version that was live, to go back to one. */
export function Versions({
  scope,
  page,
  onDone,
}: {
  scope: SetupScope;
  page: SetupPage;
  onDone: (p: SetupPage, said: string) => void;
}) {
  const [diff, setDiff] = useState<{ old: string; next: string; title: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function act(run: () => Promise<SetupPage>, said: string) {
    setBusy(true);
    setError(null);
    try {
      onDone(await run(), said);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const none = page.versions.length === 0;
  return (
    <section className="card sv-card" aria-labelledby="sv-h">
      <div className="sv-h">
        <div>
          <h2 id="sv-h">Versions</h2>
          <p>
            {none
              ? "There is none yet. The first one comes when you make something live."
              : "Every time something goes live, LUMINA keeps a version. You can go back at any time."}
          </p>
        </div>
      </div>
      {error && <div className="error sv-err">{error}</div>}
      {!none && (
      <div className="sv-scroll as-versions">
      <table className="t">
        <thead>
          <tr>
            <th style={{ width: 132 }}>Version</th>
            <th>What changed</th>
            <th>By</th>
            <th>Went live</th>
            <th className="num">Files</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {page.versions.map((v) => (
            <tr key={v.number}>
              <th>
                <b>Version {v.number}</b> {v.live && <span className="tag ok">Live</span>}
              </th>
              <td>
                {v.note || <span className="muted">(no note)</span>}
                <div className="muted mono" style={{ fontSize: 12 }}>
                  {[
                    v.added.length && `+${v.added.length} new`,
                    v.changed.length && `~${v.changed.length} changed`,
                    v.removed.length && `−${v.removed.length} removed`,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </div>
              </td>
              <td className="nowrap by" title={v.created_by}>{v.created_by}</td>
              <td className="nowrap">{fmtWhen(v.created_at)}</td>
              <td className="num">{v.files}</td>
              <td className="as-vact">
                {!v.live && (
                  <button
                    className="lk"
                    disabled={busy}
                    onClick={() => act(() => setupApi.makeLive(scope, v.number), `Version ${v.number} is live again. New investigations use it.`)}
                  >
                    Go back to it
                  </button>
                )}
                <button
                  className="lk"
                  onClick={() =>
                    setDiff({
                      old: v.live ? String(v.number - 1 || v.number) : "live",
                      next: String(v.number),
                      title: v.live ? `What version ${v.number} changed` : `Version ${v.number} against the live one`,
                    })
                  }
                >
                  Changes
                </button>
                <button
                  className="lk"
                  disabled={busy}
                  onClick={() => {
                    if (page.has_draft && !window.confirm("Changes are waiting that are not live yet. Throw them away and take this version instead?")) return;
                    act(
                      () => setupApi.draftFrom(scope, v.number),
                      `You now change a copy of version ${v.number}. It waits until you make it live.`,
                    );
                  }}
                >
                  Change it
                </button>
                <button className="lk" onClick={() => setupApi.download(scope, String(v.number))}>
                  Download
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      )}
      {diff && <DiffDialog scope={scope} {...diff} onClose={() => setDiff(null)} />}
    </section>
  );
}
