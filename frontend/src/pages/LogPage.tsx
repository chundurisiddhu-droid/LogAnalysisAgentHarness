import { useEffect, useMemo } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { LogView } from "../components/LogView";
import { linesText, logPage, parsePlace, placeText } from "../logPlace";
import { useAsync } from "../useAsync";

/** A log in a tab of its own, opened at a line: /investigations/<id>/log?at=/inputs/app.log:303. */
export function LogPage() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const at = params.get("at") ?? "";
  const place = useMemo(() => parsePlace(at), [at]);
  const inv = useAsync(() => api.investigation(id), [id]);
  const name = inv.data ? (inv.data.ticket_key ?? inv.data.title) : "";

  useEffect(() => {
    if (!place) return;
    const before = document.title;
    const file = place.path.split("/").pop();
    document.title = `${file}${place.first ? `:${linesText(place)}` : ""}${name && ` · ${name}`}`;
    return () => {
      document.title = before;
    };
  }, [place, name]);

  if (!place || inv.error) {
    return (
      <main className="page">
        <div className="notice">{inv.error ?? "This link doesn't say which log to open."}</div>
        <p>
          <Link to={inv.error ? "/" : `/investigations/${id}`}>
            {inv.error ? "Go to LUMINA" : "Open the investigation"}
          </Link>
        </p>
      </main>
    );
  }
  return (
    <main className="lpage">
      <LogView
        id={id}
        place={place}
        // The address follows the marked lines, so it can be copied from the address bar. Not through
        // the router: that would open the log at them again.
        onMark={(marked) => window.history.replaceState(window.history.state, "", logPage(id, placeText(marked)))}
      >
        <Link className="ebtn sm" to={`/investigations/${id}`} title={inv.data?.title}>
          {inv.data?.ticket_key ?? "Investigation"}
        </Link>
      </LogView>
    </main>
  );
}
