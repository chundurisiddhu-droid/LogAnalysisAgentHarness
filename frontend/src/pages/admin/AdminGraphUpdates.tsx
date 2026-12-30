import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { graphApi, type GraphChoiceAdmin, type GraphUpdatesAdmin } from "../../api";
import { TeamDialog } from "../../components/GraphUpdates";
import { count, fmtDay, fmtWhen } from "../../format";
import { needsYou, outcomeText, stateTag } from "../../graphUpdates";
import { list } from "../../runs";
import { softwareOf } from "../../software";
import { useAsync } from "../../useAsync";

function Off({ data, busy, onSwitch }: { data: GraphUpdatesAdmin; busy: boolean; onSwitch: () => void }) {
  return (
    <section className="card gu-off">
      <h2>Graphs that come in by themselves are switched off</h2>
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

/** Several versions of a code graph at the same time (F-57): the switch, and where people have a choice. */
function SeveralVersions() {
  const loaded = useAsync(graphApi.choice);
  const [changed, setChanged] = useState<GraphChoiceAdmin | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const data = changed ?? loaded.data;
  const go = useNavigate();

  async function flip(on: boolean) {
    setBusy(true);
    try {
      setChanged(await graphApi.switchChoice(on));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!data) return loaded.error ? <div className="error">{loaded.error}</div> : null;
  return (
    <section className="card gu-off" aria-labelledby="gc-h">
      <div className="gc-head">
        <h2 id="gc-h">Several versions at the same time</h2>
        <span className={`tag ${data.on ? "ok" : "old"}`}>{data.on ? "On" : "Off"}</span>
      </div>
      {data.on ? (
        <>
          <p>
            People choose the software version when they start an investigation. LUMINA reads it from the ticket, if the
            ticket names one: "Affects versions" in Jira, "Found In" in RTC. Another field can be set under{" "}
            <Link to="/admin/trackers">Jira and RTC</Link>.
          </p>
          {data.projects.length ? (
            <div className="scroll">
              <table className="t gm-list">
                <thead>
                  <tr>
                    <th scope="col">Project</th>
                    <th scope="col">People choose between</th>
                    <th scope="col">Chosen at first</th>
                  </tr>
                </thead>
                <tbody>
                  {data.projects.map((p) => (
                    <tr key={p.key} onClick={() => go(`/admin/projects/${p.key}/graph`)}>
                      <th scope="row" className="long wide" style={{ whiteSpace: "normal" }}>
                        <button className="gm-pick" onClick={() => go(`/admin/projects/${p.key}/graph`)}>
                          {p.name}
                        </button>
                      </th>
                      <td className="long">{list(p.versions.map(softwareOf))}</td>
                      <td className="long">{p.versions.filter((v) => v.id === p.default).map(softwareOf)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p>
              No project has two live versions yet, so nobody has to choose. Open the code graph of a project and make a
              graph of another software version live.
            </p>
          )}
          <p className="muted">
            Switched off, every new investigation uses the version that is chosen at first. The other versions are kept.
          </p>
        </>
      ) : (
        <>
          <p>
            Today one version of each project's code graph is live, and every new investigation uses it. When you switch
            this on:
          </p>
          <ol>
            <li>
              Several software versions can be live, such as 1.2.2 and 1.2.3. People choose one when they start an
              investigation or run it again.
            </li>
            <li>
              LUMINA reads the version from the Jira or RTC ticket and chooses it, if there is a code graph of it. People
              can change it.
            </li>
            <li>
              A newer graph of a version takes the place of the older one. A new version joins the list and is chosen at
              first, unless someone says otherwise.
            </li>
          </ol>
          <p className="muted">Projects with one live version look the same as before.</p>
        </>
      )}
      {error && <div className="error">{error}</div>}
      <div>
        <button className={`btn${data.on ? "" : " pri"}`} disabled={busy} onClick={() => flip(!data.on)}>
          {data.on ? "Let only one version be live" : "Let several versions be live"}
        </button>
      </div>
    </section>
  );
}

/** /admin/graph-updates: the code graphs that come in by themselves (F-41): the switch, and how every
 * project stands. And whether several versions can be live (F-57). */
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
      <SeveralVersions />
      {team && data && (
        <TeamDialog folders={rows} testedBuilds={data.tested_builds} onClose={() => setTeam(false)} />
      )}
    </>
  );
}
