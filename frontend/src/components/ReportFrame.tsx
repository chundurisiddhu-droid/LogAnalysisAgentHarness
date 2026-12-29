import { useEffect, useMemo, useRef } from "react";
import { readClick, withLogLinks, type LogClick } from "../reportLinks";

const FLAGS = "allow-popups allow-popups-to-escape-sandbox allow-downloads";

/** A report in a closed-off frame. An uploaded template may have scripts; LUMINA's own layout has none.
 * They run without reaching LUMINA: never add allow-same-origin here.
 * ``about:srcdoc`` as the base keeps the report's own #links inside the frame.
 *
 * With ``logPage`` a click on a cited line calls ``onLog`` (see reportLinks.ts). */
export function ReportFrame({
  title,
  html,
  scripts,
  logPage,
  logsGone = false,
  show,
  onLog,
}: {
  title: string;
  html: string;
  scripts: boolean;
  /** The full address of the log view, up to the citation. */
  logPage?: string;
  logsGone?: boolean;
  /** The part of the report to begin at. */
  show?: string;
  onLog?: (click: LogClick) => void;
}) {
  const frame = useRef<HTMLIFrameElement>(null);
  const doc = useMemo(() => {
    const linked = logPage
      ? withLogLinks(html, scripts, { page: logPage, gone: logsGone, compare: logPage.replace(/\/log\?.*$/, "/good-run"), show })
      : html;
    return linked.replace(/<head(\s[^>]*)?>/i, (head) => `${head}<base href="about:srcdoc">`);
  }, [html, scripts, logPage, logsGone, show]);

  useEffect(() => {
    if (!onLog) return;
    const listen = (e: MessageEvent) => {
      if (!frame.current || e.source !== frame.current.contentWindow) return;
      const click = readClick(e.data);
      if (click) onLog(click);
    };
    window.addEventListener("message", listen);
    return () => window.removeEventListener("message", listen);
  }, [onLog]);

  const run = scripts || !!logPage;
  return (
    <iframe
      ref={frame}
      // A new frame when the flags change: they count only when a document loads.
      key={run ? "scripts" : "plain"}
      title={title}
      srcDoc={doc}
      sandbox={run ? `allow-scripts ${FLAGS}` : FLAGS}
    />
  );
}
