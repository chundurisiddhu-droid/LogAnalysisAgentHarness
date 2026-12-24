// The two ways a start screen goes: the logo flies to the one in the sidebar when the agent works,
// and the card shrinks into the corner when someone goes on with something else.

import { findBrand } from "../opening/brand";

const EASE = "cubic-bezier(.6,0,.2,1)";

/** A copy that lies over everything where the original is. It moves, so that React's own elements stay. */
function copyOf(el: Element, className: string): HTMLElement {
  const box = el.getBoundingClientRect();
  const copy = document.createElement("div");
  copy.className = className;
  copy.inert = true;
  Object.assign(copy.style, { left: `${box.left}px`, top: `${box.top}px`, width: `${box.width}px`, height: `${box.height}px` });
  copy.append(el.cloneNode(true));
  document.body.append(copy);
  return copy;
}

/** The finished logo becomes the page's own one. ``ended`` comes once it is there. */
export function flyToBrand(screen: HTMLElement, ended: () => void): () => void {
  const logo = screen.querySelector(".start-logo")!;
  const box = screen.querySelector<HTMLElement>(".start-box")!;
  const from = logo.querySelector(".edge")!.getBoundingClientRect();
  const to = findBrand()?.logo; // the sidebar can be hidden
  const fade = { duration: 320, easing: "ease-in", fill: "forwards" } as const;
  box.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "scale(.97)" }], fade);
  const ground = screen.animate([{ backgroundColor: "#f3f3f3" }, { backgroundColor: "rgba(243,243,243,0)" }], {
    delay: 160,
    duration: 340,
    fill: "both",
  });
  if (!to || !from.width) {
    ground.onfinish = ended;
    return () => ground.cancel();
  }
  const copy = copyOf(logo, "start-fly");
  const own = copy.getBoundingClientRect();
  const scale = to.w / from.width;
  copy.style.transformOrigin = `${from.left - own.left}px ${from.top - own.top}px`;
  const [x, y] = [to.x - from.left, to.y + (to.h - from.height * scale) / 2 - from.top];
  const fly = copy.animate([{ transform: "none" }, { transform: `translate(${x}px,${y}px) scale(${scale})` }], {
    duration: 760,
    easing: EASE,
    fill: "forwards",
  });
  fly.onfinish = () => {
    copy.remove();
    ended();
  };
  return () => {
    fly.cancel();
    copy.remove();
  };
}

/** The card goes to where the small card shows on the other pages. The next page is there already. */
export function shrinkToCorner(screen: HTMLElement) {
  const box = screen.querySelector(".start-box")!;
  const at = box.getBoundingClientRect();
  const copy = copyOf(box, "start-ghost");
  const [w, h] = [440, 62];
  const [x, y] = [window.innerWidth - 24 - w - at.left, window.innerHeight - 10 - h - at.top];
  const to = `translate(${x}px,${y}px) scale(${w / at.width},${h / at.height})`;
  copy.animate(
    [{ transform: "none", opacity: 1 }, { opacity: 1, offset: 0.6 }, { transform: to, opacity: 0 }],
    { duration: 460, easing: EASE, fill: "forwards" },
  ).onfinish = () => copy.remove();
}
