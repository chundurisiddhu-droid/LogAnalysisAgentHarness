import { useCallback, useState } from "react";

/** A yes/no choice that this browser remembers, such as whether the sidebar is shown. */
export function useStoredFlag(key: string, start: boolean): [boolean, (on: boolean) => void] {
  const [on, setOn] = useState(() => {
    const saved = localStorage.getItem(key);
    return saved === null ? start : saved === "1";
  });
  const set = useCallback(
    (next: boolean) => {
      localStorage.setItem(key, next ? "1" : "0");
      setOn(next);
    },
    [key],
  );
  return [on, set];
}
