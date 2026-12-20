import { InvestigationSearch } from "../components/InvestigationSearch";

export function InvestigationsPage({ active }: { active: boolean }) {
  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1>{active ? "Active runs" : "Investigations"}</h1>
          <p>
            {active
              ? "Investigations that are preparing, queued, running or waiting for an answer."
              : "Every investigation in every project, newest first. Search and filter to find one."}
          </p>
        </div>
      </div>
      <InvestigationSearch key={active ? "active" : "all"} initial={active ? { status: "active" } : {}} />
    </main>
  );
}
