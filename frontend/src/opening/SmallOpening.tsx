import { useLayoutEffect, useRef } from "react";
import { findBrand } from "./brand";
import { Clock } from "./clock";
import { at, overPicture, WORD } from "./frame";
import { LogoDrawing } from "./LogoDrawing";
import { hideBrand, useFonts, useSkip } from "./useOpening";

const LENGTH = 1400;

/** The one for every other day: only the logo on the page moves, and the page can be used at once. */
export function SmallOpening({ done }: { done: () => void }) {
  const root = useRef<HTMLDivElement>(null);
  const fonts = useFonts();
  useSkip(done);

  useLayoutEffect(() => {
    if (!fonts || !root.current) return;
    const brand = findBrand();
    if (!brand) return done();
    const clock = new Clock();
    const one = (q: string) => root.current!.querySelector<HTMLElement>(q)!;
    const all = (q: string) => [...root.current!.querySelectorAll<HTMLElement>(q)];
    try {
      one(".op-logo").style.transform = overPicture(brand.logo);
      one(".op-word").style.transform = at(brand.name.x, brand.name.y, brand.name.font / WORD);
      one(".op-tag").style.transform = at(brand.line.x, brand.line.y, brand.line.font / 24);
      hideBrand(true);
      // The whole logo is there from the start. The ring runs round once, the magnifier looks at the
      // lines, the bars grow again, the star turns, and a light goes through the name.
      clock.add(
        all(".op-ring"),
        [
          { strokeDashoffset: 0 },
          { strokeDashoffset: -1, offset: 0.38, easing: "steps(1,start)" },
          { strokeDashoffset: 1, offset: 0.381 },
          { strokeDashoffset: 0 },
        ],
        60,
        950,
        "ease-in-out",
      );
      const look = [
        { transform: "none" },
        { transform: "translate(-110px,-146px)", offset: 0.4 },
        { transform: "translate(-104px,-142px)", offset: 0.55 },
        { transform: "none" },
      ];
      clock.add(one(".op-mag"), look, 120, 900, "ease-in-out");
      const grow = [{ transform: "none" }, { transform: "scaleY(.12)", offset: 0.4 }, { transform: "none" }];
      all(".op-bar").forEach((el, i) => clock.add(el, grow, 640 + i * 70, 560, "ease-in-out"));
      const turn = [
        { transform: "none" },
        { transform: "rotate(90deg) scale(.45)", offset: 0.45 },
        { transform: "rotate(180deg) scale(1)" },
      ];
      clock.add(one(".op-star"), turn, 620, 640, "ease-in-out");
      const light = [{ color: "#1a1a1a" }, { color: "#1577f7", offset: 0.35 }, { color: "#1a1a1a" }];
      all(".op-word i").forEach((el, i) => clock.add(el, light, 420 + i * 70, 420, "linear"));
      clock.seek(0);
      clock.play(LENGTH, done, done);
    } catch (e) {
      console.error("The opening stopped", e);
      done();
    }
    window.addEventListener("resize", done);
    return () => {
      window.removeEventListener("resize", done);
      clock.clear();
      hideBrand(false);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fonts]);

  return (
    <div className="op op-small" ref={root} aria-hidden="true" hidden={!fonts}>
      <div className="op-logo">
        <LogoDrawing />
      </div>
      <div className="op-word">
        {[..."LUMINA"].map((l) => (
          <i key={l}>{l}</i>
        ))}
      </div>
      <div className="op-tag">Analysis workbench</div>
    </div>
  );
}
