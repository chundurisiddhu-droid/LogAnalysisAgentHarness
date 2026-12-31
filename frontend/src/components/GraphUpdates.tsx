// The code graphs that come in by themselves, on a project's graph page (F-41): how it stands, what
// a person can do about it, and what came in.

import { useState, type ReactNode } from "react";
import { graphApi, type GraphPage, type GraphUpdates as Updates, type GraphVersion } from "../api";
import { count, fmtBytes, fmtWhen, minutesAgo } from "../format";
import {
  daysText,
  failedText,
  outcomeSentence,
  outcomeText,
  stateTag,
  teamText,
  when,
  type TeamFolder,
} from "../graphUpdates";
import { Dialog } from "./Dialog";
import { Snippet } from "./Snippet";

/** What to ask the team whose jobs build the graphs. */
export function TeamDialog({
  folders,
  testedBuilds,
  onClose,
}: {
  folders: TeamFolder[];
  testedBuilds: string[];
  onClose: () => void;
}) {
  return (
    <Dialog title="What to ask the Graphify team" onClose={onClose} wide>
      <p className="gu-p">
        Their job puts the graph into a folder on this server, and LUMINA does the rest. Send them this.
      </p>
      <div className="gu-text">
        <Snippet title="Text for the team" text={teamText(folders, testedBuilds)} />
      </div>
      <p className="gu-p muted">
        Their job runs as a user on this server, which needs the right to write into these folders. The
        setup guide says how (docs/17-setup-guide.md, "New code graphs by themselves").
      </p>
      <div className="dlg-actions">
        <button type="button" className="btn pri" onClick={onClose}>
          Close
        </button>
      </div>
    </Dialog>
  );
}

function FailedDialog({ text, onClose }: { text: string; onClose: () => void }) {
  return (
    <Dialog title="Tell the Graphify team" onClose={onClose} wide>
      <div className="gu-text">
        <Snippet title="Text for the team" text={text} />
      </div>
      <div className="dlg-actions">
        <button type="button" className="btn pri" onClick={onClose}>
          Close
        </button>
      </div>
    </Dialog>
  );
}

const STEPS = [
  ["wait", "Copied into the folder"],
  ["take", "Taken by LUMINA"],
  ["check", "Checked"],
  ["live", "Live"],
] as const;

function Steps({ stage }: { stage: string }) {
  const at = STEPS.findIndex(([k]) => k === stage);
  return (
    <ol className="gu-steps" aria-label="How far it is">
      {STEPS.map(([k, label], i) => (
        <li key={k} className={i < at ? "done" : i === at ? "now" : undefined} aria-current={i === at || undefined}>
          {label}
        </li>
      ))}
    </ol>
  );
}

/** One or two sentences: how it stands. */
function Words({ u, v, live, several }: { u: Updates; v?: GraphVersion; live?: GraphVersion; several: boolean }) {
  const last = u.arrivals[0];
  const stays = !live
    ? "No graph is live yet."
    : several
      ? "What people can choose stays as it is."
      : `v${live.number} stays live.`;
  const came = last && v ? ` came ${when(v.created_at)}` : "";
  const flagged = (r: string) => v?.checks.filter((c) => c.result === r).length ?? 0;
  switch (u.state) {
    case "problem":
      return <>{u.problem}</>;
    case "locked":
      return <>LUMINA takes no graph while the project is locked.</>;
    case "coming":
      if (u.coming?.stage === "wait")
        return (
          <>
            <b className="mono">{u.coming.filename}</b> is still being copied, {fmtBytes(u.coming.size)} so
            far. LUMINA takes it when it is complete.
          </>
        );
      if (u.coming?.stage === "take")
        return (
          <>
            <b className="mono">{u.coming.filename || "A graph"}</b> is complete. LUMINA takes it now.
          </>
        );
      return (
        <>
          v{v?.number} is being checked.{" "}
          {!live ? "No graph is live" : several ? "What people can choose stays as it is" : `v${live.number} stays live`}{" "}
          until every check has passed.
        </>
      );
    case "waiting":
      if (v?.source_state === "waits" && flagged("warn") === 1)
        return (
          <>
            v{v.number}
            {came}. It didn't go live by itself, because the source code in the folder doesn't fit this graph. {stays}
          </>
        );
      return v?.result === "warn" ? (
        <>
          v{v.number}
          {came} with {count(flagged("warn"), "warning")}, so it didn't go live by itself. {stays}
        </>
      ) : (
        <>
          v{v?.number}
          {came} and passed every check. It didn't go live, because new graphs were on hold. {stays}
        </>
      );
    case "stopped":
      return (
        <>
          v{v?.number}
          {came}, but {flagged("fail") ? `${count(flagged("fail"), "check")} failed` : "it couldn't be read"}.{" "}
          {stays}
        </>
      );
    case "hold":
      return (
        <>
          {u.hold_by} chose this {when(u.hold_at)}. New graphs are kept and checked, but none goes live by
          itself.{v && ` The newest one is v${v.number}.`}
        </>
      );
    case "quiet":
      return (
        <>
          No graph came for more than {daysText(u.quiet_days)}. The last one came {when(last?.arrived_at)}.
          Ask the Graphify team whether their job still runs. {stays}
        </>
      );
    case "first":
    case "hand":
      return <>No graph has come in by itself yet. When one lies in the folder, LUMINA takes it.</>;
    case "ok":
      return (
        <>
          The last graph came {when(last?.arrived_at)}. {last && outcomeSentence(last)}
        </>
      );
  }
}

/** The card above the versions. */
export function UpdatesCard({
  page,
  u,
  live,
  onShow,
  onLive,
  onChanged,
}: {
  page: GraphPage;
  u: Updates;
  live: GraphVersion | undefined;
  /** Show this version's checks. */
  onShow: (v: GraphVersion) => void;
  /** Open the dialog that makes this version live. */
  onLive: (v: GraphVersion) => void;
  onChanged: () => void;
}) {
  const [dialog, setDialog] = useState<"team" | "failed" | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [looked, setLooked] = useState(false);
  const v = page.versions.find((x) => x.id === u.version_id);
  const several = !!page.several;
  const tag = stateTag(u.state, several ? undefined : live?.number);
  const blocked = v?.result === "fail" && !page.access?.can_override;

  async function run(what: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    setLooked(false);
    try {
      await what();
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const change = (body: Parameters<typeof graphApi.setUpdates>[1]) =>
    run(() => graphApi.setUpdates(page.project_key, body));

  const acts: ReactNode[] = [];
  if (v && (u.state === "waiting" || u.state === "stopped" || u.state === "hold"))
    acts.push(
      <button key="show" className="btn" onClick={() => onShow(v)}>
        Read the checks
      </button>,
    );
  if (v && u.state === "stopped")
    acts.push(
      <button key="tell" className="btn" onClick={() => setDialog("failed")}>
        Tell the Graphify team
      </button>,
    );
  if (v && (u.state === "waiting" || u.state === "stopped"))
    acts.push(
      <button key="keep" className="btn" disabled={busy} onClick={() => change({ settled_number: v.number })}>
        {live && !several ? `Keep v${live.number}` : "Leave it for now"}
      </button>,
    );
  if (v && u.state === "waiting" && !blocked)
    acts.push(
      <button key="live" className="btn pri" onClick={() => onLive(v)}>
        Make v{v.number} live…
      </button>,
    );
  if (u.state === "hold")
    acts.push(
      <button key="go" className="btn pri" disabled={busy} onClick={() => change({ hold: false })}>
        Let new graphs go live again
      </button>,
    );

  return (
    <section className={`card gu gu-${tag.tag}`} aria-label="New graphs arrive by themselves">
      <div className="gu-top">
        <span className={`tag ${tag.tag}`}>{tag.text}</span>
        <p className="gu-say" role="status">
          <Words u={u} v={v} live={live} several={several} />
        </p>
        {acts.length > 0 && <div className="gu-acts">{acts}</div>}
      </div>
      {u.coming && u.state === "coming" && <Steps stage={u.coming.stage} />}
      <div className="gu-facts">
        <span>
          Folder <span className="mono">{u.folder}</span>
        </span>
        <span>
          {u.looked_at ? `LUMINA looked ${minutesAgo(u.looked_at)}` : "LUMINA hasn't looked yet"}, every{" "}
          {u.every_minutes} minutes{" "}
          <button
            className="lk"
            disabled={busy || u.state === "locked"}
            onClick={() => run(async () => void (await graphApi.look(page.project_key), setLooked(true)))}
          >
            Look now
          </button>
          {looked && !u.coming && u.state !== "problem" && <span className="muted"> Nothing new there.</span>}
        </span>
        <label>
          Tell us when none came for{" "}
          <select
            value={u.quiet_days}
            disabled={busy}
            onChange={(e) => change({ quiet_days: Number(e.target.value) })}
          >
            {u.quiet_choices.map((d) => (
              <option key={d} value={d}>
                {daysText(d)}
              </option>
            ))}
          </select>
        </label>
        <button className="lk" onClick={() => setDialog("team")}>
          What to ask the Graphify team
        </button>
      </div>
      {u.left.length > 0 && (
        <p className="gu-p muted">
          LUMINA takes only .zip and .json files. It leaves alone: <span className="mono">{u.left.join(", ")}</span>
        </p>
      )}
      {error && <div className="error">{error}</div>}
      {dialog === "team" && (
        <TeamDialog
          folders={[{ name: page.project_name, folder: u.folder }]}
          testedBuilds={u.tested_builds}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "failed" && v && (
        <FailedDialog
          text={failedText(
            page.project_name,
            { arrived_at: v.created_at, filename: v.filename },
            v.status === "failed"
              ? [{ name: "Reading the file", detail: v.error }]
              : v.checks.filter((c) => c.result === "fail"),
            !!live,
          )}
          onClose={() => setDialog(null)}
        />
      )}
    </section>
  );
}

/** The tab "What came in", next to the versions. */
export function Arrivals({ u }: { u: Updates }) {
  if (!u.arrivals.length)
    return (
      <div className="gm-empty">
        <b>Nothing yet</b>
        <p>Every graph that comes in by itself is listed here, also one with the same code as before.</p>
      </div>
    );
  return (
    <table className="t">
      <thead>
        <tr>
          <th scope="col">Came</th>
          <th scope="col">File</th>
          <th scope="col">What LUMINA did</th>
        </tr>
      </thead>
      <tbody>
        {u.arrivals.map((a) => (
          <tr key={a.id}>
            <th scope="row" className="nowrap">
              {fmtWhen(a.arrived_at)}
            </th>
            <td className="long">
              {a.filename}
              <div className="muted" style={{ fontSize: 12.5 }}>
                {fmtBytes(a.size)}
              </div>
            </td>
            <td className="long wide">{outcomeText(a)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
