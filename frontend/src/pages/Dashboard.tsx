import { useState } from "react";
import { Link } from "react-router-dom";
import { accessApi, api, ROLE_LABELS, TRACKER_LABELS, type AccessProject, type AccessState, type Project, type ProjectStats } from "../api";
import { useAccess } from "../access";
import { useShell } from "../components/AppShell";
import { RequestActions, RequestChip, RequestText, useSend } from "../components/AskAccess";
import { Icon } from "../components/Icon";
import { InvestigationSearch } from "../components/InvestigationSearch";
import { money } from "../components/RunPanels";
import { fmtWhen } from "../format";
import { useCompany, type Role } from "../identity";
import { pageOf, whatTheyAre } from "../roles";
import { useAsync } from "../useAsync";

export function ProjectTile({ p, s }: { p: Project; s?: ProjectStats }) {
  return (
    <Link to={`/projects/${p.key}`} className="tile" style={{ color: "inherit", textDecoration: "none" }}>
      <div className="tile-h">
        <b title={p.name}>{p.name}</b>
        {p.status === "locked" ? (
          <span className="chip old">Locked</span>
        ) : s?.active ? (
          <span className="chip ok">{s.active} active</span>
        ) : (
          <span className="chip old">Idle</span>
        )}
      </div>
      <span className="sub mono">
        {p.key} · {TRACKER_LABELS[p.tracker_type]}
      </span>
      {s && s.total > 0 ? (
        <>
          <span className="tile-n">
            <strong>{s.total}</strong> {s.total === 1 ? "investigation" : "investigations"}
            {s.failed > 0 && <span className="muted"> · {s.failed} failed</span>}
          </span>
          <span className="tile-rc" aria-label="Root causes">
            <span className="lchip confirmed">{s.confirmed} Confirmed</span>
            <span className="lchip hypothesis">{s.hypothesis} Hypothesis</span>
            <span className="muted">{s.no_report} without report</span>
          </span>
          <span className="sub">
            Cost {money(s.cost)} · last {fmtWhen(s.last_at)}
          </span>
        </>
      ) : (
        <span className="sub">No investigations yet</span>
      )}
    </Link>
  );
}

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
  const { projects, investigations, askForMore } = useShell();
  const { state: access } = useAccess();
  const list = projects.data ?? [];
  const stats = useAsync(api.stats, [investigations.data]);
  const byKey = new Map((stats.data ?? []).map((s) => [s.key, s]));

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
          <div className="grid4 tiles-row">
            {list.map((p) => (
              <ProjectTile key={p.id} p={p} s={byKey.get(p.key)} />
            ))}
            {access?.projects.filter((p) => p.request).map((p) => <AskedTile key={p.key} p={p} state={access} />)}
            {askForMore && (
              <button type="button" className="tile pa-plus" onClick={askForMore}>
                <Icon name="plus" size={18} />
                Ask for another project
              </button>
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
