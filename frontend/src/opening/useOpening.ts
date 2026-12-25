import { useEffect, useRef, useState } from "react";

/** True once the fonts are there. An opening measures and draws letters, so it waits for them, but not long. */
export function useFonts(): boolean {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let live = true;
    const go = () => live && setReady(true);
    const wanted = ['700 20px "IBM Plex Sans"', '400 20px "IBM Plex Mono"', '500 20px "IBM Plex Mono"', '600 20px "IBM Plex Mono"'];
    const fonts = document.fonts;
    if (fonts) Promise.all(wanted.map((f) => fonts.load(f))).then(go, go);
    else go();
    const timer = window.setTimeout(go, 800);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, []);
  return ready;
}

/** Alone they do nothing: Alt+Tab to another window is no wish to end it, and Shift comes before a letter. */
const HELD_WITH_ANOTHER = ["Alt", "AltGraph", "Control", "Meta", "Shift"];

/** A click or any key ends an opening. The key still does its work, so a letter lands in the name box.
 * A key that repeats was pressed before: Enter in the address bar, still held down when the page is there. */
export function useSkip(skip: () => void) {
  const latest = useRef(skip);
  latest.current = skip;
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (!e.repeat && !HELD_WITH_ANOTHER.includes(e.key)) latest.current();
    };
    const click = () => latest.current();
    window.addEventListener("keydown", key, true);
    window.addEventListener("mousedown", click, true);
    return () => {
      window.removeEventListener("keydown", key, true);
      window.removeEventListener("mousedown", click, true);
    };
  }, []);
}

/** While an opening draws the logo, the one on the page is hidden (opening.css). */
export function hideBrand(hide: boolean) {
  document.documentElement.classList.toggle("opening-on", hide);
}
