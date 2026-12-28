// The stages of the one flow. LUMINA picks them from what an investigation has (backend:
// services/flow.py), and says which ones an investigation runs. The form for a new one shows the
// same before there is one, so the two are kept together: same stages, same words.

import type { FlowStage } from "./api";

export interface StageInputs {
  graph: boolean;
  /** A log of the same steps that worked. */
  goodRun: boolean;
  /** A log of the run with the problem. */
  failure: boolean;
}

export function stagesFor({ graph, goodRun, failure }: StageInputs): FlowStage[] {
  const noGood = goodRun ? "" : "There is no good run: a log of the same steps that worked.";
  const noLogs = failure ? "" : "There is no log of the failure.";
  const noGraph = graph
    ? ""
    : `There is no code graph, so the path comes from the ticket${failure ? " and the logs" : ""}.`;
  const all: [string, string, boolean, string][] = [
    ["path", "Expected path and possible causes", true, noGraph],
    ["good_run", "Check the path with the good run", goodRun, noGood],
    ["logs", "Check the logs against the path", failure, noLogs],
    ["divergence", "Find where it went wrong and go deeper", failure, noLogs],
    ["report", "Review and one report", true, ""],
  ];
  return all.map(([id, title, runs, note], i) => ({ id, number: i + 1, title, runs, note }));
}
