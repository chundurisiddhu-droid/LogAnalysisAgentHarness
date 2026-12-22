import type { MouseEvent, ReactNode } from "react";

/** A link to a report. A click opens it in a window of its own, with nothing around it
 * (Siddhu, 22 Dec). Ctrl-click, or a browser that blocks the window, gives a tab instead. */
export function ReportLink({
  id,
  version,
  className,
  children,
}: {
  id: string;
  version: number;
  className?: string;
  children: ReactNode;
}) {
  const href = `/investigations/${id}/report/${version}`;
  function open(e: MouseEvent) {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    const size = `width=${window.screen.availWidth},height=${window.screen.availHeight},left=0,top=0`;
    const opened = window.open(href, "_blank", `popup,${size}`);
    if (!opened) return;
    opened.opener = null;
    e.preventDefault();
  }
  return (
    <a href={href} target="_blank" rel="noopener" className={className} onClick={open} title="Opens in a new window">
      {children}
    </a>
  );
}
