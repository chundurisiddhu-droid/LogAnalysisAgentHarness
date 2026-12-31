import type { ReactNode } from "react";

/** A link to a report. It opens in a new browser tab, with nothing around the report
 * (Siddhu, 23 Dec: a tab, not a window of its own). It is a plain link on purpose:
 * window.open with a size makes browsers open a separate window. */
export function ReportLink({
  id,
  version,
  className,
  section,
  label,
  children,
}: {
  id: string;
  version: number;
  className?: string;
  /** Opens at this section. */
  section?: string;
  /** Its name for a screen reader, when the text alone doesn't say which report. */
  label?: string;
  children: ReactNode;
}) {
  return (
    <a
      href={`/investigations/${id}/report/${version}${section ? `#${section}` : ""}`}
      target="_blank"
      rel="noopener"
      className={className}
      title="Opens in a new tab"
      aria-label={label}
    >
      {children}
    </a>
  );
}
