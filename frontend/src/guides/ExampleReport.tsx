import { useEffect, useMemo, useRef, useState } from "react";
import { reportExample } from "../api";
import { Dialog } from "../components/Dialog";
import { ReportFrame } from "../components/ReportFrame";
import { useAsync } from "../useAsync";
import { markReport } from "./reportMarks";

/** As wide as a report in a tab of its own: narrower, a template may put its parts below each other. */
const WIDE = 1320;

/** A made-up report, drawn by this LUMINA in the template that its new reports use, with numbered boxes.
 * So the guide shows the team's own template, which can't be in a public repository (F-62). */
export function ExampleReport() {
  const { data, error } = useAsync(reportExample);
  const [large, setLarge] = useState(false);
  const [scale, setScale] = useState(1);
  const box = useRef<HTMLDivElement>(null);
  const marked = useMemo(() => data && markReport(data), [data]);

  useEffect(() => {
    if (!box.current || !("ResizeObserver" in window)) return;
    const watch = new ResizeObserver(([e]) => setScale(Math.min(1, e.contentRect.width / WIDE)));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);

  const full = `${100 / scale}%`;
  return (
    <>
      <div className="gd-rep">
        <div className="gd-rep-h">
          <strong>Example report</strong>
          <button type="button" className="btn" disabled={!data} onClick={() => setLarge(true)}>
            Open in full size
          </button>
        </div>
        {error && <p className="error pad">{error}</p>}
        <div className="gd-rep-b" ref={box}>
          <div style={{ width: full, height: full, transform: `scale(${scale})` }}>
            {data && marked && (
              <ReportFrame title="Example report" html={marked.html} scripts={data.scripts || marked.texts.length > 0} />
            )}
          </div>
        </div>
      </div>
      {marked && marked.texts.length > 0 && (
        <ol className="gd-marks">
          {marked.texts.map((text, i) => (
            <li key={i}>{text}</li>
          ))}
        </ol>
      )}
      {large && data && (
        <Dialog title="Example report" className="gd-large gd-rep-l" onClose={() => setLarge(false)}>
          <div className="gd-large-i">
            <ReportFrame title="Example report in full size" html={data.html} scripts={data.scripts} />
          </div>
          <div className="dlg-actions">
            <button type="button" className="btn" onClick={() => setLarge(false)}>
              Close
            </button>
          </div>
        </Dialog>
      )}
    </>
  );
}
