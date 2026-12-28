import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { healthApi, type HealthFailure, type HealthFailures, type HealthFilter, type HealthPart } from "../../api";
import { count, fmtWhen, inText, shorten } from "../../format";
import { BY_MODEL, HEALTH, listed, partPage, PERIODS, REASONS, roundUp, slots } from "../../health";
import { useAsync } from "../../useAsync";
import { Icon } from "../Icon";
import { Key, Tip } from "./bits";

const FIRST = 6;

/** How many failed, why, and what LUMINA got over by itself. */
export function Failures({
  filter,
  parts,
  say,
}: {
  filter: HealthFilter;
  parts: HealthPart[];
  /** Puts it in short beside the period and the project. */
  say: (text: string) => void;
}) {
  const { data, error, reload } = useAsync(() => healthApi.failures(filter), [filter.days, filter.project]);
  const short = data ? failedInShort(data, PERIODS[filter.days].before) : "";
  useEffect(() => {
    say(short);
    return () => say("");
  }, [say, short]);
  if (!data) return error ? <div className="error">{error}</div> : null;
  return (
    <>
      <div className="hth-two">
        <PerDay data={data} per={PERIODS[filter.days].per} />
        <WentOn data={data} />
      </div>
      <Causes failures={data.failures} parts={parts} reload={reload} />
    </>
  );
}

/** "6 of 85 failed, 2 of 90 in the 7 days before." */
export function failedInShort(data: HealthFailures, before: string): string {
  const of = (n: { done: number; failed: number }) => `${n.failed} of ${n.done + n.failed}`;
  return `${of(data.now)} failed, ${of(data.before)} in ${before}.`;
}

function PerDay({ data, per }: { data: HealthFailures; per: string }) {
  const [over, setOver] = useState<number | null>(null);
  const names = slots(data.edges);
  const top = roundUp(Math.max(4, ...data.parts.map((p) => p.done + p.failed)));
  const n = data.parts.length;
  return (
    <section className="card hth-ch" aria-labelledby="hth-per">
      <div className="hth-chh">
        <h2 id="hth-per">Investigations {per}</h2>
        <Key items={[["done", "Done"], ["bad", "Failed"]]} />
      </div>
      <div className="hth-plot">
        <span className="hth-y" style={{ top: 0 }}>
          {top}
        </span>
        <span className="hth-y" style={{ top: "50%" }}>
          {top / 2}
        </span>
        <div className="hth-cols" role="list">
          {data.parts.map((p, i) => (
            <div
              key={i}
              role="listitem"
              className="hth-col"
              aria-label={`${names[i].title}: ${p.done} done, ${p.failed} failed`}
              onMouseEnter={() => setOver(i)}
              onMouseLeave={() => setOver(null)}
            >
              {p.failed > 0 && <span className="hth-n">{p.failed}</span>}
              {p.failed > 0 && <i className="bad" style={{ height: `${(p.failed / top) * 100}%` }} />}
              {p.done > 0 && <i className="done" style={{ height: `${(p.done / top) * 100}%` }} />}
            </div>
          ))}
        </div>
        {over !== null && data.parts[over] && (
          <Tip at={((over + 0.5) / n) * 100} title={names[over].title}>
            <span>{data.parts[over].done} done</span>
            <span>{data.parts[over].failed} failed</span>
          </Tip>
        )}
      </div>
      <div className="hth-x" aria-hidden="true">
        {names.map((s, i) => (
          <span key={i}>{s.label}</span>
        ))}
      </div>
    </section>
  );
}

function WentOn({ data }: { data: HealthFailures }) {
  const rows: [string, string, number][] = [
    ["A tool gave an error", "The agent saw it and tried another way", data.tool_errors],
    ["A Python script ran too long", "LUMINA stopped it at the time limit", data.time_limits],
    ["The tag is not on the ticket", "The report is there, you can add the tag on its page", data.tags],
    ["An attachment wasn't downloaded", "People see it when they choose the files", data.downloads],
  ];
  return (
    <section className="card home-card" aria-labelledby="hth-on">
      <h2 id="hth-on">Went wrong, but LUMINA went on</h2>
      <ul className="home-list">
        {rows.map(([title, text, n]) => (
          <li className="hth-small" key={title}>
            <span>
              <b>{title}</b>
              <small>{text}</small>
            </span>
            <b>{n.toLocaleString("en-GB")}</b>
          </li>
        ))}
      </ul>
    </section>
  );
}

interface Cause {
  key: string;
  reason: string;
  model: string;
  list: HealthFailure[];
}

/** The same reason once, that with the most first. What a model did is its own. */
export function causesOf(failures: HealthFailure[]): Cause[] {
  const found = new Map<string, Cause>();
  for (const f of failures) {
    const model = BY_MODEL.has(f.reason) ? f.model_name : "";
    const key = `${f.reason} ${model}`;
    const cause = found.get(key) ?? { key, reason: f.reason, model, list: [] };
    cause.list.push(f);
    found.set(key, cause);
  }
  return [...found.values()].sort((a, b) => b.list.length - a.list.length);
}

function Causes({ failures, parts, reload }: { failures: HealthFailure[]; parts: HealthPart[]; reload: () => void }) {
  const causes = causesOf(failures);
  // The first one is open, until somebody opens another or closes it.
  const [picked, setPicked] = useState<string | null>(null);
  const open = picked ?? causes[0]?.key;
  return (
    <section className="card hth-causes" aria-labelledby="hth-why">
      <h2 id="hth-why">Why they failed</h2>
      {causes.length === 0 && <p className="hth-none">Nothing failed here in this time.</p>}
      {causes.map((c) => {
        const words = REASONS[c.reason] ?? REASONS.other;
        const projects = [...new Set(c.list.map((f) => f.project_name))];
        return (
          <div className="hth-cause" key={c.key}>
            <button
              className="hth-ch1"
              aria-expanded={open === c.key}
              onClick={() => setPicked(open === c.key ? "" : c.key)}
            >
              <span className="hth-c1">
                <b>{words.title(c.model)}</b>
                <small>{words.text}</small>
              </span>
              <span className="hth-c2">
                <b>{count(c.list.length, "investigation")}</b>
                <small>{projects.length > 3 ? `${projects.slice(0, 2).join(", ")} and ${projects.length - 2} more` : listed(projects)}</small>
              </span>
              <span className="hth-c3">Last: {inText(c.list[0].at)}</span>
              <Icon name="down" size={16} />
            </button>
            {open === c.key && <One cause={c} parts={parts} fix={words.fix} reload={reload} />}
          </div>
        );
      })}
    </section>
  );
}

/** The investigations that failed for one reason. */
function One({ cause, parts, fix, reload }: { cause: Cause; parts: HealthPart[]; fix?: string; reload: () => void }) {
  const [all, setAll] = useState(false);
  const [busy, setBusy] = useState(false);
  const [again, setAgain] = useState<Record<string, true>>({});
  const [said, setSaid] = useState("");
  const shown = all ? cause.list : cause.list.slice(0, FIRST);
  const can = cause.list.filter((f) => f.can && !again[f.investigation_id]).map((f) => f.investigation_id);
  const broken = parts.find(
    (p) =>
      (p.state === "fail" || p.state === "warn") &&
      (cause.reason === "disk" ? p.kind === "disk" : p.kind === "model" && p.name === cause.model),
  );

  async function retry(ids: string[]) {
    setBusy(true);
    setSaid("");
    try {
      const done = await healthApi.tryAgain(ids);
      if (done.count === ids.length) setAgain({ ...again, ...Object.fromEntries(ids.map((id) => [id, true as const])) });
      setSaid(done.problems.join(" "));
      reload();
    } catch (e) {
      setSaid((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <ul className="hth-inv">
        {shown.map((f) => (
          <li key={f.id}>
            <span>
              <b>{f.title}</b>
              <small>
                {f.ticket_key ? <span className="mono">{f.ticket_key}</span> : "Local"}, {f.project_name}
                {!BY_MODEL.has(f.reason) && f.error && `. ${shorten(f.error, 160)}`}
              </small>
            </span>
            <span>
              {fmtWhen(f.at)}
              <small>{f.by}</small>
            </span>
            <span className="hth-ia">
              {again[f.investigation_id] || !["failed", "completed", "cancelled"].includes(f.status) ? (
                <span className="tag level">Runs again</span>
              ) : f.status === "completed" ? (
                <span className="tag ok">Done since</span>
              ) : (
                f.can && (
                  <button className="btn" disabled={busy} aria-label={`Try again: ${f.title}`} onClick={() => void retry([f.investigation_id])}>
                    Try again
                  </button>
                )
              )}
              <Link className="hth-stop" to={`${HEALTH}/work/${f.id}`} aria-label={`Where it stopped: ${f.title}`}>
                Where it stopped
              </Link>
            </span>
          </li>
        ))}
      </ul>
      {said && (
        <p className="hth-said bad" role="status">
          {said}
        </p>
      )}
      <div className="hth-fix">
        <span>
          {broken &&
            (cause.reason === "disk"
              ? "The disk still needs a look. Free some space first."
              : `${cause.model} still ${broken.state === "fail" ? "gives no answer" : "is slow"}. Another model may be better for now.`)}
        </span>
        {!all && cause.list.length > FIRST && (
          <button className="lk" onClick={() => setAll(true)}>
            Show all {cause.list.length}
          </button>
        )}
        {broken ? (
          <Link className="btn" to={partPage(broken.id)}>
            What to do
          </Link>
        ) : (
          fix && (
            <Link className="btn" to={fix}>
              Repair it
            </Link>
          )
        )}
        {can.length > 1 && (
          <button className="btn" disabled={busy} onClick={() => void retry(can)}>
            Try all {can.length} again
          </button>
        )}
      </div>
    </>
  );
}
