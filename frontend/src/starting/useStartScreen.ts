import { useEffect, useState } from "react";
import type { Investigation } from "../api";
import { hasStopped, isDone } from "./flow";
import { isFresh, unfollow } from "./watch";

/** Whether an investigation's page shows the start screen: until the agent works, to everyone who
 * opens it; then the screen gives way to the conversation. Someone who pressed "Start" a moment ago
 * sees it also when LUMINA is quicker than the page. */
export function useStartScreen(inv: Investigation | undefined) {
  // One start of one investigation. "Try again" after someone left the screen shows it again.
  const key = inv?.start ? `${inv.id} ${inv.start.attempt} ${hasStopped(inv)}` : "";
  const [open, setOpen] = useState("");
  const [leaving, setLeaving] = useState("");
  const [left, setLeft] = useState("");
  const due = inv !== undefined && key !== "" && !inv.files_deleted_at && (!isDone(inv) || isFresh(inv.id));
  const on = left !== key && (due || (key !== "" && open === key));
  if (due && on && open !== key) setOpen(key); // it stays until its animation has ended
  const id = inv?.id;
  useEffect(() => {
    if (id && !on) unfollow(id); // whoever sees the investigation needs no card for it
  }, [id, on]);
  return {
    on,
    /** The conversation shows below while the screen goes. */
    leaving: on && leaving === key,
    leave: () => setLeaving(key),
    end: () => setLeft(key),
  };
}
