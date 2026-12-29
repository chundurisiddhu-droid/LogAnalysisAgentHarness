import type { FlowStage } from "../api";

/** The stages of the one flow, with the ones that are left out and why. */
export function Stages({ stages, wide = false }: { stages: FlowStage[]; wide?: boolean }) {
  return (
    <ol className={`stg${wide ? " wide" : ""}`} aria-label="Stages">
      {stages.map((s) => (
        <li key={s.id} className={s.runs ? undefined : "off"}>
          <span className="stg-n" aria-hidden="true">
            {s.number}
          </span>
          <span className="stg-t">
            <b>{s.title}</b>
            {!s.runs && <span className="stg-off">Left out</span>}
            {s.note && <small>{s.note}</small>}
          </span>
        </li>
      ))}
    </ol>
  );
}
