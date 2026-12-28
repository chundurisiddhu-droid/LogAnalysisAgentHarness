import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AGENT_LABELS, healthApi, type HealthTimeline } from "../../api";
import { Icon } from "../../components/Icon";
import { Key, Tip } from "../../components/health/bits";
import { fmtWhen } from "../../format";
import { fmtMs, HEALTH, longer, REASONS, STEP_WORDS, toolWords } from "../../health";
import { useAsync } from "../../useAsync";

type Bar = HealthTimeline["bars"][number];

interface Lane {
  name: string;
  bars: Bar[];
  took: number;
  /** Which step of similar ones it is compared with. */
  step?: string;
  inside?: boolean;
}

const LANES: [string, string][] = [
  ["wait", "Waits for a place"],
  ["files", "Files"],
  ["index", "Index of the logs"],
  ["model", "Model"],
  ["tools", "Tools"],
  ["report", "Report"],
];
const MANY = 6;

const agentName = (name: string) => (name === "main" ? "Main agent" : name);
const sum = (bars: Bar[]) => bars.reduce((all, b) => all + b.ms, 0);

/** One lane for each step. Below the model, one for each agent if several asked it. */
export function lanesOf(t: HealthTimeline): Lane[] {
  const out: Lane[] = [];
  for (const [step, name] of LANES) {
    const bars = t.bars.filter((b) => b.lane === step);
    if (!bars.length) continue;
    out.push({ name, bars, took: t.took[step] ?? sum(bars), step });
    const agents = [...new Set(bars.map((b) => b.agent))];
    if (step !== "model" || agents.length < 2) continue;
    const shown = agents.slice(0, agents.length > MANY ? MANY - 1 : MANY);
    for (const agent of shown) {
      const own = bars.filter((b) => b.agent === agent);
      out.push({ name: agentName(agent), bars: own, took: sum(own), inside: true });
    }
    const rest = bars.filter((b) => !shown.includes(b.agent));
    if (rest.length) out.push({ name: `${agents.length - shown.length} more`, bars: rest, took: sum(rest), inside: true });
  }
  const answers = t.bars.filter((b) => b.lane === "answer");
  if (answers.length) out.push({ name: "A person answers", bars: answers, took: sum(answers) });
  return out;
}

const STEPS = [10, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14_400, 28_800, 86_400].map((s) => s * 1000);

export function barName(b: Bar): string {
  if (b.lane === "model") return b.failed ? `${b.name} gave no answer` : `Answer of ${b.name}`;
  if (b.lane === "report" && !b.name.includes("report")) return `Answer of ${b.name}, for the report`;
  if (b.lane === "tools" || b.lane === "report") return toolWords(b.name);
  if (b.lane === "answer") return "A person answers";
  return STEP_WORDS[b.lane] ?? b.lane;
}

/** What to say below the headline: why it failed, or which step took longer than usual. */
function why(t: HealthTimeline): string {
  if (t.reason) {
    const r = REASONS[t.reason] ?? REASONS.other;
    return `${r.title(t.model_name)}. ${r.text}.`;
  }
  const [worst] = Object.keys(STEP_WORDS)
    .map((step) => ({ step, took: t.took[step], usual: t.usual[step]?.p50 }))
    .filter((s) => s.usual != null && longer(s.took, s.usual) && s.took - s.usual > 60_000)
    .sort((a, b) => b.took - b.usual! - (a.took - a.usual!));
  if (worst) return `Most of the extra time: ${STEP_WORDS[worst.step].toLowerCase()}, ${fmtMs(worst.took)}, usually ${fmtMs(worst.usual)}.`;
  return t.usual.total?.p50 != null ? "Every step took about as long as usual." : "";
}

function headline(t: HealthTimeline): string {
  const took = fmtMs(t.took.total);
  if (t.reason) return `It stopped after ${took}`;
  const usual = t.usual.total?.p50;
  return `It took ${took}.${usual != null ? ` Similar ones take ${fmtMs(usual)}.` : ""}`;
}

/** /admin/health/work/<id>: where the time of one investigation went. */
export function AdminHealthWork() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const { data: t, error } = useAsync(() => healthApi.work(id), [id]);
  // Someone can come here from a link, then there is nothing to go back to.
  const back = () => (window.history.state?.idx > 0 ? navigate(-1) : navigate(HEALTH));
  return (
    <>
      <div className="adm-head">
        <div>
          <button className="hth-back" onClick={back}>
            <Icon name="back" size={15} /> Back
          </button>
          <h1>{t?.title ?? " "}</h1>
          {t && (
            <p>
              {t.ticket_key ? <span className="mono">{t.ticket_key}</span> : "Local"}, {t.project_name}. {AGENT_LABELS[t.agent]} with{" "}
              {t.model_name || "no model yet"}, started by {t.by}. {fmtWhen(t.start)}
              {t.kind === "message" ? ". This is an answer in the chat." : t.kind === "retry" ? ". This is another try." : ""}
            </p>
          )}
        </div>
        {t && (
          <div className="hth-acts">
            <Link className="btn" to={`/investigations/${t.investigation_id}`}>
              Open the investigation
            </Link>
          </div>
        )}
      </div>
      {error && <div className="error">{error}</div>}
      {t && (
        <div className="adm-scroll">
          <Timeline t={t} />
          {t.bars.length > 0 && <LongestSteps bars={t.bars} />}
        </div>
      )}
    </>
  );
}

function Timeline({ t }: { t: HealthTimeline }) {
  const lanes = lanesOf(t);
  const end = Math.max(1, ...t.bars.map((b) => b.start_ms + b.ms));
  const step = STEPS.find((s) => end / s <= 7) ?? end;
  const ticks = Array.from({ length: Math.ceil(end / step) }, (_, i) => i * step);
  const answers = sum(t.bars.filter((b) => b.lane === "answer"));
  const text = [why(t), answers > 0 && `The ${fmtMs(answers)} until a person answered don't count.`].filter(Boolean).join(" ");
  return (
    <section className="card hth-tl" aria-labelledby="hth-tl">
      <div className="hth-tlh">
        <div>
          <h2 id="hth-tl">{headline(t)}</h2>
          {text && <p>{text}</p>}
          {t.error && <p className="hth-err">{t.error}</p>}
        </div>
        <Key items={t.bars.some((b) => b.failed) ? [["now", "At work"], ["bad", "No answer or error"]] : [["now", "At work"]]} />
      </div>
      <div>
        <div className="hth-lane hth-ax">
          <span />
          <span className="hth-tr">
            {ticks.map((at) => (
              <i key={at} style={{ left: `${(at / end) * 100}%` }}>
                {at ? fmtMs(at).replace(".0 ", " ") : "Start"}
              </i>
            ))}
          </span>
          <span>Took</span>
          <span title="Of similar investigations in the last 30 days">p50</span>
          <span title="Of similar investigations in the last 30 days">p95</span>
        </div>
        {lanes.map((l) => (
          <LaneRow key={l.name} lane={l} end={end} ticks={ticks} usual={l.step ? t.usual[l.step] : undefined} />
        ))}
      </div>
    </section>
  );
}

function LaneRow({
  lane,
  end,
  ticks,
  usual,
}: {
  lane: Lane;
  end: number;
  ticks: number[];
  usual?: { p50: number | null; p95: number | null };
}) {
  const [over, setOver] = useState<Bar | null>(null);
  const more = usual && longer(lane.took, usual.p50) && lane.took - usual.p50! > 60_000;
  return (
    <div className={`hth-lane${lane.inside ? " in" : ""}`}>
      <span className="hth-ln" title={lane.name}>
        {lane.name}
      </span>
      <span className="hth-tr" role="img" aria-label={`${lane.name}: ${fmtMs(lane.took)} in ${lane.bars.length} parts`}>
        {ticks.map((at) => (
          <em key={at} style={{ left: `${(at / end) * 100}%` }} />
        ))}
        {lane.bars.map((b, i) => (
          <i
            key={i}
            className={`hth-bar${b.failed ? " bad" : ""}${lane.name === "A person answers" ? " idle" : ""}`}
            style={{ left: `${(b.start_ms / end) * 100}%`, width: `${(b.ms / end) * 100}%` }}
            onMouseEnter={() => setOver(b)}
            onMouseLeave={() => setOver(null)}
          />
        ))}
        {over && (
          <Tip at={((over.start_ms + over.ms / 2) / end) * 100} title={fmtMs(over.ms)}>
            <span>{barName(over)}</span>
          </Tip>
        )}
      </span>
      <b>{fmtMs(lane.took)}</b>
      <span className={more ? "hth-more" : "muted"}>{fmtMs(usual?.p50)}</span>
      <span className="muted">{fmtMs(usual?.p95)}</span>
    </div>
  );
}

const LONGEST = 8;

function LongestSteps({ bars }: { bars: Bar[] }) {
  const longest = bars.filter((b) => b.lane !== "answer").sort((a, b) => b.ms - a.ms).slice(0, LONGEST);
  return (
    <section className="card scroll hth-tb" aria-label="The longest steps">
      <table className="t">
        <thead>
          <tr>
            <th scope="col">The longest steps</th>
            <th scope="col" style={{ width: "30%" }}>Who</th>
            <th scope="col" className="num" style={{ width: "13%" }}>Began after</th>
            <th scope="col" className="num" style={{ width: "13%" }}>Took</th>
          </tr>
        </thead>
        <tbody>
          {longest.map((b, i) => (
            <tr key={i}>
              <th scope="row" className={b.failed ? "hth-more" : ""}>
                {barName(b)}
                {b.failed && b.lane !== "model" && ", with an error"}
              </th>
              <td>{["wait", "files", "index"].includes(b.lane) ? "LUMINA" : agentName(b.agent)}</td>
              <td className="num">{b.start_ms < 500 ? "at once" : fmtMs(b.start_ms)}</td>
              <td className="num">
                <b>{fmtMs(b.ms)}</b>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
