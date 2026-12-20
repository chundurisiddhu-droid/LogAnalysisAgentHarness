import { LABEL_TEXT, type EvidenceLabel } from "../api";

/** An evidence label: Confirmed (green), Hypothesis (amber), Ruled out (grey). Never a score. */
export function LabelChip({ label, prefix }: { label: EvidenceLabel; prefix?: string }) {
  return (
    <span className={`lchip ${label}`}>
      {prefix && <span className="lchip-p">{prefix}</span>}
      {LABEL_TEXT[label]}
    </span>
  );
}
