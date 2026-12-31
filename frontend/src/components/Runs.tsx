import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { AGENT_LABELS, api, type AgentType, type Investigation } from "../api";
import { count, fmtWhen, shorten } from "../format";
import { comparePage, isAtWork, list, reported, runName, runState } from "../runs";
import { named, softwareOf, standsFor } from "../software";
import { startedHere } from "../starting/watch";
import { useAsync } from "../useAsync";
import { useShell } from "./AppShell";
import { Dialog } from "./Dialog";
import { Icon } from "./Icon";
import { STATUS_LABELS } from "./InvestigationsTable";
import { Menu } from "./Menu";

/** The run that the lists and the dashboard show. */
export function Used({ children = "Used" }: { children?: string }) {
  return (
    <span className="ra-used">
      <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M5 12.5l4.5 4.5L19 7" fill="none" stroke="currentColor" strokeWidth="2.6" />
      </svg>
      {children}
    </span>
  );
}

/** Why it can't be run again; null if it can. LUMINA decides. */
export function whyNotAgain(inv: Investigation): string | null {
  if (inv.files_deleted_at) return "Its log files are deleted";
  if (!inv.turns.length) return "When its files are prepared";
  return null;
}

/** The button for an investigation with several runs: which one this is, all of them, and what can be
 * done with them. */
export function RunMenu({ inv, again }: { inv: Investigation; again: () => void }) {
  const runs = inv.runs ?? [];
  const me = runs.find((r) => r.id === inv.id);
  if (!me || runs.length < 2) return null;
  const name = runName(me, runs);
  const missing = runs.find((r) => !r.report_version && isAtWork(r.status));
  const why = whyNotAgain(inv);
  return (
    <Menu
      label={`${name}, ${me.model_name}. All runs of this investigation`}
      className="ebtn ra-btn"
      list="ra-menu"
      button={
        <>
          <span>{name}</span>
          <span className="roomy ra-btn-m">· {me.model_name}</span>
          <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M6 9l6 6 6-6" fill="none" stroke="currentColor" strokeWidth="2.2" />
          </svg>
        </>
      }
    >
      <div className="ra-runs">
        {runs.map((r) => (
          <Link
            key={r.id}
            className={r.id === inv.id ? "mn-i now" : "mn-i"}
            aria-current={r.id === inv.id ? "page" : undefined}
            to={`/investigations/${r.id}`}
          >
            <span className="ra-run-h">
              <b title={r.model_name}>
                Run {r.number} · {r.model_name}
                {r.software && ` · ${r.software}`}
              </b>
              {r.stands && <Used />}
            </span>
            <small>
              {r.started_by}, {fmtWhen(r.created_at)} · {runState(r, inv, STATUS_LABELS)}
            </small>
          </Link>
        ))}
      </div>
      <div className="ra-sep" />
      {reported(runs).length > 1 ? (
        <Link className="mn-i" to={comparePage(inv.id)}>
          Compare runs
        </Link>
      ) : (
        <button type="button" className="mn-i" disabled>
          Compare runs
          <small>{missing ? `When run ${missing.number} has its report` : "It needs two runs with a report"}</small>
        </button>
      )}
      <button type="button" className="mn-i" disabled={why !== null} onClick={again}>
        Run again…
        {why && <small>{why}</small>}
      </button>
    </Menu>
  );
}

/** Asks for the model, says what the new run gets, and starts it. */
export function RunAgainDialog({ inv, onClose }: { inv: Investigation; onClose: () => void }) {
  const plan = useAsync(() => api.runPlan(inv.id), [inv.id]);
  const models = useAsync(api.models);
  const { projects, reloadInvestigations } = useShell();
  const navigate = useNavigate();
  const runs = inv.runs ?? [];
  const usedIn = (name: string) => runs.filter((r) => r.model_name === name).map((r) => String(r.number));
  const [picked, setPicked] = useState<string | null>(null);
  const [agent, setAgent] = useState<AgentType>("flow");
  const [graphId, setGraphId] = useState<string | null>(null);
  const [chat, setChat] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const all = models.data ?? [];
  // People want one that didn't look at it yet, and best the one that the project uses.
  const fresh = all.filter((m) => !usedIn(m.name).length);
  const project = projects.data?.find((p) => p.key === inv.project_key);
  const usual = project?.default_model?.id;
  const model = picked ?? (fresh.find((m) => m.id === usual) ?? fresh[0] ?? all[0])?.id ?? "";
  // The code: the same as before, or another version of it when there are several.
  const versions = plan.data?.graphs ?? [];
  const code = versions.find((g) => g.id === (graphId ?? inv.graph?.id ?? project?.graph?.id)) ?? versions[0];
  const same = !code || code.id === inv.graph?.id;
  const logs = inv.logs_versions?.length ? inv.logs_versions : inv.graph?.software_version ? [inv.graph.software_version] : [];
  const other = same ? !!inv.other_software : logs.length > 0 && !!code.software_version && !standsFor(logs, code.software_version);
  const said = plan.data?.said ?? [];
  const from = [...new Set(said.map((s) => String(s.run)))];
  const files = inv.files.length;
  const comments = inv.comment_ids.length;
  const ticket = `${inv.ticket_key ? "The ticket" : "The description"}${comments ? ` with ${count(comments, "comment")}` : ""}`;

  async function start() {
    setBusy(true);
    setError(null);
    try {
      const run = await api.runAgain(
        inv.id,
        model || null,
        chat,
        agent === "flow" ? undefined : agent,
        ...(same ? [] : [code.id]),
      );
      startedHere(run.id);
      reloadInvestigations();
      onClose();
      navigate(`/investigations/${run.id}`);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <Dialog title={versions.length ? "Run again" : "Run again with another model"} className="ra-dlg" onClose={() => !busy && onClose()}>
      <p>
        LUMINA investigates the same problem again, from the start. The new run doesn't know what the earlier run found,
        so you get an independent second answer.
      </p>
      <label className="ra-models">
        Model
        <select value={model} disabled={busy} onChange={(e) => setPicked(e.target.value)}>
          {all.map((m) => {
            const used = usedIn(m.name);
            return (
              <option key={m.id} value={m.id}>
                {m.name}
                {used.length ? ` (used in run ${list(used)})` : ""}
              </option>
            );
          })}
        </select>
      </label>
      {project?.agent_choice && (
        <label className="ra-models">
          Agent
          <select value={agent} disabled={busy} onChange={(e) => setAgent(e.target.value as AgentType)}>
            {(Object.keys(AGENT_LABELS) as AgentType[]).map((a) => (
              <option key={a} value={a} disabled={!inv.files.length && (a === "rca" || a === "rca_fta")}>
                {AGENT_LABELS[a]}
                {a === "flow" ? "" : " (older)"}
              </option>
            ))}
          </select>
        </label>
      )}
      {code && (
        <label className="ra-models">
          Software version
          <select value={code.id} disabled={busy} onChange={(e) => setGraphId(e.target.value)}>
            {versions.map((g) => (
              <option key={g.id} value={g.id}>
                {named(g)}
                {g.id === inv.graph?.id ? ` (used in run ${inv.run_number ?? 1})` : ""}
              </option>
            ))}
          </select>
        </label>
      )}
      {code && other && (
        <p className="src-note">
          <Icon name="warn" size={17} />
          <span>
            {files ? "The logs were written by" : "The problem was seen in"} {list(logs)}. Some lines can be missing or different in the code of{" "}
            {softwareOf(code)}, and the agent is told so.
          </span>
        </p>
      )}
      <div className="ra-gets">
        <h3>The new run gets</h3>
        <ul>
          <li>
            {ticket}
            {files ? `, and the ${count(files, "file")}. Nothing is downloaded again.` : "."}
          </li>
          <li>
            {agent === inv.agent
              ? agent === "flow"
                ? "The same stages for the same inputs"
                : `The same agent (${AGENT_LABELS[agent]})`
              : `${AGENT_LABELS[agent]} instead of ${AGENT_LABELS[inv.agent]}`}
            {versions.length && !same
              ? `, and the code of ${softwareOf(code)}`
              : inv.graph
                ? `, and the same code graph${versions.length ? ` (${softwareOf(inv.graph)})` : ""}`
                : ""}
            .
          </li>
        </ul>
        {said.length > 0 && (
          <label className="ra-chat">
            <input type="checkbox" checked={chat} disabled={busy} onChange={(e) => setChat(e.target.checked)} />
            <span>
              What people wrote in the chat of {from.length > 1 ? "runs" : "run"} {list(from)} (
              {count(said.length, "message")})
              {said.slice(0, 3).map((s, i) => (
                <small key={i}>
                  “{shorten(s.text, 160)}” {s.author}
                </small>
              ))}
              {said.length > 3 && <small>and {said.length - 3} more</small>}
            </span>
          </label>
        )}
      </div>
      {(error ?? plan.error ?? models.error) && (
        <div className="error" role="alert">
          {error ?? plan.error ?? models.error}
        </div>
      )}
      <div className="dlg-actions">
        <button type="button" className="ebtn" disabled={busy} onClick={onClose}>
          Cancel
        </button>
        <button type="button" className="btn-red" disabled={busy || !plan.data || !models.data} onClick={start}>
          {busy ? "Starting…" : `Start run ${plan.data?.number ?? ""}`}
        </button>
      </div>
    </Dialog>
  );
}

/** In the conversation of a run: someone started another one, and how far it is. */
export function RunNote({ inv, item }: { inv: Investigation; item: { id: string; number: number; by: string; model: string } }) {
  const run = inv.runs?.find((r) => r.id === item.id);
  const name = `Run ${item.number} with ${item.model}`;
  const started = `${item.by} started run ${item.number} with ${item.model}.`;
  const text = !run
    ? `${started} It was deleted.`
    : isAtWork(run.status)
      ? `${started} ${run.status === "waiting" ? "It has a question for you." : "It is working."}`
      : run.report_version
        ? `${name} has its report.`
        : `${name} ${run.status === "cancelled" ? "was cancelled" : run.status === "failed" ? "failed" : "is finished, without a report"}.`;
  return (
    <div className="ra-note">
      <span>{text}</span>
      {run && (
        <Link className="lkr" to={`/investigations/${run.id}`}>
          Open run {run.number}
        </Link>
      )}
      {run?.report_version && inv.report_version && (
        <Link className="lkr" to={comparePage(inv.id, inv.run_number, run.number)}>
          Compare runs
        </Link>
      )}
    </div>
  );
}

/** What a later run has in common with the one it was started from. */
export function SameAs({ inv }: { inv: Investigation }) {
  const from = inv.run_from;
  if (!from) return null;
  // Both are said when they differ. A run that was deleted since says nothing.
  const software = (n: number) => inv.runs?.find((r) => r.number === n)?.software ?? "";
  const other = software(inv.run_number ?? 0) !== software(from.number);
  const same = [
    inv.ticket_key ? "ticket" : "description",
    ...(inv.comment_ids.length ? ["comments"] : []),
    ...(inv.files.some((f) => f.turn_number === null) ? ["files"] : []),
    ...(from.said ? ["chat messages"] : []),
    ...(inv.graph && !other ? ["code graph"] : []),
  ];
  return (
    <p className="ra-same">
      Same {list(same)} as run {from.number}
      {other && inv.graph && `, with the code of ${softwareOf(inv.graph)}`}. This run doesn't know what run {from.number} found.
    </p>
  );
}
