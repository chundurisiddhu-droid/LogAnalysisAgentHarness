import type { GraphBrief } from "../api";
import { fmtDay } from "../format";

/** "Code graph v2 · code date 12 Dec 2026", or that there is none. Without what was typed as its software version. */
export function graphText(g: GraphBrief | null | undefined, none = "No code graph yet"): string {
  if (!g) return none;
  return `Code graph v${g.number} · code date ${fmtDay(g.code_date)}`;
}

/** The code graph an investigation uses, for its header. */
export function GraphLine({ graph }: { graph: GraphBrief | null | undefined }) {
  if (!graph) return <span title="No code graph was live when it started">no code graph</span>;
  return (
    <span className="graph-line" title={graph.label}>
      code graph v{graph.number} ({fmtDay(graph.code_date)}){graph.deleted_at ? ", deleted" : ""}
    </span>
  );
}
