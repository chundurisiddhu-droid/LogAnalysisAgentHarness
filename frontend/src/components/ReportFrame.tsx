import { useMemo } from "react";

const FLAGS = "allow-popups allow-popups-to-escape-sandbox allow-downloads";

/** A report in a closed-off frame. LUMINA's own layout has no scripts; an uploaded template
 * may have some, and they run without reaching LUMINA: never add allow-same-origin here.
 * ``about:srcdoc`` as the base keeps the report's own #links inside the frame. */
export function ReportFrame({ title, html, scripts }: { title: string; html: string; scripts: boolean }) {
  const doc = useMemo(
    () => html.replace(/<head(\s[^>]*)?>/i, (head) => `${head}<base href="about:srcdoc">`),
    [html],
  );
  return (
    <iframe
      // A new frame when the flags change: they count only when a document loads.
      key={scripts ? "scripts" : "plain"}
      title={title}
      srcDoc={doc}
      sandbox={scripts ? `allow-scripts ${FLAGS}` : FLAGS}
    />
  );
}
