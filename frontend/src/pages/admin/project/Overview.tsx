import { Link } from "react-router-dom";
import {
  adminApi,
  peopleApi,
  type AdminNeed,
  type AdminProject,
  type AdminProjectUse,
  type Tracker,
} from "../../../api";
import { needText } from "../../../adminNeeds";
import { Icon } from "../../../components/Icon";
import { count, fmtDay, inText } from "../../../format";
import { fmtLines } from "../../../sourceTree";
import { useAsync } from "../../../useAsync";

const AND = new Intl.ListFormat("en-GB");

interface Row {
  ok: boolean;
  title: string;
  text: string;
  button: string;
  to: string;
}

/** What the agent gets of the code. Only the graph is no fault: a LUMINA Admin decides it. */
function sourceRow(use: AdminProjectUse, to: string): Row {
  if (!use.source_on)
    return {
      ok: true,
      title: "The agent gets only the code graph",
      text: "You can also give it the source code.",
      button: "Change",
      to,
    };
  if (!use.source_lines)
    return {
      ok: false,
      title: `There is no source code for version ${use.graph_number} of the code graph`,
      text: "The agent gets only the graph until the folder has the right code.",
      button: "Look at it",
      to,
    };
  return {
    ok: !!use.source_fits,
    title: "The agent gets the source code too",
    text: `${fmtLines(use.source_lines)} lines, ${use.source_fits ? "the same code as" : "but other code than"} version ${use.graph_number}`,
    button: "Open",
    to,
  };
}

/** What a project has and what it still needs, how much it is used, and what was changed last. */
export function Overview({
  project,
  use,
  needs,
  tracker,
}: {
  project: AdminProject;
  use?: AdminProjectUse;
  /** Only those of this project. */
  needs: AdminNeed[];
  tracker?: Tracker;
}) {
  const last = useAsync(() => adminApi.audit({ project_id: project.id, limit: 8 }), [project.id]);
  const people = useAsync(() => peopleApi.list({ project_id: project.id, limit: 1000 }), [project.id]);
  const at = `/admin/projects/${project.key}`;
  const own = (kinds: string[]) => needs.find((n) => kinds.includes(n.kind) || kinds.some((k) => k.endsWith("_") && n.kind.startsWith(k)));
  const todo = (n: AdminNeed): Row => ({ ok: false, ...needText(n, true) });
  const broken = tracker?.state && !tracker.state.ok ? tracker.state : null;
  const names = (people.data?.people ?? [])
    .filter((p) => !p.blocked_at && p.roles.some((r) => r.project_id === project.id && r.role !== "user"))
    .map((p) => p.name);

  const rows: Row[] = [];
  const noTracker = own(["no_tracker"]);
  if (noTracker) rows.push(todo(noTracker));
  else if (broken)
    rows.push({
      ok: false,
      title: `${tracker!.name} doesn't work`,
      text: `Since ${inText(broken.since)}: ${broken.message}`,
      button: "Fix it",
      to: "/admin/trackers",
    });
  else if (project.tracker)
    rows.push({
      ok: true,
      title: `Tickets come from ${project.tracker.name}`,
      text: project.ticket_prefixes.length
        ? `Only those that start with ${project.ticket_prefixes.join(", ")}`
        : "Every ticket there can be fetched",
      button: "Change",
      to: `${at}/tickets`,
    });
  const graph = own(["graph_", "no_graph"]);
  if (graph) rows.push(todo(graph));
  else if (use?.graph_number)
    rows.push({
      ok: true,
      title: `Version ${use.graph_number} of the code graph is live`,
      text: [use.graph_code_date && `Code of ${fmtDay(use.graph_code_date)}`, `live since ${inText(use.graph_live_at)}`]
        .filter(Boolean)
        .join(", ")
        .replace(/^l/, "L"),
      button: "Open",
      to: `${at}/graph`,
    });
  if (use?.graph_number) rows.push(sourceRow(use, `${at}/source`));
  const scripts = own(["scripts"]);
  if (scripts) rows.push(todo(scripts));
  const waits = own(["not_live"]);
  if (waits) rows.push(todo(waits));
  else if (use)
    rows.push({
      ok: true,
      title: use.skills ? `${count(use.skills, "skill")} of its own` : "It has no skills of its own yet",
      text: "It also gets the skills and instructions for all projects.",
      button: use.skills ? "Open" : "Add one",
      to: `${at}/skills`,
    });
  const asks = own(["access_"]);
  if (asks) rows.push(todo(asks));
  if (people.data)
    rows.push({
      ok: true,
      title: names.length
        ? `${AND.format(names.length > 3 ? [...names.slice(0, 2), `${names.length - 2} more`] : names)} ${names.length === 1 ? "looks" : "look"} after it`
        : "Only LUMINA Admins look after it",
      text: names.length
        ? "They change its skills, or bring its code graph."
        : "You can let someone else change its skills, or bring its code graph.",
      button: names.length ? "Open" : "Add someone",
      to: `${at}/people`,
    });
  rows.push({
    ok: true,
    title: project.default_model ? `Investigations run with ${project.default_model.name}` : "People pick the model each time",
    text: [
      project.default_model ? "People can pick another model." : "You can set one that is chosen at first.",
      project.agent_choice ? "They can also pick an older agent, to compare it with the one flow." : "",
    ]
      .filter(Boolean)
      .join(" "),
    button: "Change",
    to: `${at}/settings`,
  });

  const open = rows.filter((r) => !r.ok).length;
  const locked = project.status === "locked";
  return (
    <div className="pr-two overview">
      <section className="card pr-has" aria-labelledby="ov-h">
        <div className="sv-h">
          <div>
            <h2 id="ov-h">
              {locked ? "This project is locked" : open === 0 ? "Ready for investigations" : open === 1 ? "One thing is open" : `${open} things are open`}
            </h2>
            <p>
              {locked
                ? `Nobody can start an investigation. ${project.locked_reason ? `Reason: ${project.locked_reason}` : ""}`
                : broken
                  ? "People can't fetch tickets until this works again. They can still start with files of their own."
                  : open
                    ? "People can already start investigations, but the agent works better once this is done."
                    : "The agent has everything it needs here."}
            </p>
          </div>
        </div>
        <ul className="pr-rows">
          {rows.map((r) => (
            <li key={r.title}>
              <span className={`pr-mark${r.ok ? " ok" : ""}`}>
                <Icon name={r.ok ? "check" : "warn"} size={14} />
                <span className="sr">{r.ok ? "Done" : "Open"}</span>
              </span>
              <span className="need-t">
                <b>{r.title}</b>
                <span>{r.text}</span>
              </span>
              <Link className="btn" to={r.to} aria-label={`${r.button}: ${r.title}`}>
                {r.button}
              </Link>
            </li>
          ))}
        </ul>
      </section>
      <section className="card pr-use" aria-labelledby="ov-n">
        <h2 id="ov-n">Last 30 days</h2>
        <div className="pr-nums">
          <span>
            <b>{use?.investigations.toLocaleString("en-GB") ?? "–"}</b> {use?.investigations === 1 ? "investigation" : "investigations"}
          </span>
          <span>
            <b>{use?.people.toLocaleString("en-GB") ?? "–"}</b> {use?.people === 1 ? "person" : "people"}
          </span>
        </div>
        <h2>Last changes here</h2>
        <ul className="home-list changes">
          {(last.data?.events ?? []).map((e) => (
            <li key={e.id}>
              <span>{e.summary}</span>
              <span className="muted">
                {e.actor}, {inText(e.at)}
              </span>
            </li>
          ))}
          {last.data?.events.length === 0 && <li className="home-empty">Nothing yet.</li>}
        </ul>
        <Link to={`/admin/audit?project=${project.key}`}>All changes in the audit log</Link>
      </section>
    </div>
  );
}
