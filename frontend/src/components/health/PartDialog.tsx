import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { adminApi, healthApi, sandboxApi, trackersApi, type HealthNow, type HealthPart } from "../../api";
import { fmtMs, fmtSize, partText, roundTime, roundUp, STATE_TAGS, STATE_WORDS } from "../../health";
import { useAsync } from "../../useAsync";
import { Dialog } from "../Dialog";
import { Key, path, Strip } from "./bits";

/** Asks the part itself if it works. Not for all: the others are looked at by "Check now". */
function testOf(p: HealthPart): (() => Promise<{ ok: boolean; said: string }>) | null {
  const id = p.id.split(":")[1];
  if (p.kind === "tracker") return () => trackersApi.test(id).then((r) => ({ ok: r.ok, said: r.message }));
  if (p.kind === "model" && p.state !== "off") return () => adminApi.testProxy(id).then((r) => ({ ok: r.ok, said: r.message }));
  if (p.kind === "sandbox" && p.state !== "off") return () => sandboxApi.test().then((r) => ({ ok: r.ok, said: r.text }));
  return null;
}

/** One part: how it is, what it stops, and what to do. */
export function PartDialog({
  part,
  onClose,
  reload,
}: {
  part: HealthNow["parts"][number];
  onClose: () => void;
  reload: () => void;
}) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState("");
  const [said, setSaid] = useState<{ ok: boolean; said: string } | null>(null);
  const t = partText(part);
  const bad = part.state === "fail" || part.state === "warn";
  const test = testOf(part);
  // Not the only one: then nothing could start any more.
  const canSwitchOff = bad && part.kind === "model" && part.facts.others > 0 && !["401", "403"].includes(part.facts.problem);

  async function run(what: string, job: () => Promise<{ ok: boolean; said: string }>) {
    setBusy(what);
    setSaid(null);
    const started = performance.now();
    try {
      const r = await job();
      setSaid({ ...r, said: what === "test" ? `${r.said.trim()} (${fmtMs(performance.now() - started)})` : r.said });
      reload();
    } catch (e) {
      setSaid({ ok: false, said: (e as Error).message });
    } finally {
      setBusy("");
    }
  }

  return (
    <Dialog title={t.name} className="hth-dlg" onClose={onClose}>
      <span className={`tag ${STATE_TAGS[part.state]} hth-tag`}>{STATE_WORDS[part.state]}</span>
      <p className="hth-lead">{t.lead}</p>
      {part.kind === "model" && part.state !== "off" && <ModelChart part={part} />}
      {part.kind === "disk" && <DiskChart part={part} />}
      {!["model", "disk", "work"].includes(part.kind) && part.state !== "off" && <Strip hours={part.hours} bad={t.bad} big />}
      {bad && (
        <dl className="hth-dd">
          <div>
            <dt>What it stops</dt>
            <dd>{t.stops}</dd>
          </div>
          <div>
            <dt>What to do</dt>
            <dd>{t.todo}</dd>
          </div>
        </dl>
      )}
      {said && (
        <p className={`hth-said${said.ok ? "" : " bad"}`} role="status">
          {said.said}
        </p>
      )}
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Close
        </button>
        {test && (
          <button className="btn" disabled={!!busy} onClick={() => void run("test", test)}>
            {busy === "test" ? "Testing…" : "Test now"}
          </button>
        )}
        {canSwitchOff && (
          <button
            className="btn"
            disabled={!!busy}
            onClick={() =>
              void run("off", async () => {
                await adminApi.updateModel(part.facts.model_id, { enabled: false });
                return { ok: true, said: `${part.name} is switched off. Under Models you can switch it on again.` };
              })
            }
          >
            Switch it off
          </button>
        )}
        {bad && t.fix && (
          <button className="btn pri" onClick={() => navigate(t.fix!.to)}>
            {t.fix.text}
          </button>
        )}
      </div>
    </Dialog>
  );
}

interface Line {
  /** x from 0 to 1. */
  points: ([number, number] | null)[];
  top: number;
  fmt: (v: number) => string;
  title: string;
  keyText?: string;
  /** The dashed line: two points. */
  dashed?: [[number, number], [number, number]];
  labels: [string, number][];
}

function LineChart({ points, top, fmt, title, keyText, dashed, labels }: Line) {
  const at = ([x, y]: [number, number]): [number, number] => [x * 100, 100 - (y / top) * 100];
  const drawn = points.map((p) => p && at(p));
  const last = drawn.filter((p) => p !== null).at(-1);
  const value = points.filter((p) => p !== null).at(-1);
  if (!last || !value) return null;
  return (
    <div>
      <div className="hth-lct">
        <b>{title}</b>
        {keyText && <Key items={[["dash", keyText]]} />}
      </div>
      <div className="hth-lp">
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label={`${title}: now ${fmt(value[1])}`}>
          <path d="M0 0H100M0 50H100" stroke="#e6e8ee" vectorEffect="non-scaling-stroke" />
          <path d="M0 100H100" stroke="#c2c8d4" vectorEffect="non-scaling-stroke" />
          {dashed && (
            <path d={path(dashed.map(at))} fill="none" stroke="#566074" strokeWidth="1.5" strokeDasharray="6 4" vectorEffect="non-scaling-stroke" />
          )}
          <path d={path(drawn)} fill="none" stroke="#3451d1" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
        </svg>
        <span className="hth-y" style={{ top: 0 }}>
          {fmt(top)}
        </span>
        <span className="hth-y" style={{ top: "50%" }}>
          {fmt(top / 2)}
        </span>
        <i className="hth-dot" style={{ left: `${last[0]}%`, top: `${last[1]}%` }} />
        <span className="hth-dl" style={{ left: `${last[0]}%`, top: `${last[1]}%` }}>
          {fmt(value[1])}
        </span>
      </div>
      <div className="hth-lx">
        {labels.map(([text, x], i) => (
          <span key={text} style={{ left: `${x * 100}%`, transform: `translateX(${i === 0 ? 0 : i === labels.length - 1 && x > 0.9 ? -100 : -50}%)` }}>
            {text}
          </span>
        ))}
      </div>
    </div>
  );
}

const DAY = 86_400_000;
const DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long" });

/** How long an answer took in the last 24 hours, beside the usual time. */
function ModelChart({ part }: { part: HealthPart }) {
  const { data } = useAsync(() => healthApi.chart(part.id), [part.id, part.since]);
  if (!data?.some((p) => p.value != null)) return null;
  const usual: number | null = part.facts.usual_ms;
  const most = Math.max(usual ?? 0, ...data.map((p) => p.value ?? 0));
  const n = data.length;
  return (
    <LineChart
      title="Time for an answer (p50)"
      keyText={usual ? `Usual: ${fmtMs(usual)}` : undefined}
      points={data.map((p, i) => (p.value == null ? null : [(i + 0.5) / n, p.value]))}
      top={roundTime(most * 1.05)}
      fmt={(v) => fmtMs(v).replace(".0 ", " ")}
      dashed={usual ? [[0, usual], [1, usual]] : undefined}
      labels={[["24 hours ago", 0], ["now", 1]]}
    />
  );
}

/** The free space of the last 30 days, and when it ends if it goes on like this. */
function DiskChart({ part }: { part: HealthPart }) {
  const { data } = useAsync(() => healthApi.chart(part.id), [part.id]);
  if (!data || data.length < 4) return null;
  const from = new Date(data[0].at).getTime();
  const now = Date.now();
  const days: number | null = part.facts.days;
  // As far ahead as the past days that are shown, at most.
  const end = days != null && days * DAY < now - from ? now + days * DAY : null;
  const width = (end ?? now) - from;
  const free: number = part.facts.free;
  const today = (now - from) / width;
  const labels: [string, number][] = [[DATE.format(from), 0], ["today", today]];
  if (end) labels.push([DATE.format(end), 1]);
  return (
    <LineChart
      title="Free space"
      keyText={end ? "If it goes on like this" : undefined}
      points={[...data.map((p): [number, number] => [(new Date(p.at).getTime() - from) / width, p.value ?? 0]), [today, free]]}
      top={roundUp(Math.max(free, ...data.map((p) => p.value ?? 0)) / 1024 ** 3) * 1024 ** 3}
      fmt={fmtSize}
      dashed={end ? [[today, free], [1, 0]] : undefined}
      labels={labels}
    />
  );
}
