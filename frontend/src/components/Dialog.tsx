import { useEffect, useRef, type ReactNode } from "react";
import { Icon } from "./Icon";

/** Escape closes it, and its first field gets the focus. The ref belongs to its box. */
function useModal(onClose: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  // The latest onClose, so a parent that re-renders (a page that polls) doesn't move the
  // focus back to the first field while someone types.
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close.current();
    window.addEventListener("keydown", onKey);
    ref.current?.querySelector<HTMLElement>("input, select, textarea, button")?.focus();
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return ref;
}

/** A modal dialog. Escape or a click on the backdrop closes it. */
export function Dialog({
  title,
  onClose,
  children,
  wide = false,
  className = "",
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  /** For wide content such as a diff. */
  wide?: boolean;
  className?: string;
}) {
  const ref = useModal(onClose);
  return (
    <div className="dlg-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`dlg${wide ? " wide" : ""} ${className}`.trim()} role="dialog" aria-modal="true" aria-label={title} ref={ref}>
        <h2>{title}</h2>
        {children}
      </div>
    </div>
  );
}

/** The same at the right edge, over the whole height: for a list next to what someone does. */
export function Drawer({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useModal(onClose);
  return (
    <div className="drw-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="drw" role="dialog" aria-modal="true" aria-label={title} ref={ref}>
        <div className="drw-h">
          <h2>{title}</h2>
          <button type="button" aria-label="Close" onClick={onClose}>
            <Icon name="x" size={18} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
