// What people said about root causes, for admins (F-46): how many were right, by month and by
// project, model, label or agent, and what it really was. Counts, never percentages.

import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  AGENT_LABELS,
  api,
  feedbackApi,
  LABEL_TEXT,
  type AgentType,
  type EvidenceLabel,
  type FeedbackDetail,
  type FeedbackGroup,
  type FeedbackItem,
  type FeedbackResults as Results,
  type FeedbackSplit,
  type Verdict,
  type VerdictCounts,
} from "../api";
import { answered, countsText, longMonthText, monthText, VERDICT_TEXT, VERDICTS } from "../feedback";
import { fmtDate } from "../format";
import { useAsync } from "../useAsync";
import { Dialog } from "./Dialog";
import { LabelChip } from "./LabelChip";
import { ReportLink } from "./ReportLink";

const SPLIT_TEXT: Record<FeedbackSplit, string> = { project: "Project", model: "Model", label: "Label", agent: "Agent" };
const SHOWS: { key: string; text: string; verdicts: Verdict[] }[] = [
  { key: "not", text: "Not right", verdicts: ["wrong", "partly"] },
  { key: "wrong", text: "Wrong", verdicts: ["wrong"] },
  { key: "partly", text: "Partly right", verdicts: ["partly"] },
  { key: "right", text: "Right", verdicts: ["right"] },
];
const PAGE = 50;
const CHART_PX = 126;
const NONE: VerdictCounts = { right: 0, partly: 0, wrong: 0 };

interface Chosen {
  by: FeedbackSplit;
  value: string;
  name: string;
}

const groupName = (by: FeedbackSplit, g: FeedbackGroup) =>
  by === "label" ? LABEL_TEXT[g.value as EvidenceLabel] : by === "agent" ? AGENT_LABELS[g.value as AgentType] : g.name;

/** The results of one project (its key), as a tab of its page. Without one, of all projects, as a page. */
export function FeedbackResults({ project: only }: { project?: string }) {
  const [chosen, setChosen] = useState("");
  const [days, setDays] = useState<number | null>(null);
  const project = only ?? chosen;
  const page = useAsync(() => feedbackApi.results(project, days), [project, days]);
  const results = page.data?.results;
  const period = (
    <label className="field">
      Reports from
      <select value={days ?? ""} onChange={(e) => setDays(Number(e.target.value) || null)}>
        <option value="">Any time</option>
        <option value="90">Last 90 days</option>
        <option value="30">Last 30 days</option>
      </select>
    </label>
  );
  return (
    <>
      {only === undefined ? (
        <div className="adm-head">
          <div>
            <h1>Root cause feedback</h1>
            <p>What people say once they know the real cause. Only admins see this page.</p>
          </div>
          <div className="filters">
            <ProjectFilter value={chosen} onChange={setChosen} />
            {period}
          </div>
        </div>
      ) : (
        <div className="gm-line">
          <p>What people say once they know the real cause. Only the Project Admins and LUMINA Admins see it.</p>
          <div className="filters fb-one">{period}</div>
        </div>
      )}
      {page.error ? (
        <p className="error">{page.error}</p>
      ) : !results ? (
        <p className="muted">Loading…</p>
      ) : answered(results) ? (
        <Numbers
          key={project}
          results={results}
          project={project}
          days={days}
          splits={only === undefined ? ["project", "model", "label"] : ["model", "label", "agent"]}
        />
      ) : (
        <div className="card fb-none">
          <h2>{days || chosen ? "No answers with these filters" : "No answers yet"}</h2>
          <p>
            LUMINA asks people about their last report when they start a new investigation, at the earliest 3 days after
            the report. People can also answer in the report at any time.
          </p>
        </div>
      )}
    </>
  );
}

function ProjectFilter({ value, onChange }: { value: string; onChange: (key: string) => void }) {
  const projects = useAsync(api.projects);
  return (
    <label className="field">
      Project
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">All projects</option>
        {(projects.data ?? []).map((p) => (
          <option key={p.key} value={p.key}>
            {p.name}
          </option>
        ))}
      </select>
    </label>
  );
}

function Numbers({
  results: r,
  project,
  days,
  splits,
}: {
  results: Results;
  project: string;
  days: number | null;
  splits: FeedbackSplit[];
}) {
  const [by, setBy] = useState(splits[0]);
  const [pick, setPick] = useState<Chosen | null>(null);
  return (
    <>
      <div className="fb-top">
        <section className="card fb-card" aria-label="All answers">
          <h2>Was the root cause right?</h2>
          <div className="fb-hero">
            <b>
              {r.right} of {answered(r)}
            </b>{" "}
            {answered(r) === 1 ? "was right" : "were right"}
          </div>
          <Bar counts={r} />
          <div className="fb-leg">
            {VERDICTS.map((v) => (
              <span key={v}>
                <i className={`fb-${v}`} />
                {VERDICT_TEXT[v]} {r[v]}
              </span>
            ))}
          </div>
          <p className="fb-small">
            <b>
              {answered(r)} of {r.reports} {r.reports === 1 ? "report has" : "reports have"} an answer.
            </b>
            {withoutAnswer(r)}
          </p>
        </section>
        <Months results={r} />
        <section className="card fb-card" aria-label="Compare">
          <div className="fb-h">
            <h2>Right, by</h2>
            <Switch options={splits.map((s) => ({ key: s, text: SPLIT_TEXT[s] }))} value={by} onChange={setBy} />
          </div>
          <div className="fb-rows">
            {r.by[by].map((g) => {
              const name = groupName(by, g);
              const on = pick?.by === by && pick.value === g.value;
              return (
                <button
                  key={g.value}
                  type="button"
                  className="fb-row"
                  aria-pressed={on}
                  title={`${name}: ${countsText(g)}`}
                  onClick={() => setPick(on ? null : { by, value: g.value, name })}
                >
                  <span>{name}</span>
                  <Bar counts={g} />
                  <span>
                    {g.right} of {answered(g)}
                  </span>
                </button>
              );
            })}
          </div>
          <p className="fb-small">
            {by === "label" ? "How often a Confirmed root cause was really right." : "Click a row to see only its answers."}
          </p>
        </section>
      </div>
      <Answers
        counts={pick ? (r.by[pick.by].find((g) => g.value === pick.value) ?? NONE) : r}
        project={project}
        days={days}
        pick={pick}
        onUnpick={() => setPick(null)}
      />
    </>
  );
}

/** "For the others: 9 don't know yet, 12 skipped, 34 not asked yet." */
function withoutAnswer(r: Results): string {
  const parts = [
    r.later && `${r.later} ${r.later === 1 ? "doesn't" : "don't"} know yet`,
    r.skipped && `${r.skipped} skipped`,
    r.no_reply && `${r.no_reply} gave no reply`,
    r.not_asked && `${r.not_asked} not asked yet`,
  ].filter(Boolean);
  return parts.length ? ` For the others: ${parts.join(", ")}.` : "";
}

function Bar({ counts }: { counts: VerdictCounts }) {
  return (
    <span className="fb-bar" aria-hidden="true">
      {VERDICTS.filter((v) => counts[v]).map((v) => (
        <i key={v} className={`fb-${v}`} style={{ flex: `${counts[v]} 1 0` }} />
      ))}
    </span>
  );
}

function Switch<K extends string>({
  options,
  value,
  onChange,
}: {
  options: { key: K; text: string }[];
  value: K;
  onChange: (key: K) => void;
}) {
  return (
    <div className="fb-seg">
      {options.map((o) => (
        <button key={o.key} type="button" aria-pressed={o.key === value} onClick={() => onChange(o.key)}>
          {o.text}
        </button>
      ))}
    </div>
  );
}

function Months({ results: r }: { results: Results }) {
  const [tip, setTip] = useState<number | null>(null);
  const most = Math.max(1, ...r.months.map(answered));
  const shown = tip === null ? undefined : r.months[tip];
  return (
    <section className="card fb-card" aria-label="By month of the report">
      <h2>
        Right, by month
        {r.months_before && <small> · last {r.months.length} months</small>}
      </h2>
      <div className="fb-cols">
        {r.months.map((m, n) => (
          <button
            key={m.value}
            type="button"
            className="fb-col"
            aria-label={`${longMonthText(m.value)}: ${countsText(m)}`}
            onMouseEnter={() => setTip(n)}
            onMouseLeave={() => setTip(null)}
            onFocus={() => setTip(n)}
            onBlur={() => setTip(null)}
          >
            <span>
              {m.right} of {answered(m)}
            </span>
            {[...VERDICTS]
              .reverse()
              .filter((v) => m[v])
              .map((v) => (
                <i key={v} className={`fb-${v}`} style={{ height: Math.max(2, (m[v] / most) * CHART_PX) }} />
              ))}
          </button>
        ))}
        {shown && tip !== null && (
          <div
            className="fb-tip"
            style={{ left: `${Math.min(74, Math.max(26, ((tip + 0.5) / r.months.length) * 100))}%` }}
          >
            <b>{longMonthText(shown.value)}</b>
            <br />
            {countsText(shown)}
          </div>
        )}
      </div>
      <div className="fb-mon" aria-hidden="true">
        {r.months.map((m) => (
          <span key={m.value}>{monthText(m.value)}</span>
        ))}
      </div>
    </section>
  );
}

function Answers({
  counts,
  project,
  days,
  pick,
  onUnpick,
}: {
  counts: VerdictCounts;
  project: string;
  days: number | null;
  pick: Chosen | null;
  onUnpick: () => void;
}) {
  const [show, setShow] = useState(SHOWS[0].key);
  const [items, setItems] = useState<FeedbackItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [detail, setDetail] = useState<FeedbackItem | null>(null);
  const [loading, setLoading] = useState(false);
  const { verdicts } = SHOWS.find((s) => s.key === show)!;
  const total = verdicts.reduce((n, v) => n + counts[v], 0);
  const wanted = `${project} ${days} ${pick?.by} ${pick?.value} ${show}`;
  const latest = useRef(wanted);

  async function load(offset: number) {
    latest.current = wanted;
    setLoading(true);
    try {
      const more = await feedbackApi.answers(project, days, verdicts, pick, PAGE, offset);
      if (latest.current !== wanted) return; // another filter was chosen in the meantime
      setItems((before) => (offset ? [...(before ?? []), ...more] : more));
      setError(null);
    } catch (e) {
      if (latest.current === wanted) setError((e as Error).message);
    }
    if (latest.current === wanted) setLoading(false);
  }
  useEffect(() => {
    void load(0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted]);

  return (
    <section className="card scroll fb-list" aria-label="Answers">
      <div className="fb-lh fb-h">
        <Switch
          options={SHOWS.map((s) => ({ key: s.key, text: `${s.text} ${s.verdicts.reduce((n, v) => n + counts[v], 0)}` }))}
          value={show}
          onChange={setShow}
        />
        {pick && (
          <button type="button" className="fb-chip" title={`Only ${pick.name}. Click to show all again.`} onClick={onUnpick}>
            <span>Only {pick.name}</span>
            <svg width="13" height="13" viewBox="0 0 24 24" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="2.4" />
            </svg>
          </button>
        )}
        <span className="muted fb-order">Newest answer first</span>
      </div>
      <table className="t">
        <thead>
          <tr>
            <th scope="col">Answer</th>
            <th scope="col">Investigation</th>
            <th scope="col">The report said</th>
            <th scope="col">What it really was</th>
            <th scope="col">Answered</th>
          </tr>
        </thead>
        <tbody>
          {(items ?? []).map((a) => (
            <tr key={a.investigation_id}>
              <td>
                <VerdictTag verdict={a.verdict} />
              </td>
              <th scope="row">
                <button type="button" className="fb-t" onClick={() => setDetail(a)}>
                  {a.ticket_key && <span className="mono">{a.ticket_key}</span>} {a.title}
                </button>
                <span className="fb-sub">
                  {project ? "" : `${a.project_name} · `}
                  {a.model_name} · {AGENT_LABELS[a.agent]}
                </span>
              </th>
              <td>
                <Text>{a.root_cause}</Text>
                <LabelChip label={a.label} />
              </td>
              <td>
                {a.comment ? <Text>{a.comment}</Text> : <span className="muted">{noComment(a)}</span>}
              </td>
              <td>
                <span className="fb-by">{a.answered_by}</span>
                <span className="fb-sub">{fmtDate(a.answered_at)}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {error ? (
        <p className="error fb-end">{error}</p>
      ) : items === null ? (
        <p className="muted fb-end">Loading…</p>
      ) : !items.length ? (
        <p className="muted fb-end">Nothing here with these filters.</p>
      ) : (
        items.length < total && (
          <p className="fb-end">
            <button type="button" className="btn" disabled={loading} onClick={() => void load(items.length)}>
              Show more ({total - items.length})
            </button>
          </p>
        )
      )}
      {detail && <Detail item={detail} project={project} onClose={() => setDetail(null)} />}
    </section>
  );
}

const noComment = (a: Pick<FeedbackItem, "verdict">) =>
  a.verdict === "right" ? "As the report said" : "Nobody wrote it down";

function VerdictTag({ verdict }: { verdict: Verdict }) {
  return (
    <span className="fb-tag">
      <i className={`fb-${verdict}`} />
      {VERDICT_TEXT[verdict]}
    </span>
  );
}

/** A few lines of it; the rest is in the details. */
function Text({ children }: { children: string }) {
  return (
    <span className="fb-clip" title={children}>
      {children}
    </span>
  );
}

function Detail({ item, project, onClose }: { item: FeedbackItem; project: string; onClose: () => void }) {
  const more = useAsync(() => feedbackApi.one(project, item.investigation_id), [project, item.investigation_id]);
  const a = more.data ?? item;
  return (
    <Dialog title={a.ticket_key ? `${a.ticket_key}: ${a.title}` : a.title} onClose={onClose} wide>
      <VerdictTag verdict={a.verdict} />
      <div className="fb-two">
        <div>
          <h3>
            The report said <LabelChip label={a.label} />
          </h3>
          <p>{a.root_cause}</p>
        </div>
        <div>
          <h3>What it really was</h3>
          {a.comment ? (
            <p>{a.comment}</p>
          ) : (
            <p className="muted">
              {noComment(a)}
              {a.verdict !== "right" && `. You can ask ${a.answered_by}`}.
            </p>
          )}
        </div>
      </div>
      <dl className="fb-facts">
        <Fact name="Answers">{more.data ? <All detail={more.data} /> : (more.error ?? "Loading…")}</Fact>
        <Fact name="Project and agent">
          {a.project_name}, {AGENT_LABELS[a.agent]}
        </Fact>
        <Fact name="Model">{a.model_name}</Fact>
        <Fact name="Report">
          Version {a.version} from {fmtDate(a.reported_at)}
        </Fact>
        {more.data && (
          <>
            <Fact name="Skills and instructions">{setupText(more.data)}</Fact>
            <Fact name="Code graph">{more.data.graph_label || "None"}</Fact>
          </>
        )}
      </dl>
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Close
        </button>
        <Link className="btn" to={`/manage/${a.project_key}`}>
          Open the skills
        </Link>
        <ReportLink id={a.investigation_id} version={a.version} className="btn pri">
          Open the report
        </ReportLink>
      </div>
    </Dialog>
  );
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </>
  );
}

function All({ detail }: { detail: FeedbackDetail }) {
  const several = detail.answers.length > 1;
  return (
    <>
      {detail.answers.map((a, n) => (
        <div key={n}>
          {VERDICT_TEXT[a.verdict]}, {a.answered_by}, {fmtDate(a.answered_at)}
          {a.version !== detail.version && `, about version ${a.version}`}
          {several && n === 0 && <span className="muted"> (the last answer counts)</span>}
          {n > 0 && a.comment && <span className="fb-sub">{a.comment}</span>}
        </div>
      ))}
    </>
  );
}

function setupText({ setup, project_name }: FeedbackDetail): string {
  const version = (n: number | null | undefined) => (n ? `version ${n}` : "none");
  return `${project_name}: ${version(setup.project)}, for all projects: ${version(setup.global)}`;
}
