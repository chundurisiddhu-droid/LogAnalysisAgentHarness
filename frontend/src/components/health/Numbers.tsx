import { Fragment, useState } from "react";
import { healthApi, type HealthFilter, type HealthLevel, type HealthNumber, type HealthSpread } from "../../api";
import { fmtMs, GROUPS, numberName, percent, PERIODS, roundTime, slots } from "../../health";
import { useAsync } from "../../useAsync";
import { path, Spark, Tip } from "./bits";
import { Percentiles } from "./Times";

const width = (w: string) => ({ width: w });
const num = (n: number) => n.toLocaleString("en-GB");

/** Every number that LUMINA measures, and the chosen one over the time. */
export function Numbers({ filter, row, pick }: { filter: HealthFilter; row: string; pick: (key: string) => void }) {
  const { data, error } = useAsync(() => healthApi.numbers(filter), [filter.days, filter.project]);
  if (!data) return error ? <div className="error">{error}</div> : null;
  const chosen = data.numbers.find((n) => n.key === row) ?? data.numbers[0];
  return (
    <div className="hth-nums">
      <section className="card hth-nt" aria-label="All numbers">
        <p className="hth-pn">
          <b>p50</b>: half are faster. <b>p95</b>: 95 of 100 are faster. <b>p99</b>: 99 of 100 are faster. <i>Italic</i>:
          fewer than 100 values. <span className="hth-more">Brown</span>: a third longer than in {PERIODS[filter.days].before}.
          {filter.project && " The pages, the database and the server are counted for all projects together."}
        </p>
        <div className="hth-ns">
          <table className="t">
            <thead>
              <tr>
                <th scope="col">What</th>
                <th scope="col" className="num" style={width("12%")}>Number</th>
                <th scope="col" className="num" style={width("11%")}>p50</th>
                <th scope="col" className="num" style={width("11%")}>p95</th>
                <th scope="col" className="num" style={width("11%")}>p99</th>
                <th scope="col" className="num" style={width("11%")}>Longest</th>
                <th scope="col" className="num" style={width("10%")}>Errors</th>
              </tr>
            </thead>
            <tbody>
              {GROUPS.map(([group, title]) => {
                const rows = data.numbers.filter((n) => n.group === group);
                return (
                  rows.length > 0 && (
                    <Fragment key={group}>
                      <tr className="hth-ng">
                        <th colSpan={7} scope="colgroup">{title}</th>
                      </tr>
                      {rows.map((n) => (
                        <tr key={n.key} className={n === chosen ? "on" : ""} onClick={() => pick(n.key)}>
                          <th scope="row">
                            <button aria-pressed={n === chosen} title={group === "tools" ? n.name : numberName(n)}>
                              <span>{numberName(n)}</span>
                            </button>
                          </th>
                          <td className="num">{num(n.count)}</td>
                          <Percentiles n={n} />
                          <td className="num">{fmtMs(n.now.longest)}</td>
                          <td className={`num${n.errors ? " hth-more" : ""}`}>{num(n.errors)}</td>
                        </tr>
                      ))}
                    </Fragment>
                  )
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
      <div className="hth-nr">
        <Chart filter={filter} number={chosen} />
        <Server levels={data.server} />
        <Tokens numbers={data.numbers} />
      </div>
    </div>
  );
}

const LINES = [
  ["p50", "#7488e2"],
  ["p95", "#3451d1"],
  ["p99", "#17256b"],
] as const;

/** With a few values a day, p95 and p99 are the longest one: then that is drawn instead. */
const drawnOf = (n: HealthNumber): [keyof HealthSpread, string, string][] =>
  n.group === "work"
    ? [["p50", "#7488e2", "p50"], ["longest", "#17256b", "Longest"]]
    : LINES.map(([p, color]) => [p, color, p]);

function Chart({ filter, number }: { filter: HealthFilter; number: HealthNumber }) {
  const { data, error } = useAsync(() => healthApi.numberChart(filter, number.key), [filter.days, filter.project, number.key]);
  const [over, setOver] = useState<number | null>(null);
  const lines = drawnOf(number);
  const parts = data?.parts ?? [];
  const names = data ? slots(data.edges) : [];
  const most = Math.max(...parts.flatMap((p) => lines.map(([k]) => p[k] ?? 0)), 1);
  const top = roundTime(most);
  const x = (i: number) => ((i + 0.5) / parts.length) * 100;
  const keys = number.group === "work" ? [...LINES.map(([p, c]) => [p, c, p] as const), ["longest", "#17256b", "Longest"] as const] : lines;
  return (
    <section className="card hth-ch" aria-labelledby="hth-line">
      <div className="hth-chh">
        <h2 id="hth-line">{numberName(number)}</h2>
        <span className="muted">{PERIODS[filter.days].per}</span>
      </div>
      <div className="hth-pk">
        {keys.map(([k, color, name]) => (
          <div key={k}>
            <span>
              {lines.some(([drawn]) => drawn === k) && <i style={{ background: color }} />}
              {name}
            </span>
            <b>{fmtMs(number.now[k]) || "–"}</b>
            <small>before: {fmtMs(number.before[k]) || "–"}</small>
          </div>
        ))}
      </div>
      {error && <div className="error">{error}</div>}
      <div className="hth-plot hth-pp">
        <span className="hth-y" style={{ top: 0 }}>{fmtMs(top).replace(".0 ", " ")}</span>
        <span className="hth-y" style={{ top: "50%" }}>{fmtMs(top / 2).replace(".0 ", " ")}</span>
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label={`${numberName(number)}, ${PERIODS[filter.days].per}`}>
          {lines.map(([k, color]) => (
            <path
              key={k}
              d={path(parts.map((p, i) => (p[k] == null ? null : [x(i), 100 - (p[k] / top) * 100])))}
              stroke={color}
              fill="none"
              strokeWidth="2"
              strokeLinejoin="round"
              strokeLinecap="round"
              vectorEffect="non-scaling-stroke"
            />
          ))}
        </svg>
        <div className="hth-cols">
          {parts.map((_, i) => (
            <div key={i} className="hth-col" onMouseEnter={() => setOver(i)} onMouseLeave={() => setOver(null)} />
          ))}
        </div>
        {over !== null && parts[over] && (
          <Tip at={x(over)} title={names[over].title}>
            <span>
              {parts[over].count
                ? `${lines.map(([k, , name]) => `${name} ${fmtMs(parts[over][k])}`).join(", ")}, ${num(parts[over].count)} in all`
                : "Nothing measured"}
            </span>
          </Tip>
        )}
      </div>
      <div className="hth-x hth-px" aria-hidden="true">
        {names.map((s, i) => (
          <span key={i}>{s.label}</span>
        ))}
      </div>
    </section>
  );
}

const LEVELS: Record<HealthLevel["kind"], (l: HealthLevel) => [string, (n: number | null) => string]> = {
  cpu: () => ["CPU", percent],
  memory: () => ["Memory", percent],
  busy: (l) => [`Busy places of ${l.full}`, (n) => (n == null ? "" : String(Math.round(n)))],
  connections: (l) => [`DB connections of ${l.full}`, (n) => (n == null ? "" : String(Math.round(n)))],
};

function Server({ levels }: { levels: HealthLevel[] }) {
  return (
    <section className="card scroll hth-tb" aria-label="Server">
      <table className="t">
        <thead>
          <tr>
            <th scope="col">Server</th>
            <th scope="col" className="num" style={width("14%")}>Now</th>
            <th scope="col" className="num" style={width("14%")}>p95</th>
            <th scope="col" className="num" style={width("14%")}>Most</th>
            <th scope="col" style={width("22%")}>Trend</th>
          </tr>
        </thead>
        <tbody>
          {levels.map((l) => {
            const [name, fmt] = LEVELS[l.kind](l);
            return (
              <tr key={l.kind}>
                <th scope="row">{name}</th>
                <td className="num">{fmt(l.now)}</td>
                <td className="num">{fmt(l.p95)}</td>
                <td className="num">{fmt(l.most)}</td>
                <td>
                  <Spark values={l.trend} full={l.full} label={`${name}, over the time`} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}

const thousand = (n: number | null) => (n == null ? "" : n < 1000 ? String(Math.round(n)) : `${Math.round(n / 1000)}k`);

function Tokens({ numbers }: { numbers: HealthNumber[] }) {
  const models = numbers.filter((n) => n.group === "models");
  if (!models.length) return null;
  return (
    <section className="card scroll hth-tb" aria-label="Tokens">
      <table className="t">
        <thead>
          <tr>
            <th scope="col">Tokens</th>
            <th scope="col" className="num" style={width("19%")} title="Written per second, p50">Per second</th>
            <th scope="col" className="num" style={width("18%")} title="How much the model read for one answer">Read, p95</th>
            <th scope="col" className="num" style={width("19%")} title="The part of what it read that the proxy still knew">From cache</th>
            <th scope="col" className="num" style={width("20%")} title="Too many requests at a time. LUMINA waits and tries again.">429 errors</th>
          </tr>
        </thead>
        <tbody>
          {models.map((n) => (
            <tr key={n.key}>
              <th scope="row" title={n.name}>{n.name}</th>
              <td className="num">{thousand(n.tokens_per_second)}</td>
              <td className="num">{thousand(n.read_p95)}</td>
              <td className="num">{n.cached_share == null ? "" : percent(n.cached_share * 100)}</td>
              <td className={`num${n.limited ? " hth-more" : ""}`}>{num(n.limited)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
