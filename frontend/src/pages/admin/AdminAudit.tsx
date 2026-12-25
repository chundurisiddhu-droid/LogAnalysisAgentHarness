import { Fragment, useEffect, useState } from "react";
import { adminApi, type AuditEvent } from "../../api";

const ENTITIES = [
  { value: "", label: "Everything" },
  { value: "project", label: "Projects" },
  { value: "tracker", label: "Jira and RTC connections" },
  { value: "model", label: "Models" },
  { value: "investigation", label: "Deleted investigations" },
  { value: "person", label: "People and their roles" },
  { value: "login", label: "Signing in and passwords" },
  { value: "admin", label: "The one admin password (before 0.21)" },
];

function when(iso: string) {
  return new Date(iso).toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Lists the fields that changed between before and after. */
function changes(e: AuditEvent): string[] {
  if (!e.before || !e.after) return [];
  const show = (v: unknown) =>
    v && typeof v === "object" && "name" in v ? String((v as { name: unknown }).name) : JSON.stringify(v);
  return Object.keys(e.after)
    .filter((k) => JSON.stringify(e.before?.[k]) !== JSON.stringify(e.after?.[k]))
    .map((k) => `${k}: ${show(e.before?.[k])} → ${show(e.after?.[k])}`);
}

export function AdminAudit() {
  const [entity, setEntity] = useState("");
  const [actor, setActor] = useState("");
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<number | null>(null);

  useEffect(() => {
    const t = setTimeout(() => {
      adminApi.audit({ entity, actor }).then(
        (page) => {
          setEvents(page.events);
          setNext(page.next_before_id);
          setError(null);
        },
        (e: Error) => setError(e.message),
      );
    }, 250);
    return () => clearTimeout(t);
  }, [entity, actor]);

  function more() {
    if (!next) return;
    adminApi.audit({ entity, actor, before_id: next }).then((page) => {
      setEvents((old) => [...old, ...page.events]);
      setNext(page.next_before_id);
    });
  }

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Audit log</h1>
          <p>Every change made in LUMINA Admin, and every deleted investigation: who, what and when.</p>
        </div>
        <div className="filters">
          <label className="field">
            Show
            <select value={entity} onChange={(e) => setEntity(e.target.value)}>
              {ENTITIES.map((x) => (
                <option key={x.value} value={x.value}>
                  {x.label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Person
            <input value={actor} onChange={(e) => setActor(e.target.value)} placeholder="Name" />
          </label>
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      <section className="card scroll" aria-label="Audit events">
        <table className="t">
          <thead>
            <tr>
              <th scope="col" style={{ width: 190 }}>
                When
              </th>
              <th scope="col" style={{ width: 180 }}>
                Who
              </th>
              <th scope="col">What</th>
              <th scope="col" style={{ width: 90 }}>
                <span className="sr">Details</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {events.map((e) => {
              const diff = changes(e);
              return (
                <Fragment key={e.id}>
                  <tr>
                    <td style={{ whiteSpace: "nowrap" }}>{when(e.at)}</td>
                    <td>
                      {e.actor}
                      <div className="muted" style={{ fontSize: 12 }}>
                        {e.actor_role === "lumina_admin" ? "LUMINA Admin" : "User"}
                      </div>
                    </td>
                    <td>
                      {e.summary}
                      <div className="muted mono" style={{ fontSize: 12 }}>
                        {e.action}
                      </div>
                    </td>
                    <td>
                      {diff.length > 0 && (
                        <button
                          className="lk"
                          onClick={() => setOpenId(openId === e.id ? null : e.id)}
                        >
                          {openId === e.id ? "Hide" : `${diff.length} change${diff.length > 1 ? "s" : ""}`}
                        </button>
                      )}
                    </td>
                  </tr>
                  {openId === e.id && (
                    <tr>
                      <td colSpan={4} style={{ background: "#fafbfc" }}>
                        <ul className="mono" style={{ margin: 0, paddingLeft: 18, fontSize: 12.5 }}>
                          {diff.map((d) => (
                            <li key={d}>{d}</li>
                          ))}
                        </ul>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
            {events.length === 0 && !error && (
              <tr>
                <td colSpan={4} className="muted" style={{ padding: 24, textAlign: "center" }}>
                  Nothing recorded yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
        {next && (
          <div style={{ padding: 12, textAlign: "center" }}>
            <button className="btn" onClick={more}>
              Show older
            </button>
          </div>
        )}
      </section>
    </>
  );
}
