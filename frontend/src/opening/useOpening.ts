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

/** A click or any key ends an opening. The key still does its work, so a letter lands in the name box. */
export function useSkip(skip: () => void) {
  const latest = useRef(skip);
  latest.current = skip;
  useEffect(() => {
    const go = () => latest.current();
    window.addEventListener("keydown", go, true);
    window.addEventListener("mousedown", go, true);
    return () => {
      window.removeEventListener("keydown", go, true);
      window.removeEventListener("mousedown", go, true);
    };
  }, []);
}

/** While an opening draws the logo, the one on the page is hidden (opening.css). */
export function hideBrand(hide: boolean) {
  document.documentElement.classList.toggle("opening-on", hide);
}
