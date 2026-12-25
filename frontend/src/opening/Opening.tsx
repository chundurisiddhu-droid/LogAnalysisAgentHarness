import "./opening.css";

import { useEffect, useState } from "react";
import { FullOpening } from "./FullOpening";
import { SmallOpening } from "./SmallOpening";
import { openingNow, rememberOpening } from "./when";

/** What LUMINA shows when it is opened: the full opening the first time in a browser, the small one in
 * the corner the first time on a later day, else nothing. It lies over the page, which loads behind it,
 * and is a part of its own, so that it doesn't matter which page comes first. */
export function Opening() {
  const [kind, setKind] = useState(openingNow);
  // It counts from its first frame on the screen, so a reload in the middle doesn't show it again. Not
  // from the start of the page: browsers load pages ahead that nobody opens, and those get no frames.
  useEffect(() => {
    if (!kind) return;
    const frame = requestAnimationFrame(rememberOpening);
    return () => cancelAnimationFrame(frame);
  }, [kind]);
  function done() {
    rememberOpening(); // also when it had nothing to show or failed: once is enough
    setKind(null);
  }

  if (kind === "full") return <FullOpening done={done} />;
  if (kind === "small") return <SmallOpening done={done} />;
  return null;
}
