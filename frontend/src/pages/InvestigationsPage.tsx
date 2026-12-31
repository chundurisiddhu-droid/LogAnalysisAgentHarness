import { useSearchParams } from "react-router-dom";
import { InvestigationSearch } from "../components/InvestigationSearch";

/** Every investigation. The address can choose the filters it begins with, such as ?status=active. */
export function InvestigationsPage() {
  const [query] = useSearchParams();
  const initial = { status: query.get("status") ?? "", started_by: query.get("started_by") ?? "" };
  return (
    <main className="page">
      <div className="page-head">
        <h1>Investigations</h1>
      </div>
      <InvestigationSearch key={query.toString()} initial={initial} short />
    </main>
  );
}
