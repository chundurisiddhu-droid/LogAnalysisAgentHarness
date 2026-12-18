import { useShell } from "../components/AppShell";
import { InvestigationsTable } from "../components/InvestigationsTable";
import { ACTIVE } from "../components/TicketDialog";

export function InvestigationsPage({ active }: { active: boolean }) {
  const { investigations } = useShell();
  const all = investigations.data ?? [];
  const items = active ? all.filter((i) => ACTIVE.has(i.status)) : all;
  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1>{active ? "Active runs" : "Investigations"}</h1>
          <p>
            {active
              ? "Investigations that are preparing, queued, running or waiting for an answer."
              : "Every investigation in every project, newest first. Filters and search come with the dashboard (phase 4)."}
          </p>
        </div>
      </div>
      {investigations.error && <div className="notice">{investigations.error}</div>}
      <InvestigationsTable
        items={items}
        empty={active ? "Nothing is running right now." : "No investigations yet."}
      />
    </main>
  );
}
