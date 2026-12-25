import { useCallback, useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  AGENT_LABELS,
  api,
  LABEL_TEXT,
  type Cite,
  type CompareCell,
  type CompareCount,
  type ComparePart,
  type CompareRow,
  type CompareSide,
  type Comparison,
  type Investigation,
} from "../api";
import { LabelChip } from "../components/LabelChip";
import { Md } from "../components/Md";
import { ReportFrame } from "../components/ReportFrame";
import { ReportLink } from "../components/ReportLink";
import { money } from "../components/RunPanels";
import { Used } from "../components/Runs";
import { fmtWhen } from "../format";
import { logPage, placeText } from "../logPlace";
import type { LogClick } from "../reportLinks";
import { list } from "../runs";
import { useAsync } from "../useAsync";

const PARTS: Record<ComparePart, string> = {
  ticket: "ticket",
  model: "model",
  agent: "agent",
  files: "files",
  code_graph: "code graph",
  agent_setup: "agent setup",
  messages: "chat messages",
};

type Which = "left" | "right";
const SIDES: Which[] = ["left", "right"];
const place = (s: { run: number; version: number }) => `${s.run}.${s.version}`;

/** Two reports of one investigation next to each other, in a page without the menu: point by point,
 * or both in full. LUMINA doesn't say which one is right. */
export function ComparePage() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const left = params.get("left");
  const right = params.get("right");
  const whole = params.get("view") === "whole";
  const only = params.has("differences");
  const inv = useAsync(() => api.investigation(id), [id]);
  const got = useAsync(() => api.compare(id, left, right), [id, left, right]);
  const [toast, setToast] = useState("");
  const [error, setError] = useState<string | null>(null);

  const set = (values: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(values)) {
      if (v === null) next.delete(k);
      else next.set(k, v);
    }
    setParams(next, { replace: true });
  };
  const name = inv.data ? (inv.data.ticket_key ?? inv.data.title) : "";
  useEffect(() => {
    if (!name) return;
    const before = document.title;
    document.title = `${name} · Compare runs`;
    return () => {
      document.title = before;
    };
  }, [name]);
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(""), 8000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const c = got.data;
  /** The other side can't have the same report: then the two change places. */
  const choose = (which: Which, to: string) => {
    if (!c) return;
    const now = { left: place(c.left), right: place(c.right) };
    const other = which === "left" ? "right" : "left";
    set({ [which]: to, [other]: to === now[other] ? now[which] : now[other] });
  };
  const use = async (side: CompareSide) => {
    setError(null);
    try {
      await api.pickRun(side.id);
      setToast(`Run ${side.run} now stands for this investigation: lists and the dashboard show its root cause.`);
      got.reload();
      inv.reload();
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const head = (which: Which) =>
    c && inv.data && <SideHead c={c} which={which} inv={inv.data} choose={choose} use={use} />;
  const problem = error ?? got.error ?? inv.error;

  return (
    <div className="cr-root">
      <header className="ph slim">
        <Link
          className="ph-menu"
          aria-label="Back to the investigation"
          title="Back to the investigation"
          to={`/investigations/${id}`}
        >
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M19 12H5M11 6l-6 6 6 6" />
          </svg>
        </Link>
        <div className="ph-h">
          <h1 className="ph-t">{c && c.left.run === c.right.run ? "Compare reports" : "Compare runs"}</h1>
          {inv.data && (
            <div className="ph-s" title={inv.data.title}>
              {inv.data.ticket_key && (
                <>
                  <b>{inv.data.ticket_key}</b> ·{" "}
                </>
              )}
              {inv.data.title} · {inv.data.project_name} · {AGENT_LABELS[inv.data.agent]}
            </div>
          )}
        </div>
        {!whole && (
          <label className="cr-only">
            <input type="checkbox" checked={only} onChange={(e) => set({ differences: e.target.checked ? "1" : null })} />
            Only differences
          </label>
        )}
        <div className="cr-seg" role="group" aria-label="View">
          <button type="button" aria-pressed={!whole} onClick={() => set({ view: null })}>
            Point by point
          </button>
          <button type="button" aria-pressed={whole} onClick={() => set({ view: "whole" })}>
            Whole reports
          </button>
        </div>
      </header>
      {problem && (
        <div className="inv-error" role="alert">
          {problem}
        </div>
      )}
      {!c || !inv.data ? (
        !problem && <p className="muted pad">Loading…</p>
      ) : whole ? (
        <main className="cr-two">
          {SIDES.map((which) => (
            <section key={which} className="cr-pane" aria-label={sideName(c, which)}>
              <div className="cr-ph">{head(which)}</div>
              <WholeReport side={c[which]} />
            </section>
          ))}
        </main>
      ) : (
        <main className="cr-body">
          <div className="cr-g cr-head">
            <div className="cr-k">
              <Setting c={c} />
            </div>
            {SIDES.map((which) => (
              <div key={which} className="cr-c">
                {head(which)}
              </div>
            ))}
          </div>
          <Glance c={c} />
          <Points c={c} only={only} />
          <p className="cr-foot">
            LUMINA pairs findings that cite the same log line. <span className="cr-ref both">Shaded</span> log lines are in
            both reports. LUMINA doesn't say which report is right.
          </p>
        </main>
      )}
      {toast && (
        <div className="cr-toast" role="status">
          <span>{toast}</span>
          <button type="button" onClick={() => setToast("")}>
            Close
          </button>
        </div>
      )}
    </div>
  );
}

/** "Run 1", or "Report v1" when both reports are from the same run. */
function sideName(c: Comparison, which: Which): string {
  return c.left.run === c.right.run ? `Report v${c[which].version}` : `Run ${c[which].run}`;
}
const inText = (name: string) => name[0].toLowerCase() + name.slice(1);

function duration(seconds: number): string {
  if (seconds < 90) return `${Math.max(1, Math.round(seconds))} s`;
  const min = Math.round(seconds / 60);
  return min < 90 ? `${min} min` : `${(seconds / 3600).toFixed(1)} h`;
}

/** Which report a column shows, and whether it is the one that the lists show. */
function SideHead({
  c,
  which,
  inv,
  choose,
  use,
}: {
  c: Comparison;
  which: Which;
  inv: Investigation;
  choose: (which: Which, to: string) => void;
  use: (side: CompareSide) => void;
}) {
  const side = c[which];
  const several = (inv.runs?.length ?? 1) > 1;
  return (
    <>
      <div className="cr-h1">
        <select
          aria-label={`Report on the ${which}`}
          value={place(side)}
          onChange={(e) => choose(which, e.target.value)}
          title={`Run ${side.run} · ${side.model_name} · report v${side.version}`}
        >
          {c.choices.map((x) => (
            <option key={place(x)} value={place(x)}>
              Run {x.run} · {x.model_name} · report v{x.version}
            </option>
          ))}
        </select>
        <ReportLink className="lkr" id={side.id} version={side.version}>
          Open report
        </ReportLink>
        {several && (
          <span className="cr-use">
            {side.stands ? (
              <Used>{inv.ticket_key ? "Used for this ticket" : "Used for this investigation"}</Used>
            ) : (
              <button
                type="button"
                className="ebtn sm"
                title="Lists and the dashboard then show the root cause of this run"
                onClick={() => use(side)}
              >
                Use this report
              </button>
            )}
          </span>
        )}
      </div>
      <div className="cr-h2">
        {fmtWhen(side.created_at)} · {duration(side.seconds)} · cost {money(side.cost)}
        {side.cost_missing && " *"}
      </div>
    </>
  );
}

/** What the two had in common, and what not. */
function Setting({ c }: { c: Comparison }) {
  const same = c.same.map((p) => PARTS[p]);
  const differs = c.differs.map((p) => PARTS[p]);
  return (
    <p>
      Same {list(same)}.{" "}
      <b>
        {!differs.length
          ? "Nothing differs."
          : differs.length === 1
            ? `Only the ${differs[0]} ${differs[0].endsWith("s") ? "differ" : "differs"}.`
            : `The ${list(differs)} differ.`}
      </b>
    </p>
  );
}

function countText(c: Comparison, n: CompareCount): string {
  const parts = [
    n.both && `${n.both} in both`,
    ...SIDES.map((which) => n[which] && `${n[which]} only in ${inText(sideName(c, which))}`),
  ].filter(Boolean);
  return parts.length ? parts.join(", ") : "None";
}

function Glance({ c }: { c: Comparison }) {
  const items = [
    ["Root cause", SIDES.map((which) => `${sideName(c, which)}: ${LABEL_TEXT[c[which].label]}.`).join(" ")],
    ["Findings", countText(c, c.findings)],
    ...(c.causes ? [["Causes in the fault tree", countText(c, c.causes)]] : []),
    ["Cited log lines", countText(c, c.lines)],
  ];
  return (
    <section className="cr-glance" aria-label="At a glance">
      {items.map(([title, text]) => (
        <div key={title}>
          <h2>{title}</h2>
          <p>{text}</p>
        </div>
      ))}
    </section>
  );
}

function Points({ c, only }: { c: Comparison; only: boolean }) {
  const sections = c.sections
    .map((s) => ({ ...s, rows: only ? s.rows.filter((r) => !r.same) : s.rows }))
    .filter((s) => s.rows.length);
  if (!sections.length) return <p className="cr-none">The two reports don't differ in any of these points.</p>;
  return sections.map((s) => (
    <section key={s.id} className="cr-sec" aria-label={s.title}>
      {s.rows.map((row, i) => (
        <div key={i} className="cr-g">
          <div className="cr-k">
            {i === 0 && <h2>{s.title}</h2>}
            <Tag c={c} row={row} />
          </div>
          {SIDES.map((which) => {
            const cell = row[which];
            return cell ? (
              <div key={which} className="cr-c">
                <Cell cell={cell} side={c[which]} big={s.id === "root_cause"} />
              </div>
            ) : (
              <div key={which} className="cr-x">
                <span className="muted">
                  {c.left.run === c.right.run ? `Not in report v${c[which].version}` : `Not in the report of run ${c[which].run}`}
                </span>
              </div>
            );
          })}
        </div>
      ))}
    </section>
  ));
}

function Tag({ c, row }: { c: Comparison; row: CompareRow }) {
  if (!row.tag) return null;
  const alone = row.tag === "left" || row.tag === "right";
  return (
    <span className={row.same ? "cr-tag" : "cr-tag diff"}>
      {alone ? `Only in ${inText(sideName(c, row.tag as Which))}` : row.tag}
    </span>
  );
}

function Cell({ cell, side, big }: { cell: CompareCell; side: CompareSide; big: boolean }) {
  return (
    <>
      {(cell.label || cell.id) && (
        <div className="cr-l">
          {cell.label && <LabelChip label={cell.label} />}
          {cell.id && <span className="mono muted">{cell.id}</span>}
        </div>
      )}
      {cell.where && <p className="mono cr-time">{cell.where}</p>}
      {cell.title && <p className={big ? "cr-t big" : "cr-t"}>{cell.title}</p>}
      {cell.text && (
        <div className="cr-why">
          <Md text={cell.text} log={side.id} />
        </div>
      )}
      <Cites cites={cell.refs} side={side} />
      {cell.parts.map((part, i) => (
        <div key={i}>
          {part.title && <h3>{part.title}</h3>}
          <ul>
            {part.points.map((p, j) => (
              <li key={j}>
                {p.text}
                {p.note && <span className="muted"> · {p.note}</span>}
                <Cites cites={p.refs} side={side} />
              </li>
            ))}
          </ul>
        </div>
      ))}
    </>
  );
}

function Cites({ cites, side }: { cites: Cite[]; side: CompareSide }) {
  if (!cites.length) return null;
  return (
    <span className="cr-refs">
      {cites.map((x) => {
        const cls = x.both ? "cr-ref both" : "cr-ref";
        const both = x.both ? "Cited by both reports. " : "";
        if (x.kind !== "line" || (side.files_deleted && !x.ref.startsWith("/inputs/ticket.md"))) {
          return (
            <span key={x.ref} className={cls} title={`${both}${x.ref}`}>
              {x.text}
            </span>
          );
        }
        return (
          <a
            key={x.ref}
            className={cls}
            href={logPage(side.id, x.ref)}
            target="_blank"
            rel="noopener"
            title={`${both}Opens ${x.ref} in the log`}
          >
            {x.text}
          </a>
        );
      })}
    </span>
  );
}

/** A report in LUMINA's own layout: a team's template is made for a whole window. */
function WholeReport({ side }: { side: CompareSide }) {
  const html = useAsync(() => api.reportOwnLayout(side.id, side.version), [side.id, side.version]);
  const onLog = useCallback(
    ({ place: at, here }: LogClick) => {
      if (here) window.open(logPage(side.id, placeText(at)), "_blank", "noopener");
    },
    [side.id],
  );
  if (html.error) return <div className="error pad">{html.error}</div>;
  if (!html.data) return <p className="muted pad">Loading the report…</p>;
  return (
    <div className="cr-doc">
      <ReportFrame
        title={`Run ${side.run}, report v${side.version}`}
        html={html.data}
        scripts={false}
        logPage={window.location.origin + logPage(side.id)}
        logsGone={side.files_deleted}
        onLog={onLog}
      />
    </div>
  );
}
