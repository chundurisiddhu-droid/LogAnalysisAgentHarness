import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, askApi, type AskOutcome, type CodeQuestionItem, type InvestigationBrief } from "../api";
import { sentenceParts } from "../codeAnswer";
import { useShell } from "../components/AppShell";
import { graphText } from "../components/GraphLine";
import { count, fmtWhen } from "../format";
import { useAsync } from "../useAsync";

const EXAMPLES = [
  "What happens in the code when the car wakes up?",
  "Which code handles login?",
  "How does a CAN frame reach the uplink?",
  "What is affected if I change the token refresh?",
];

export const OUTCOMES: Record<AskOutcome, string> = {
  answered: "Answered",
  no_link: "No connection found",
  unclear: "Several meanings",
  nothing_found: "Nothing found",
  not_in_graph: "Not in the code graph",
};

export function OutcomeChip({ outcome }: { outcome: AskOutcome }) {
  return <span className={`chip ${outcome === "answered" ? "ok" : "warn"}`}>{OUTCOMES[outcome]}</span>;
}

/** The investigations of a project whose log files can be filtered. */
export function useInvestigationsWithLogs(project: string) {
  const list = useAsync(() => api.search({ project, limit: 100 }), [project]);
  return (list.data?.items ?? []).filter(
    (i) => i.file_count > 0 && !i.files_deleted_at && i.status !== "preparing" && !i.test_run,
  );
}

export function InvestigationSelect({
  list,
  value,
  onChange,
  none,
  label,
}: {
  list: InvestigationBrief[];
  value: string;
  onChange: (id: string) => void;
  none: string;
  label: string;
}) {
  return (
    <select className="fld" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{none}</option>
      {list.map((i) => (
        <option key={i.id} value={i.id}>
          {`${i.ticket_key ?? "Local files"} · ${i.title.slice(0, 90)} · ${fmtWhen(i.created_at)}`}
        </option>
      ))}
    </select>
  );
}

/** Ask a question in plain English about a project's code, and find earlier ones. */
export function AskPage() {
  const { key = "" } = useParams();
  const [params] = useSearchParams();
  const { projects } = useShell();
  const p = projects.data?.find((x) => x.key === key);
  const navigate = useNavigate();
  const withLogs = useInvestigationsWithLogs(key);
  const [question, setQuestion] = useState(params.get("q") ?? "");
  const [investigation, setInvestigation] = useState(params.get("investigation") ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!p) {
    return (
      <main className="page">
        {projects.loading ? (
          <p className="muted">Loading…</p>
        ) : (
          <div className="empty">
            No project with key {key}. <Link to="/">Back to the dashboard</Link>
          </div>
        )}
      </main>
    );
  }

  const why = !p.graph
    ? "This project has no code graph yet. Its Graph Manager uploads one on the code graph page."
    : p.status === "locked"
      ? "This project is locked: earlier answers stay readable, new questions can't be asked."
      : !p.default_model
        ? "This project has no default model. The LUMINA Admin sets it."
        : null;

  async function ask(e?: FormEvent) {
    e?.preventDefault();
    if (busy || why || question.trim().length < 3) return;
    setBusy(true);
    setError(null);
    try {
      const q = await askApi.ask(key, question, withLogs.some((i) => i.id === investigation) ? investigation : null);
      navigate(`/projects/${key}/ask/${q.id}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <main className="page ask">
      <div className="page-head">
        <div>
          <h1>Ask the code</h1>
          <p>
            <Link to={`/projects/${key}`}>{p.name}</Link> · {graphText(p.graph, "no code graph yet")}
          </p>
        </div>
      </div>
      {why && <div className="notice">{why}</div>}
      <form className="ecard ask-form" onSubmit={ask}>
        <label className="lbl" htmlFor="ask-q">
          Your question, in plain English
        </label>
        <textarea
          id="ask-q"
          className="fld ask-q"
          rows={2}
          maxLength={1000}
          value={question}
          disabled={why !== null}
          placeholder={EXAMPLES[0]}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) void ask(e);
          }}
        />
        <div className="ask-row">
          <label className="ask-inv">
            <span className="lbl">
              Log files <small>optional: shows the log lines this code can have printed</small>
            </span>
            <InvestigationSelect
              list={withLogs}
              value={investigation}
              onChange={setInvestigation}
              none="None: only the code"
              label="Filter the log files of"
            />
          </label>
          <button className="ebtn red go" disabled={busy || why !== null || question.trim().length < 3}>
            {busy ? "Asking…" : "Ask"}
          </button>
        </div>
        {error && <div className="error">{error}</div>}
        {!question && !why && (
          <div className="ask-ex">
            <span className="hint">For example:</span>
            {EXAMPLES.map((x) => (
              <button type="button" className="elk" key={x} onClick={() => setQuestion(x)}>
                {x}
              </button>
            ))}
          </div>
        )}
      </form>
      <Earlier project={key} />
    </main>
  );
}

function first(q: CodeQuestionItem) {
  if (q.status === "failed") return "It failed.";
  if (q.status !== "done") return "Being answered…";
  return q.first ? sentenceParts(q.first).filter((x) => typeof x === "string").join("").replace(/ +([.,])/g, "$1") : "";
}

function Earlier({ project }: { project: string }) {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [most, setMost] = useState(30);
  useEffect(() => {
    const t = window.setTimeout(() => {
      setQ(text);
      setMost(30);
    }, 300);
    return () => window.clearTimeout(t);
  }, [text]);
  const list = useAsync(() => askApi.list(project, q, most), [project, q, most]);
  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  return (
    <>
      <div className="filters" role="search">
        <h2>Earlier questions</h2>
        <input
          className="fsearch"
          type="search"
          aria-label="Search earlier questions"
          placeholder="Search earlier questions…"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <span className="hint">{list.data && count(total, "question")}</span>
      </div>
      {list.error && <div className="notice">{list.error}</div>}
      {items.length === 0 ? (
        <div className="empty">
          {list.loading && !list.data
            ? "Loading…"
            : q
              ? "No question has these words."
              : "No one has asked about this code yet. Questions and answers stay here for everyone."}
        </div>
      ) : (
        <div className="ecard tbox">
          <table className="et">
            <thead>
              <tr>
                <th scope="col">Question</th>
                <th scope="col">Result</th>
                <th scope="col">Asked by</th>
                <th scope="col">Asked</th>
              </tr>
            </thead>
            <tbody>
              {items.map((i) => (
                <tr key={i.id}>
                  <th scope="row" className="long">
                    <Link className="ask-link" to={`/projects/${project}/ask/${i.id}`}>
                      {i.question}
                    </Link>
                    <span className="ask-first">{first(i)}</span>
                  </th>
                  <td>
                    {i.outcome ? (
                      <OutcomeChip outcome={i.outcome} />
                    ) : (
                      <span className={`chip ${i.status === "failed" ? "fail" : "old"}`}>
                        {i.status === "failed" ? "Failed" : "Running"}
                      </span>
                    )}
                  </td>
                  <td className="long">
                    {i.asked_by}
                    {i.asked_via === "mcp" && <span className="muted"> · MCP</span>}
                  </td>
                  <td className="nowrap">{fmtWhen(i.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {total > items.length && (
            <div className="ask-more">
              <button className="elk" onClick={() => setMost((n) => Math.min(100, n + 35))} disabled={most >= 100}>
                {most >= 100 ? `The newest 100 of ${total}. Search to find the others.` : "Show more"}
              </button>
            </div>
          )}
        </div>
      )}
    </>
  );
}
