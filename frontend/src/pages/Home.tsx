import { useState } from "react";
import { Link } from "react-router-dom";
import {
  accessApi,
  api,
  ROLE_LABELS,
  type AccessProject,
  type AccessState,
  type InvestigationBrief,
} from "../api";
import { useAccess } from "../access";
import { useShell } from "../components/AppShell";
import { RequestActions, RequestChip, RequestText, useSend } from "../components/AskAccess";
import { Icon } from "../components/Icon";
import { StatusChip } from "../components/InvestigationsTable";
import { ReportLink } from "../components/ReportLink";
import { fmtWhen } from "../format";
import { useCompany, useUserName, type Role } from "../identity";
import { pageOf, whatTheyAre } from "../roles";
import { isAtWork, openId, runsText, startOf, statusOf } from "../runs";
import { useAsync } from "../useAsync";

const SHOWN = 20;

/** "Asha Rao gave you access to Gateway.", until the person closes it. */
function AccessNews({ news }: { news: AccessState["news"][number] }) {
  const { send, busy } = useSend();
  return (
    <div className="pa-news" role="status">
      <Icon name="check" size={17} />
      <span>
        {news.by} gave you access to {news.project_name}.
      </span>
      <button type="button" aria-label="Close" disabled={busy} onClick={() => void send(() => accessApi.seen(news.id))}>
        <Icon name="x" size={15} />
      </button>
    </div>
  );
}

const SEEN_KEY = "lumina.rolesSeen";
const roleId = (r: Role) => `${r.project_key} ${r.role} ${r.given_at}`;

/** "Kim Tanaka made you Project Admin of Gateway.", until the person closes it. With a company account
 * nobody gets a link, so a new role would come without a word. */
function RoleNews() {
  const company = useCompany();
  const [seen, setSeen] = useState(() => (localStorage.getItem(SEEN_KEY) ?? "").split("\n"));
  const fresh = company?.name && !company.admin ? company.roles.filter((r) => !seen.includes(roleId(r))) : [];
  if (!company || fresh.length === 0) return null;
  const close = () => {
    const now = company.roles.map(roleId);
    localStorage.setItem(SEEN_KEY, now.join("\n"));
    setSeen(now);
  };
  const [first] = fresh;
  return (
    <div className="pa-news" role="status">
      <Icon name="check" size={17} />
      <span>
        {fresh.length === 1
          ? `${first.given_by} made you ${ROLE_LABELS[first.role]} of ${first.project_name}.`
          : `You are ${whatTheyAre({ admin: false, roles: fresh })} now.`}
      </span>
      <Link className="ebtn sm" to={pageOf(first.project_key, first.role)} onClick={close}>
        {company.roles.length === 1 ? "Manage my project" : "Manage my projects"}
      </Link>
      <button type="button" aria-label="Close" onClick={close}>
        <Icon name="x" size={15} />
      </button>
    </div>
  );
}

/** A project that the person asked for. */
function Asked({ p, state }: { p: AccessProject; state: AccessState }) {
  const { send, busy } = useSend();
  const request = p.request!;
  return (
    <li>
      <div className="tile-h">
        <b title={p.name}>{p.name}</b>
        <RequestChip project={p} />
      </div>
      <RequestText project={p} />
      <RequestActions state={state} project={p}>
        {request.status === "declined" && (
          <button type="button" className="elk" disabled={busy} onClick={() => void send(() => accessApi.seen(request.id))}>
            Hide
          </button>
        )}
      </RequestActions>
    </li>
  );
}

/** An investigation, with what can be done with it now. */
function Row({ i, who = false }: { i: InvestigationBrief; who?: boolean }) {
  const status = statusOf(i);
  const name = i.ticket_key ?? i.title;
  const about = [i.project_name, who && startOf(i).by, runsText(i), fmtWhen(startOf(i).at)].filter(Boolean);
  return (
    <li>
      <Link to={`/investigations/${openId(i)}`} className="inv-link">
        <span className="mono">{i.ticket_key ?? "Local"}</span>
        <span>{i.title}</span>
        <small>{about.join(" · ")}</small>
      </Link>
      {status === "waiting" ? (
        <Link className="btn-red sm" to={`/investigations/${openId(i)}`} aria-label={`Answer the question about ${name}`}>
          Answer
        </Link>
      ) : i.report_version && !isAtWork(status) ? (
        <ReportLink id={i.id} version={i.report_version} className="ebtn sm" label={`Report of ${name}`}>
          Report
        </ReportLink>
      ) : (
        <StatusChip status={status} />
      )}
    </li>
  );
}

/** The parts of the guides that people need most. */
const GUIDES: [string, string][] = [
  ["Start from a ticket", "/guide#ticket"],
  ["Start without logs", "/guide#nologs"],
  ["Read and check the report", "/guide#report"],
  ["Correct the report", "/guide#review"],
  ["Use LUMINA from an AI assistant", "/guide/mcp"],
  ["Something does not work", "/guide#help"],
];

/** The first page: what this person started, what waits for an answer, and the guides. The list of every
 * investigation is on the page Investigations only (F-61). */
export function Home() {
  const { projects, investigations } = useShell();
  const { state: access } = useAccess();
  const me = useUserName();
  // They follow the shell's list, which reloads when runs start or finish.
  const own = useAsync(() => api.search({ mine: true, limit: SHOWN }), [investigations.data]);
  const waiting = useAsync(() => api.search({ status: "waiting", limit: SHOWN }), [investigations.data]);
  const mine = own.data?.items ?? [];
  // One that is in the list of this person isn't shown a second time.
  const others = (waiting.data?.items ?? []).filter((i) => !i.mine && !mine.some((m) => m.id === i.id));
  const asked = access?.projects.filter((p) => p.request) ?? [];
  const problem = projects.error ?? own.error ?? waiting.error;

  return (
    <main className="page">
      <div className="page-head">
        <h1>Home</h1>
        <Link className="btn-red" to="/new">
          + New investigation
        </Link>
      </div>

      {problem && <div className="notice">Couldn't load everything: {problem}</div>}
      {projects.data?.length === 0 && (
        <div className="notice">
          No projects yet. A LUMINA Admin adds them in <Link to="/admin">LUMINA Admin</Link>.
        </div>
      )}
      <RoleNews />
      {access?.news.map((n) => <AccessNews key={n.id} news={n} />)}

      <div className="hm">
        <section className="ecard" aria-labelledby="hm-mine">
          <div className="hm-h">
            <h2 id="hm-mine">My investigations</h2>
            {own.data && own.data.total > mine.length && me && (
              <Link to={`/investigations?${new URLSearchParams({ started_by: me })}`}>Show all {own.data.total}</Link>
            )}
          </div>
          {mine.length > 0 ? (
            <ul className="hm-list">
              {mine.map((i) => (
                <Row key={i.id} i={i} />
              ))}
            </ul>
          ) : (
            <p className="muted">{own.data ? "No investigations started yet." : own.error ? "" : "Loading…"}</p>
          )}
        </section>
        <div className="hm-side">
          {others.length > 0 && (
            <section className="ecard" aria-labelledby="hm-wait">
              <h2 id="hm-wait">Waiting for an answer</h2>
              <ul className="hm-list">
                {others.map((i) => (
                  <Row key={i.id} i={i} who />
                ))}
              </ul>
            </section>
          )}
          {access && asked.length > 0 && (
            <section className="ecard" aria-labelledby="hm-asked">
              <h2 id="hm-asked">Requested projects</h2>
              <ul className="hm-list hm-asked">
                {asked.map((p) => (
                  <Asked key={p.key} p={p} state={access} />
                ))}
              </ul>
            </section>
          )}
          <section className="ecard" aria-labelledby="hm-guides">
            <h2 id="hm-guides">Guides</h2>
            <ul className="hm-guides">
              {GUIDES.map(([name, to]) => (
                <li key={to}>
                  <Link to={to}>
                    {name}
                    <Icon name="right" size={16} />
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        </div>
      </div>
    </main>
  );
}
