import { InvestigationSearch } from "../components/InvestigationSearch";

export function InvestigationsPage({ active }: { active: boolean }) {
  return (
    <main className="page">
      <div className="page-head">
        <h1>{active ? "Active runs" : "Investigations"}</h1>
      </div>
      <InvestigationSearch key={active ? "active" : "all"} initial={active ? { status: "active" } : {}} short />
    </main>
  );
}
