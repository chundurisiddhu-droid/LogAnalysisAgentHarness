import { EVENT_LABEL_TEXT, type EventLabel, type EvidenceLabel } from "../api";

/** An evidence label: Confirmed (green), Hypothesis (amber), Ruled out (grey), and for
 * fault-tree events No data (blue) or Not checked. Never a score. */
export function LabelChip({ label, prefix }: { label: EvidenceLabel | EventLabel; prefix?: string }) {
  return (
    <span className={`lchip ${label}`}>
      {prefix && <span className="lchip-p">{prefix}</span>}
      {EVENT_LABEL_TEXT[label]}
    </span>
  );
}
