import { useEffect, useRef, useState, type ReactNode } from "react";

/** A button that opens a small list under it. A choice, Escape or a click elsewhere closes it. */
export function Menu({
  label,
  className,
  list = "",
  button,
  children,
}: {
  /** What the button is called: it shows only an icon or a letter. */
  label: string;
  className: string;
  /** A class for the list. */
  list?: string;
  button: ReactNode;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const inside = (el: EventTarget | null) => box.current?.contains(el as Node | null) ?? false;

  useEffect(() => {
    if (!open) return;
    const onDown = (e: Event) => !inside(e.target) && setOpen(false);
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      box.current?.querySelector("button")?.focus();
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className="mn" ref={box} onBlur={(e) => e.relatedTarget && !inside(e.relatedTarget) && setOpen(false)}>
      <button
        type="button"
        className={className}
        aria-label={label}
        title={label}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {button}
      </button>
      {open && (
        <div className={`mn-p ${list}`.trim()} onClick={(e) => (e.target as Element).closest("a, button") && setOpen(false)}>
          {children}
        </div>
      )}
    </div>
  );
}
