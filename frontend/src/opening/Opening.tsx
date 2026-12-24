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
  useEffect(() => {
    if (kind) rememberOpening(); // at the start: a reload in the middle doesn't show it again
  }, [kind]);

  if (kind === "full") return <FullOpening done={() => setKind(null)} />;
  if (kind === "small") return <SmallOpening done={() => setKind(null)} />;
  return null;
}
