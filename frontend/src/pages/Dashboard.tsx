import { useState } from "react";
import { Link } from "react-router-dom";
import { accessApi, ROLE_LABELS, type AccessProject, type AccessState } from "../api";
import { useAccess } from "../access";
import { useShell } from "../components/AppShell";
import { RequestActions, RequestChip, RequestText, useSend } from "../components/AskAccess";
import { Icon } from "../components/Icon";
import { InvestigationSearch } from "../components/InvestigationSearch";
import { useCompany, type Role } from "../identity";
import { pageOf, whatTheyAre } from "../roles";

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
function AskedTile({ p, state }: { p: AccessProject; state: AccessState }) {
  const { send, busy } = useSend();
  const request = p.request!;
  return (
    <div className="tile pa-tile">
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
    </div>
  );
}

export function Dashboard() {
  const { projects, askForMore } = useShell();
  const { state: access } = useAccess();
  const list = projects.data ?? [];
  const asked = access?.projects.filter((p) => p.request) ?? [];

  return (
    <main className="page dash">
      <div className="page-head">
        <div>
          <h1>Dashboard</h1>
          <p>
            Every investigation
            {projects.data &&
              (access
                ? ` in your ${list.length === 1 ? "project" : `${list.length} projects`}`
                : ` in all ${list.length} ${list.length === 1 ? "project" : "projects"}`)}
            .
            Search, filter, open a report or continue an investigation in the chat.
          </p>
        </div>
        <Link className="btn-red" to="/new">
          + New investigation
        </Link>
      </div>

      {projects.error && <div className="notice">Couldn't load projects: {projects.error}</div>}

      <RoleNews />
      {access?.news.map((n) => <AccessNews key={n.id} news={n} />)}

      <section aria-labelledby="proj-h" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <h2 id="proj-h">{access ? "Your projects" : "Projects"}</h2>
        {list.length ? (
          <div className="proj-row">
            {list.map((p) => (
              <Link key={p.id} to={`/projects/${p.key}`} className="ebtn" title={p.name}>
                <span>{p.name}</span>
              </Link>
            ))}
            {askForMore && (
              <button type="button" className="ebtn pa-plus" onClick={askForMore}>
                <Icon name="plus" size={18} />
                Ask for another project
              </button>
            )}
            {access && asked.length > 0 && (
              <div className="grid4">
                {asked.map((p) => (
                  <AskedTile key={p.key} p={p} state={access} />
                ))}
              </div>
            )}
          </div>
        ) : (
          !projects.loading && (
            <div className="empty">
              No projects yet. A LUMINA Admin adds them in <Link to="/admin">LUMINA Admin</Link>.
            </div>
          )
        )}
      </section>

      <section aria-labelledby="inv-h" className="grow-sec">
        <h2 id="inv-h">Investigations</h2>
        <InvestigationSearch />
      </section>
    </main>
  );
}
