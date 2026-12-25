import { AGENT_LABELS, type AgentType } from "../../../api";

const HINTS: Record<AgentType, string> = {
  rca: "Root cause analysis. The lighter run.",
  rca_fta: "Builds and checks a fault tree first.",
  fta: "Fault tree only. Works without logs.",
};

/** The agent that a project's investigations start with, unless someone picks another. */
export function AgentChoice({ value, onChange }: { value: AgentType; onChange: (a: AgentType) => void }) {
  return (
    <fieldset className="agents">
      <legend>Agent that new investigations start with</legend>
      {(Object.keys(HINTS) as AgentType[]).map((a) => (
        <label key={a} className={`choice${value === a ? " on" : ""}`}>
          <input type="radio" name="agent" checked={value === a} onChange={() => onChange(a)} />
          <span>
            {AGENT_LABELS[a]}
            <small>{HINTS[a]}</small>
          </span>
        </label>
      ))}
    </fieldset>
  );
}
