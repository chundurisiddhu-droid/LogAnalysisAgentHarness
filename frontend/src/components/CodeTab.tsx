import { Fragment } from "react";
import type { ReportBrief } from "../api";
import { cited, codeBlocks, codeWay } from "../codeWay";
import { fmtLines } from "../sourceTree";
import type { Feed, ToolStep } from "../trace";
import { LabelChip } from "./LabelChip";
import { LogLink } from "./LogLink";
import { ReportLink } from "./ReportLink";

/** The tab Code of an investigation (docs/21): how the agent came from the log to the source code, how
 * little of it that was, and what the code does wrong. */
export function CodeTab({ id, feed, report }: { id: string; feed: Feed; report?: ReportBrief }) {
  const { source } = feed;
  const steps = feed.items.flatMap((i) => (i.type === "activity" ? i.rows : [])).flatMap((r) => (r.kind === "tool" ? [r.step] : []));
  const way = codeWay(feed.code, steps);
  return (
    <>
      <p className="src-count">
        <b>
          {way.read.toLocaleString("en-GB")} {way.read === 1 ? "line" : "lines"} read
        </b>
        {source?.lines ? ` of ${fmtLines(source.lines)}` : ""}
      </p>
      {source?.off && <p className="src-say">The agent has no source code any more. {source.off}.</p>}
      {source && !source.off && !source.fits && (
        <p className="src-say warn">
          This is other code than that of code graph v{source.graph}, so its lines may differ from the software of the
          ticket. The agent knows that and rules nothing out with it.
        </p>
      )}
      {way.steps.length > 0 ? (
        <ol className="src-way" aria-label="How the agent found the code">
          {way.steps.map((s, i) => (
            <li key={s.title} className={i === way.steps.length - 1 ? "last" : undefined}>
              <span className="src-dot" aria-hidden="true">
                {i + 1}
              </span>
              <div>
                <span className="src-w-h">{s.title}</span>
                <b className="mono">
                  {s.lines.map((l, n) => (
                    <span key={n} title={l.title}>
                      {l.log ? (
                        <LogLink id={id} at={l.log}>
                          {l.text}
                        </LogLink>
                      ) : (
                        l.text
                      )}
                    </span>
                  ))}
                </b>
                {s.text && <p>{s.text}</p>}
              </div>
            </li>
          ))}
        </ol>
      ) : (
        <p className="muted">
          The agent hasn't read any source code yet. It first finds the place with the log lines and the code graph, and
          then opens only the functions there.
        </p>
      )}
      {(report?.gaps ?? []).map((g) => (
        <section key={g.id} className="src-gap" aria-label="Implementation gap">
          <h3>
            Implementation gap <LabelChip label={g.label} />
          </h3>
          <p>{g.statement}</p>
          <ReportLink className="elk" id={id} version={report!.version} section="s-implementation_gap">
            See it in the report
          </ReportLink>
        </section>
      ))}
    </>
  );
}

/** The result of code_read or code_search: lines with their numbers, the ones that the report cites
 * marked. */
export function CodeResult({ text, refs }: { text: string; refs: string[] }) {
  return codeBlocks(text).map((b, i) => (
    <Fragment key={i}>
      {b.path ? (
        <>
          <div className="mono src-file">{b.path}</div>
          <div className="src-code">
            {b.rows.map((r) => (
              <div key={r.n} className={cited(refs, b.path, r.n) ? "hit" : undefined}>
                <i>{r.n}</i>
                <span>{r.text || " "}</span>
              </div>
            ))}
          </div>
        </>
      ) : (
        <p className="muted src-around">{b.text}</p>
      )}
    </Fragment>
  ));
}

export const showsCode = (s: ToolStep) => s.name.startsWith("code_") && !s.result?.error;
