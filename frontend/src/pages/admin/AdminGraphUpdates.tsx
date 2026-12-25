import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { graphApi, type GraphUpdatesAdmin } from "../../api";
import { TeamDialog } from "../../components/GraphUpdates";
import { count, fmtDay, fmtWhen } from "../../format";
import { needsYou, outcomeText, stateTag } from "../../graphUpdates";

function Off({ data, busy, onSwitch }: { data: GraphUpdatesAdmin; busy: boolean; onSwitch: () => void }) {
  return (
    <section className="card gu-off">
      <h2>This is switched off</h2>
      <p>
        Today someone uploads each graph by hand, on the project's code graph page. That goes on working. When
        you switch this on:
      </p>
      <ol>
        <li>
          Every project gets a folder of its own in <span className="mono">{data.folder}</span>. The job that
          builds the project's graph puts the new one there.
        </li>
        <li>
          LUMINA looks into the folders every {data.every_minutes} minutes, takes a new graph and checks it.
          The same code again is skipped.
        </li>
        <li>
          The graph goes live by itself when every check passes. If one finds something, the old graph stays
          live, and you see it here.
        </li>
      </ol>
      <div>
        <button className="btn pri" disabled={busy} onClick={onSwitch}>
          Switch it on
        </button>
      </div>
    </section>
  );
}

/** /admin/graph-updates: the code graphs that come in by themselves (F-41): the switch, and how every
 * project stands. */
export function AdminGraphUpdates() {
  const [data, setData] = useState<GraphUpdatesAdmin | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [team, setTeam] = useState(false);
  const go = useNavigate();

  useEffect(() => {
    const load = () =>
      graphApi.updates().then(
        (d) => {
          setData(d);
          setError(null);
        },
        (e: Error) => setError(e.message),
      );
    void load();
    const timer = window.setInterval(load, 15_000);
    return () => window.clearInterval(timer);
  }, []);

  async function flip(on: boolean) {
    setBusy(true);
    try {
      setData(await graphApi.switchUpdates(on));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const rows = data?.projects ?? [];
  const need = needsYou(rows);
  return (
    <>
      <div className="adm-head">
        <div>
          <h1>New code graphs</h1>
          <p>
            {data?.on
              ? `Graphs come in by themselves. ${need ? `${count(need, "project needs", "projects need")} you.` : "No project needs you."}`
              : "Let the job that builds the code graphs hand them to LUMINA."}
          </p>
        </div>
        {data?.on && (
          <div className="row-acts">
            <button className="btn" onClick={() => setTeam(true)}>
              What to ask the Graphify team
            </button>
            <button className="btn" disabled={busy} onClick={() => flip(false)}>
              Switch it off
            </button>
          </div>
        )}
      </div>
      {error && <div className="error">{error}</div>}
      {data && !data.on && <Off data={data} busy={busy} onSwitch={() => flip(true)} />}
      {data?.on && (
        <>
          <p className="gu-p muted">
            Each project has a folder in <span className="mono">{data.folder}</span>, named by its key. LUMINA
            looks there every {data.every_minutes} minutes.
          </p>
          <section className="card scroll" aria-label="Projects">
            {rows.length ? (
              <table className="t gm-list">
                <thead>
                  <tr>
                    <th scope="col">Project</th>
                    <th scope="col">Folder</th>
                    <th scope="col">Last graph came</th>
                    <th scope="col">Agents use</th>
                    <th scope="col">State</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p) => {
                    const tag = stateTag(p.state, p.live?.number);
                    return (
                      <tr key={p.key} onClick={() => go(`/admin/projects/${p.key}/graph`)}>
                        <th scope="row" className="long wide" style={{ whiteSpace: "normal" }}>
                          <button className="gm-pick" onClick={() => go(`/admin/projects/${p.key}/graph`)}>
                            {p.name}
                          </button>
                        </th>
                        <td className="mono">{p.key}/</td>
                        <td className="long">
                          {p.last ? fmtWhen(p.last.arrived_at) : <span className="muted">None yet</span>}
                          {p.last && <div className="muted gu-sub">{outcomeText(p.last)}</div>}
                        </td>
                        <td className="long">
                          {p.live ? (
                            <>
                              v{p.live.number}, {p.live.software_version || "software not given"}
                              <div className="muted gu-sub nowrap">code of {fmtDay(p.live.code_date)}</div>
                            </>
                          ) : (
                            <span className="muted">No graph</span>
                          )}
                        </td>
                        <td>
                          <span className={`tag ${tag.tag}`}>{tag.text}</span>
                          {p.problem && <div className="muted gu-sub long">{p.problem}</div>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            ) : (
              <div className="gm-empty">
                <b>No project yet</b>
                <p>Add one under Projects. Its folder is made by itself.</p>
              </div>
            )}
          </section>
        </>
      )}
      {team && data && (
        <TeamDialog folders={rows} testedBuilds={data.tested_builds} onClose={() => setTeam(false)} />
      )}
    </>
  );
}
