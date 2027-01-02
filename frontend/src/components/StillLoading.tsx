import { useSyncExternalStore } from "react";
import { isLate, onLate } from "../waiting";

/** On every page, while LUMINA takes longer than a moment to answer. */
export function StillLoading() {
  const late = useSyncExternalStore(onLate, isLate);
  if (!late) return null;
  return (
    <div className="still-loading" role="status">
      Still loading…
    </div>
  );
}
