import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { GraphBrief, Ticket } from "../api";
import { fmtDay } from "../format";
import { list } from "../runs";
import { softwareOf, standsFor } from "../software";
import { Icon } from "./Icon";

/** What a person chose, else what LUMINA chooses: the version in the ticket, else the default. Nothing
 * when the ticket names one that has no code graph: then a person has to choose. */
export function chosenSoftware(
  versions: GraphBrief[],
  first: GraphBrief | null,
  ticket: Ticket | null,
  byHand: string | null,
): GraphBrief | undefined {
  const byId = (id: string | null | undefined) => versions.find((g) => g.id === id);
  return byId(byHand) ?? (ticket?.versions?.length ? byId(ticket.graph_version_id) : byId(first?.id));
}

/** The line next to the list: where the choice comes from, or what is wrong with it. */
function Hint({
  versions,
  value,
  ticket,
  byHand,
  onPick,
}: {
  versions: GraphBrief[];
  value: GraphBrief | undefined;
  ticket: Ticket | null;
  byHand: boolean;
  onPick: (id: string) => void;
}) {
  const names = ticket?.versions ?? [];
  const fits = versions.find((g) => g.id === ticket?.graph_version_id);
  const says = `The ticket says ${list(names)}`;
  let tone = "";
  let text: ReactNode;
  if (!ticket)
    text = "The agent works with the code of this version. If the ticket names a version, LUMINA chooses it for you.";
  else if (!names.length) text = "The ticket names no version. Choose the one that the logs are from.";
  else if (!fits) {
    tone = " warn";
    text = `${says}, but there is no code graph for it. ${
      value ? "The agent is told that the code can differ." : "Choose the version that is nearest."
    }`;
  } else if (value && !standsFor(names, value.software_version)) {
    tone = " warn";
    text = (
      <>
        {says}, and you chose {softwareOf(value)}.{" "}
        <button type="button" onClick={() => onPick(fits.id)}>
          Take {softwareOf(fits)}
        </button>
      </>
    );
  } else {
    tone = " tk";
    const it = names.length === 1 && names[0] === fits.software_version ? "it" : softwareOf(fits);
    text = byHand ? `${says}.` : `${says}, so LUMINA chose ${it}. You can change it.`;
  }
  return (
    <div className={`vp-h${tone}`} role="status">
      <span>{text}</span>
    </div>
  );
}

/** The software version for a new investigation, when the project has code graphs of several (F-57). */
export function SoftwarePicker({
  versions,
  value,
  ticket,
  byHand,
  onPick,
  disabled,
}: {
  /** The newest code first. */
  versions: GraphBrief[];
  value: GraphBrief | undefined;
  ticket: Ticket | null;
  /** A person chose it. */
  byHand: boolean;
  onPick: (id: string) => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const inside = (el: EventTarget | null) => box.current?.contains(el as Node | null) ?? false;
  const options = () => [...(box.current?.querySelectorAll<HTMLElement>("[role=option]") ?? [])];

  useEffect(() => {
    if (!open) return;
    const all = options();
    (all.find((o) => o.getAttribute("aria-selected") === "true") ?? all[0])?.focus();
    const onDown = (e: Event) => !inside(e.target) && setOpen(false);
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, [open]);

  const close = () => {
    setOpen(false);
    button.current?.focus();
  };
  function onKey(e: KeyboardEvent) {
    const all = options();
    const at = all.indexOf(document.activeElement as HTMLElement);
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: all.length - 1 }[e.key];
    if (e.key === "Escape") close();
    else if (to === undefined) return;
    else if (!open) setOpen(true);
    else all[Math.max(0, Math.min(all.length - 1, to))]?.focus();
    e.preventDefault();
  }

  return (
    <div className="ngrid">
      <div className="ncol">
        <span className="lbl" id="sv">
          Software version <i aria-hidden="true">*</i> <small>of the logs</small>
        </span>
        <div
          className="vp"
          ref={box}
          onKeyDown={onKey}
          onBlur={(e) => e.relatedTarget && !inside(e.relatedTarget) && setOpen(false)}
        >
          <button
            ref={button}
            type="button"
            className={`fld vp-b${value ? "" : " ask"}`}
            aria-haspopup="listbox"
            aria-expanded={open}
            aria-labelledby="sv sv-now"
            disabled={disabled}
            onClick={() => setOpen(!open)}
          >
            <span id="sv-now">
              <b title={value?.software_version}>{value ? softwareOf(value) : "Choose a version"}</b>
              <span className="vp-d">
                {value
                  ? value.software_version
                    ? `Code of ${fmtDay(value.code_date)}`
                    : "Software version not given"
                  : `None fits ${list(ticket?.versions ?? [])}`}
              </span>
            </span>
            <Icon name="down" size={16} />
          </button>
          {open && (
            <div className="vp-l" role="listbox" aria-labelledby="sv">
              {versions.map((g, i) => (
                <button
                  key={g.id}
                  type="button"
                  role="option"
                  aria-selected={g.id === value?.id}
                  className={`vp-o${g.id === value?.id ? " on" : ""}`}
                  onClick={() => {
                    onPick(g.id);
                    close();
                  }}
                >
                  <span className="vp-c">{g.id === value?.id && <Icon name="check" size={16} />}</span>
                  <b>{softwareOf(g)}</b>
                  <span>
                    {i === 0 && <span className="vp-t">Newest</span>}
                    {standsFor(ticket?.versions ?? [], g.software_version) && (
                      <span className="vp-t tk">In the ticket</span>
                    )}
                  </span>
                  <small>
                    {g.software_version ? `Code of ${fmtDay(g.code_date)}` : "Software version not given"} · code graph v
                    {g.number}
                  </small>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
      <div className="ncol vp-side">
        <Hint versions={versions} value={value} ticket={ticket} byHand={byHand} onPick={onPick} />
      </div>
    </div>
  );
}
