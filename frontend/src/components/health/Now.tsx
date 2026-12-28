import { useState } from "react";
import { Link } from "react-router-dom";
import { healthApi, type HealthNow } from "../../api";
import { count } from "../../format";
import { doingNow, fmtMs, HEALTH, partText } from "../../health";
import { Strip, StateIcon } from "./bits";

const HEADS = [
  ["fail", "Doesn't work"],
  ["warn", "Needs a look"],
] as const;

/** What works and what doesn't, what runs, and the last 24 hours in short. */
export function Now({ now, open, reload }: { now: HealthNow; open: (partId: string) => void; reload: () => void }) {
  const fine = now.parts.filter((p) => p.state === "ok" || p.state === "off");
  return (
    <>
      <Again now={now} reload={reload} />
      <div className="hth-now">
        <section className="card hth-parts" aria-label="Parts that LUMINA needs">
          {HEADS.map(([state, head]) => {
            const parts = now.parts.filter((p) => p.state === state);
            return (
              parts.length > 0 && (
                <div key={state}>
                  <h2 className="hth-gh">{head}</h2>
                  {parts.map((p) => {
                    const t = partText(p);
                    return (
                      <div className="hth-bad" key={p.id}>
                        <StateIcon state={p.state} />
                        <div className="hth-bt">
                          <b>{t.title}</b>
                          <span>{t.text}</span>
                        </div>
                        <Strip hours={p.hours} bad={t.bad} />
                        <button
                          className={state === "fail" ? "btn pri" : "btn"}
                          aria-label={`What to do: ${t.title}`}
                          onClick={() => open(p.id)}
                        >
                          What to do
                        </button>
                      </div>
                    );
                  })}
                </div>
              )
            );
          })}
          {fine.length > 0 && (
            <div>
              <h2 className="hth-gh">Works</h2>
              <ul className="hth-ok">
                {fine.map((p) => {
                  const t = partText(p);
                  return (
                    <li key={p.id}>
                      <button onClick={() => open(p.id)}>
                        <StateIcon state={p.used || p.facts.answered_at ? p.state : "off"} />
                        <span>
                          <b>{t.name}</b>
                          <small>{t.text}</small>
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </section>
        <div className="hth-side">
          <Running now={now} />
          <LastDay now={now} />
        </div>
      </div>
    </>
  );
}

/** Something works again: what failed because of it can be tried again. */
function Again({ now, reload }: { now: HealthNow; reload: () => void }) {
  const [busy, setBusy] = useState("");
  const [said, setSaid] = useState("");

  async function go(partId: string, ids: string[]) {
    setBusy(partId);
    try {
      const done = await healthApi.tryAgain(ids);
      const run = done.count ? `${done.count === ids.length && ids.length > 1 ? `All ${done.count} run` : count(done.count, "investigation runs", "investigations run")} again.` : "";
      setSaid([run, ...done.problems].filter(Boolean).join(" "));
      reload();
    } catch (e) {
      setSaid((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  return (
    <>
      {said && (
        <p className="hth-said" role="status">
          {said}
        </p>
      )}
      {now.again.map((a) => {
        const n = a.investigations.length;
        return (
          <div className="sv-bar" key={a.part_id} role="status">
            <span className="sv-bar-t">
              <b>{a.kind === "disk" ? "The disk has room again." : `${a.name} works again.`}</b>{" "}
              {count(n, "investigation")} failed because of it.
            </span>
            <button className="btn pri" disabled={!!busy} onClick={() => void go(a.part_id, a.investigations)}>
              {busy === a.part_id ? "Starting…" : n === 1 ? "Try it again" : `Try all ${n} again`}
            </button>
          </div>
        );
      })}
    </>
  );
}

function Running({ now }: { now: HealthNow }) {
  const working = now.running.filter((r) => r.doing !== "logs").length;
  const waits = now.waiting ? `${now.waiting} ${now.waiting === 1 ? "waits" : "wait"}` : "nobody waits";
  return (
    <section className="card home-card" aria-labelledby="hth-run">
      <div className="home-h">
        <h2 id="hth-run">Right now</h2>
        <span className="muted">
          {working} of {now.places} places busy, {waits}
        </span>
      </div>
      <div className="hth-slots" aria-hidden="true">
        {Array.from({ length: Math.min(now.places, 24) }, (_, i) => (
          <i key={i} className={i < working ? "on" : ""} />
        ))}
      </div>
      <ul className="home-list">
        {now.running.map((r) => (
          <li key={r.id}>
            <Link className="hth-run" to={`/investigations/${r.id}`}>
              <span>
                <b>{r.title}</b>
                <small>
                  {r.ticket_key ? <span className="mono">{r.ticket_key}</span> : "Local"}, {r.project_name}
                  {r.test_run && ", a test run"}
                </small>
              </span>
              <span className="hth-do">
                <b>{fmtMs(r.seconds * 1000)}</b>
                <small>{doingNow(r)}</small>
              </span>
            </Link>
          </li>
        ))}
        {now.running.length === 0 && <li className="home-empty">No investigation is at work.</li>}
      </ul>
    </section>
  );
}

function LastDay({ now }: { now: HealthNow }) {
  const [day, before] = now.days;
  const rows: [string, string, string, string?, string?][] = [
    ["Done", String(day.done), String(before.done)],
    ["Failed", String(day.failed), String(before.failed), "See them", `${HEALTH}/failed?days=1`],
    ["Usual time for one", fmtMs(day.p50) || "None", fmtMs(before.p50) || "none", "See why", `${HEALTH}/times?days=1`],
    ["Longest wait for a free place", fmtMs(day.longest_wait) || "None", fmtMs(before.longest_wait) || "none"],
  ];
  return (
    <section className="card home-card" aria-labelledby="hth-day">
      <div className="home-h">
        <h2 id="hth-day">Last 24 hours</h2>
        <span className="muted">In brackets: the day before</span>
      </div>
      <dl className="hth-sum">
        {rows.map(([name, value, old, link, to]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>
              {value} <span>({old})</span>
              {to && (name !== "Failed" || day.failed > 0) && <Link to={to}>{link}</Link>}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
