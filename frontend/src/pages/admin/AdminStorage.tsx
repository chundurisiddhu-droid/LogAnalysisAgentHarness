import { useEffect, useState } from "react";
import {
  adminApi,
  storageApi,
  type DeleteMode,
  type DeleteSkipped,
  type StorageFilters,
  type StorageInvestigation,
} from "../../api";
import { DeleteDialog, SkippedList } from "../../components/DeleteInvestigation";
import { StatusChip } from "../../components/InvestigationsTable";
import { count, fmtBytes, fmtDate } from "../../format";
import { useAsync } from "../../useAsync";

const PAGE = 50;
const BATCH = 10; // per request, so the dialog can say how far it is

const AGES = [
  { days: "", label: "Any time" },
  { days: "30", label: "Over 30 days ago" },
  { days: "90", label: "Over 90 days ago" },
  { days: "180", label: "Over 6 months ago" },
  { days: "365", label: "Over a year ago" },
];

interface Done {
  text: string;
  skipped: DeleteSkipped[];
}

/** Downloads and uploads that no investigation uses. */
function Unused({ files, bytes, onDone }: { files: number; bytes: number; onDone: (d: Done) => void }) {
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function go() {
    setBusy(true);
    setError(null);
    try {
      const r = await storageApi.deleteUnused();
      setConfirm(false);
      onDone({ text: `Deleted the unused downloads and uploads and freed ${fmtBytes(r.freed_bytes)}.`, skipped: [] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!files) return <span className="muted">None</span>;
  return (
    <>
      <b>{fmtBytes(bytes)}</b> in {count(files, "file")}{" "}
      {confirm ? (
        <span className="mk-confirm">
          <button className="lk red" disabled={busy} onClick={go}>
            {busy ? "Deleting…" : "Delete for good"}
          </button>
          {!busy && (
            <button className="lk" onClick={() => setConfirm(false)}>
              Keep
            </button>
          )}
        </span>
      ) : (
        <button className="lk red" onClick={() => setConfirm(true)}>
          Delete them
        </button>
      )}
      {error && <div className="error">{error}</div>}
    </>
  );
}

function Row({
  r,
  on,
  off,
  toggle,
}: {
  r: StorageInvestigation;
  on: boolean;
  off: boolean;
  toggle: () => void;
}) {
  return (
    <tr className={on ? "sto-on" : undefined}>
      <td>
        <input
          type="checkbox"
          checked={on}
          disabled={off}
          onChange={toggle}
          aria-label={`Select ${r.ticket_key ?? "Local"} ${r.title}`}
        />
      </td>
      <th scope="row">
        <a className="sto-link" href={`/investigations/${r.id}`} target="_blank" rel="noreferrer">
          <span className="mono">{r.ticket_key ?? "Local"}</span> {r.title}
        </a>
        {(r.runs ?? 1) > 1 && <div className="muted sto-sub">{count(r.runs ?? 1, "run")}</div>}
        {r.test_runs > 0 && <div className="muted sto-sub">with {count(r.test_runs, "test run")}</div>}
      </th>
      <td className="long">
        {r.project_name}
        {r.project_deleted && <div className="muted sto-sub">deleted project</div>}
      </td>
      <td className="long">{r.started_by}</td>
      <td className="nowrap">{fmtDate(r.last_activity)}</td>
      <td>
        <StatusChip status={r.status} />
      </td>
      <td>{r.report_version ? `v${r.report_version}` : <span className="muted">None</span>}</td>
      <td className="num nowrap">
        {fmtBytes(r.bytes)}
        {r.files_deleted_at && (
          <div className="muted sto-sub" title={`by ${r.files_deleted_by}`}>
            log files deleted {fmtDate(r.files_deleted_at)}
          </div>
        )}
      </td>
    </tr>
  );
}

/** /admin/storage: how full the disk is, and bulk delete of old investigations. */
export function AdminStorage() {
  const [f, setF] = useState<StorageFilters>({
    project_id: "",
    q: "",
    older_than_days: null,
    kept: "with_files",
    sort: "oldest",
  });
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  // The investigations the dialog is about, fixed when it opens.
  const [deleting, setDeleting] = useState<string[] | null>(null);
  const [done, setDone] = useState<Done | null>(null);

  const state = useAsync(storageApi.state);
  const projects = useAsync(() => adminApi.projects(true));
  const wanted = JSON.stringify([f, offset]);
  const list = useAsync(
    async () => ({ ...(await storageApi.investigations(f, PAGE, offset)), of: wanted }),
    [wanted],
  );

  // What is selected must be what the filters show: a new filter starts a new selection.
  const set = (patch: Partial<StorageFilters>) => {
    setF((p) => ({ ...p, ...patch }));
    setOffset(0);
    setPicked(new Set());
  };
  useEffect(() => {
    if (q === f.q) return;
    const t = window.setTimeout(() => set({ q }), 300);
    return () => window.clearTimeout(t);
  }, [q, f.q]);

  const items = list.data?.items ?? [];
  const ids = list.data?.ids ?? [];
  // Until a new filter's list is here, the old one is still shown: nobody may pick from it.
  const stale = list.data !== undefined && list.data.of !== wanted;
  const pagePicked = items.length > 0 && items.every((i) => picked.has(i.id));
  const chosen = ids.filter((id) => picked.has(id));

  function toggle(which: string[], on: boolean) {
    setPicked((old) => {
      const next = new Set(old);
      for (const id of which) {
        if (on) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  }

  function finish(d: Done) {
    setDone(d);
    setPicked(new Set());
    setOffset(0);
    state.reload();
    list.reload();
  }

  async function remove(which: string[], mode: DeleteMode, onProgress: (text: string) => void, stopped: () => boolean) {
    let deleted = 0;
    let freed = 0;
    const skipped: DeleteSkipped[] = [];
    const total = which.length;
    let failed = "";
    let at = 0;
    while (at < total && !stopped()) {
      onProgress(`${at.toLocaleString("en-GB")} of ${total.toLocaleString("en-GB")} done, ${fmtBytes(freed)} freed`);
      try {
        const r = await storageApi.remove(which.slice(at, at + BATCH), mode);
        deleted += r.investigations;
        freed += r.freed_bytes;
        skipped.push(...r.skipped);
      } catch (e) {
        failed = (e as Error).message;
        break;
      }
      at += BATCH;
    }
    const what = mode === "files" ? `the log files of ${count(deleted, "investigation")}` : count(deleted, "investigation");
    const text = `Deleted ${what} and freed ${fmtBytes(freed)}.`;
    setDeleting(null);
    finish({
      text: failed ? `${text} Then it stopped: ${failed}` : at < total ? `${text} Stopped before the rest.` : text,
      skipped,
    });
  }

  const s = state.data;
  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Storage</h1>
          <p>
            Investigations keep their log files until someone deletes them. Nothing is deleted automatically, and a
            delete can't be undone.
          </p>
        </div>
      </div>
      {(state.error || list.error) && <div className="error">{state.error || list.error}</div>}
      {s && (
        <dl className="card sto-facts">
          <div>
            <dt>Free on the data disk</dt>
            <dd>
              <b>{fmtBytes(s.disk_free)}</b> of {fmtBytes(s.disk_total)}
            </dd>
          </div>
          <div>
            <dt>Investigations with their log files</dt>
            <dd>
              <b>{s.investigations.toLocaleString("en-GB")}</b>
            </dd>
          </div>
          <div>
            <dt>Downloaded and uploaded files</dt>
            <dd>
              <b>{fmtBytes(s.stored_bytes)}</b> in {count(s.stored_files, "file")}
            </dd>
          </div>
          <div>
            <dt>Of those, used by no investigation</dt>
            <dd>
              <Unused files={s.unused_files} bytes={s.unused_bytes} onDone={finish} />
            </dd>
          </div>
        </dl>
      )}
      {done && (
        <div className="card sto-done" role="status">
          <div>
            {done.text}
            {done.skipped.length > 0 && <SkippedList skipped={done.skipped} />}
          </div>
          <button className="lk" onClick={() => setDone(null)}>
            Close
          </button>
        </div>
      )}
      <div className="filters" role="search" aria-label="Find investigations to delete">
        <label className="field">
          Last activity
          <select
            value={f.older_than_days ?? ""}
            onChange={(e) => set({ older_than_days: e.target.value ? Number(e.target.value) : null })}
          >
            {AGES.map((a) => (
              <option key={a.days} value={a.days}>
                {a.label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          Project
          <select value={f.project_id} onChange={(e) => set({ project_id: e.target.value })}>
            <option value="">All projects</option>
            {(projects.data ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
                {p.status === "deleted" ? " (deleted)" : ""}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          Search
          <input
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Ticket, title or person"
          />
        </label>
        <label className="field">
          Show
          <select value={f.kept} onChange={(e) => set({ kept: e.target.value as StorageFilters["kept"] })}>
            <option value="with_files">With log files</option>
            <option value="files_deleted">Log files deleted</option>
            <option value="any">All</option>
          </select>
        </label>
        <label className="field">
          Order
          <select value={f.sort} onChange={(e) => set({ sort: e.target.value as StorageFilters["sort"] })}>
            <option value="oldest">Longest without activity</option>
            <option value="largest">Largest logs</option>
          </select>
        </label>
      </div>
      <div className="sto-bar">
        <span>
          {stale || !list.data
            ? "Loading…"
            : chosen.length
              ? `${count(chosen.length, "investigation")} selected`
              : count(ids.length, "investigation")}
          {pagePicked && !stale && chosen.length < ids.length && (
            <button className="lk" onClick={() => toggle(ids, true)}>
              Select all {ids.length.toLocaleString("en-GB")}
            </button>
          )}
          {chosen.length > 0 && (
            <button className="lk" onClick={() => setPicked(new Set())}>
              Clear
            </button>
          )}
        </span>
        <button className="btn danger" disabled={!chosen.length || stale} onClick={() => setDeleting(chosen)}>
          Delete selected
        </button>
      </div>
      <section className={`card scroll${stale ? " sto-stale" : ""}`} aria-label="Investigations" aria-busy={stale}>
        <table className="t">
          <thead>
            <tr>
              <th scope="col" style={{ width: 36 }}>
                <input
                  type="checkbox"
                  aria-label="Select this page"
                  checked={pagePicked}
                  disabled={!items.length || stale}
                  onChange={(e) => toggle(items.map((i) => i.id), e.target.checked)}
                />
              </th>
              <th scope="col">Investigation</th>
              <th scope="col">Project</th>
              <th scope="col">Started by</th>
              <th scope="col">Last activity</th>
              <th scope="col">Status</th>
              <th scope="col">Report</th>
              <th scope="col" className="num nowrap">
                Would free
              </th>
            </tr>
          </thead>
          <tbody>
            {items.map((r) => (
              <Row key={r.id} r={r} off={stale} on={picked.has(r.id)} toggle={() => toggle([r.id], !picked.has(r.id))} />
            ))}
            {!items.length && (
              <tr>
                <td colSpan={8} className="muted" style={{ padding: 24, textAlign: "center" }}>
                  {list.loading ? "Loading…" : "No investigation matches."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
      {ids.length > PAGE && (
        <div className="pager">
          <span className="muted">
            {offset + 1}–{Math.min(offset + PAGE, ids.length)} of {ids.length.toLocaleString("en-GB")}
          </span>
          <button className="btn" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
            Previous
          </button>
          <button className="btn" disabled={offset + PAGE >= ids.length} onClick={() => setOffset(offset + PAGE)}>
            Next
          </button>
        </div>
      )}
      {deleting && (
        <DeleteDialog
          title={`Delete ${count(deleting.length, "investigation")}?`}
          load={() => storageApi.plan(deleting)}
          filesGone={f.kept === "files_deleted"}
          remove={(mode, onProgress, stopped) => remove(deleting, mode, onProgress, stopped)}
          onClose={() => setDeleting(null)}
        />
      )}
    </>
  );
}
