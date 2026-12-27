import { Link } from "react-router-dom";
import { AGENT_LABELS, healthApi, type HealthFilter, type HealthNumber, type HealthTimes } from "../../api";
import { fmtMs, fmtSize, HEALTH, isLonger, longer, PERIODS, STEP_WORDS, toolWords } from "../../health";
import { useAsync } from "../../useAsync";
import { Icon } from "../Icon";
import { Key, Spark } from "./bits";

const TOOLS = 6;

/** How long an investigation takes, and where the time goes. */
export function Times({ filter }: { filter: HealthFilter }) {
  const { data, error } = useAsync(() => healthApi.times(filter), [filter.days, filter.project]);
  if (!data) return error ? <div className="error">{error}</div> : null;
  const { before } = PERIODS[filter.days];
  return (
    <>
      <InShort data={data} before={before} />
      <div className="hth-two">
        <Steps data={data} filter={filter} />
        <LongestOnes data={data} />
      </div>
      <div className="hth-two">
        <Models numbers={data.numbers} />
        <Tools numbers={data.numbers} />
      </div>
    </>
  );
}

function InShort({ data, before }: { data: HealthTimes; before: string }) {
  const [whole, wait] = ["whole", "wait"].map((key) => data.numbers.find((n) => n.key === key)!);
  const logs = data.logs[0];
  const few = whole.now.count < 100;
  const time = (name: string, now: number | null, old: number | null, more: boolean) => ({
    name,
    value: fmtMs(now) || "None",
    text: old == null ? `none in ${before}` : `${fmtMs(old)} in ${before}`,
    more,
  });
  const tiles = [
    time("Usual time for one (p50)", whole.now.p50, whole.before.p50, isLonger(whole, "p50")),
    time("95 of 100 are faster (p95)", whole.now.p95, whole.before.p95, isLonger(whole, "p95")),
    {
      ...time("99 of 100 are faster (p99)", whole.now.p99, whole.before.p99, isLonger(whole, "p99")),
      ...(few && whole.now.count ? { text: `a hint, only ${whole.now.count} were done` } : {}),
    },
    time("Longest wait for a free place", wait.now.longest, wait.before.longest, longer(wait.now.longest, wait.before.longest) && wait.now.longest! > 60_000),
    {
      name: "Logs per investigation",
      value: fmtSize(logs?.now) || "None",
      text: logs?.before == null ? `none in ${before}` : `${fmtSize(logs.before)} in ${before}`,
      more: false,
    },
  ];
  return (
    <section className="card hth-tiles" aria-label="In short">
      {tiles.map((t) => (
        <div key={t.name}>
          <span>{t.name}</span>
          <b>{t.value}</b>
          <small className={t.more ? "hth-more" : ""}>{t.text}</small>
        </div>
      ))}
    </section>
  );
}

/** Were enough done, now and before, to compare them? */
function enough(data: HealthTimes): boolean {
  const whole = data.numbers.find((n) => n.key === "whole");
  return !!whole && Math.min(whole.now.count, whole.before.count) >= 10;
}

/** Did this step take much longer than before? One slow investigation of a few says nothing. */
function grew(data: HealthTimes, s: HealthTimes["steps"][number]): boolean {
  return enough(data) && s.now != null && s.before != null && longer(s.now, s.before) && s.now - s.before > 30_000;
}

/** Why the average took longer than before: the step that grew most, and logs that got larger. */
export function whyLonger(data: HealthTimes): string {
  const [worst] = data.steps
    .filter((s) => s.step !== "wait" && grew(data, s))
    .sort((a, b) => b.now! - b.before! - (a.now! - a.before!));
  if (!worst) return enough(data) ? "No step takes much longer than before." : "";
  const said = `${STEP_WORDS[worst.step]}: ${fmtMs(worst.now)} instead of ${fmtMs(worst.before)}.`;
  const [larger] = data.logs
    .slice(1)
    .filter((l) => longer(l.now, l.before))
    .sort((a, b) => b.now! - b.before! - (a.now! - a.before!));
  if (!["index", "files", "tools"].includes(worst.step) || !larger) return said;
  return `${said} ${larger.name} has larger logs: ${fmtSize(larger.now)} for each investigation, ${fmtSize(larger.before)} before.`;
}

function Steps({ data, filter }: { data: HealthTimes; filter: HealthFilter }) {
  // What is left over is mostly nothing.
  const steps = data.steps.filter((s) => s.step !== "other" || Math.max(s.now ?? 0, s.before ?? 0) >= 1000);
  const most = Math.max(1, ...steps.flatMap((s) => [s.now ?? 0, s.before ?? 0]));
  const { name, before } = PERIODS[filter.days];
  const why = whyLonger(data);
  return (
    <section className="card hth-ch" aria-labelledby="hth-steps">
      <div className="hth-chh">
        <h2 id="hth-steps">Where the time goes, on average</h2>
        <Key items={[["now", `Last ${name}`], ["was", before[0].toUpperCase() + before.slice(1)]]} />
      </div>
      <div className="hth-steps">
        {steps.map((s) => (
          <div className="hth-step" key={s.step}>
            <span className="hth-sn">{STEP_WORDS[s.step]}</span>
            <span className="hth-sb" aria-hidden="true">
              <i style={{ width: `${((s.now ?? 0) / most) * 100}%` }} />
              <i className="was" style={{ width: `${((s.before ?? 0) / most) * 100}%` }} />
            </span>
            <b>{fmtMs(s.now) || "–"}</b>
            <span className={`hth-sd${grew(data, s) ? " hth-more" : ""}`}>
              {s.before == null ? "" : `before: ${fmtMs(s.before)}`}
            </span>
          </div>
        ))}
      </div>
      {why && <p className="hth-why">{why}</p>}
    </section>
  );
}

function LongestOnes({ data }: { data: HealthTimes }) {
  return (
    <section className="card home-card" aria-labelledby="hth-long">
      <div className="home-h">
        <h2 id="hth-long">The longest ones</h2>
        <span className="muted">See where the time went</span>
      </div>
      <ul className="home-list">
        {data.longest.map((v) => (
          <li key={v.id}>
            <Link className="hth-slow" to={`${HEALTH}/work/${v.id}`}>
              <span>
                <b>{v.title}</b>
                <small>
                  {v.ticket_key ? <span className="mono">{v.ticket_key}</span> : "Local"}, {AGENT_LABELS[v.agent]}, {v.model_name}
                </small>
              </span>
              <b>{fmtMs(v.total_ms)}</b>
              <Icon name="right" size={16} />
            </Link>
          </li>
        ))}
        {data.longest.length === 0 && <li className="home-empty">None was done in this time.</li>}
      </ul>
    </section>
  );
}

/** The cells p50, p95 and p99 of a line, with what got longer in brown. */
export function Percentiles({ n }: { n: HealthNumber }) {
  return (
    <>
      {(["p50", "p95", "p99"] as const).map((p) => {
        const hint = p === "p99" && n.now.count > 0 && n.now.count < 100;
        return (
          <td
            key={p}
            className={`num${hint ? " hth-few" : isLonger(n, p) ? " hth-more" : ""}`}
            title={hint ? `Only ${n.now.count} values, so p99 is only a hint` : isLonger(n, p) ? `Before: ${fmtMs(n.before[p])}` : undefined}
          >
            {fmtMs(n.now[p])}
          </td>
        );
      })}
    </>
  );
}

const width = (w: string) => ({ width: w });

function Models({ numbers }: { numbers: HealthNumber[] }) {
  const models = numbers.filter((n) => n.group === "models");
  return (
    <section className="card scroll hth-tb" aria-label="Models">
      <table className="t">
        <thead>
          <tr>
            <th scope="col">Model</th>
            <th scope="col" className="num" style={width("14%")}>Answers</th>
            <th scope="col" className="num" style={width("12%")}>p50</th>
            <th scope="col" className="num" style={width("12%")}>p95</th>
            <th scope="col" className="num" style={width("12%")}>p99</th>
            <th scope="col" className="num" style={width("11%")}>Failed</th>
            <th scope="col" style={width("16%")}>Trend</th>
          </tr>
        </thead>
        <tbody>
          {models.map((n) => (
            <tr key={n.key}>
              <th scope="row" title={n.name}>{n.name}</th>
              <td className="num">{(n.count - n.errors).toLocaleString("en-GB")}</td>
              <Percentiles n={n} />
              <td className={`num${n.errors ? " hth-more" : ""}`}>{n.errors.toLocaleString("en-GB")}</td>
              <td>
                <Spark values={n.trend} label={`Time for an answer of ${n.name}, over the time`} />
              </td>
            </tr>
          ))}
          {models.length === 0 && (
            <tr>
              <td colSpan={7} className="muted">No model was used in this time.</td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
  );
}

function Tools({ numbers }: { numbers: HealthNumber[] }) {
  const tools = numbers
    .filter((n) => n.group === "tools" && n.now.p95 != null)
    .sort((a, b) => b.now.p95! - a.now.p95!)
    .slice(0, TOOLS);
  return (
    <section className="card scroll hth-tb" aria-label="Tools">
      <table className="t">
        <thead>
          <tr>
            <th scope="col">Slowest tools</th>
            <th scope="col" className="num" style={width("15%")}>Used</th>
            <th scope="col" className="num" style={width("15%")}>p50</th>
            <th scope="col" className="num" style={width("15%")}>p95</th>
            <th scope="col" className="num" style={width("16%")}>p99</th>
          </tr>
        </thead>
        <tbody>
          {tools.map((n) => (
            <tr key={n.key}>
              <th scope="row">
                {toolWords(n.name)}
                {toolWords(n.name) !== n.name && <small className="mono">{n.name}</small>}
              </th>
              <td className="num">{n.count.toLocaleString("en-GB")}</td>
              <Percentiles n={n} />
            </tr>
          ))}
          {tools.length === 0 && (
            <tr>
              <td colSpan={5} className="muted">No tool was used in this time.</td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
  );
}
