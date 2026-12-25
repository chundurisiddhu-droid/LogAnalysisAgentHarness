import { Fragment, type ReactNode } from "react";
import { logPage, parseCitation, placeText, splitCitations } from "../logPlace";

/** A citation: opens the log at that line, in a tab of its own. Anything that isn't a line of an
 * input file (#12, graph:…) stays text. */
export function LogLink({ id, at, children }: { id: string; at: string; children?: ReactNode }) {
  const place = parseCitation(at);
  if (!place) return <>{children ?? at}</>;
  const ref = placeText(place);
  return (
    <a className="loglink" href={logPage(id, ref)} target="_blank" rel="noopener" title={`Open ${ref} in the log`}>
      {children ?? at}
    </a>
  );
}

/** Text with its citations as links. */
export function LogText({ id, text }: { id: string; text: string }) {
  return splitCitations(text).map((p, i) => (
    <Fragment key={i}>
      {p.place ? (
        <LogLink id={id} at={placeText(p.place)}>
          {p.text}
        </LogLink>
      ) : (
        p.text
      )}
    </Fragment>
  ));
}
