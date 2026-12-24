// The logo and the name on the page behind an opening. It ends there, and nowhere else.

interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
  /** The size of its letters. */
  font: number;
}

export interface Brand {
  logo: Box;
  name: Box;
  line: Box;
}

/** Where they are in the window, or null when none is to be seen (the sidebar can be hidden). */
export function findBrand(): Brand | null {
  for (const el of document.querySelectorAll(".ps-brand, .welcome-brand")) {
    const parts = ["img", "b", "small"].map((q) => el.querySelector(q));
    if (!parts.every((p) => p?.getClientRects().length)) continue;
    const [logo, name, line] = parts.map((p): Box => {
      const r = p!.getBoundingClientRect();
      return { x: r.left, y: r.top, w: r.width, h: r.height, font: parseFloat(getComputedStyle(p!).fontSize) };
    });
    return { logo, name, line };
  }
  return null;
}

/** The parts of the first pages that come in one after the other. */
const PARTS =
  ".welcome-l h1, .welcome-l p, .welcome-l li, .card-form, " +
  ".ps-nav, .ps-h, .ps-projects, .ps-list, .ps-foot, .ph, .page-head, #proj-h, .tile, .grow-sec";

export function pageComesIn(wait: number): Animation[] {
  return [...document.querySelectorAll(PARTS)].map((el, i) =>
    el.animate([{ opacity: 0, transform: "translateY(16px)" }, { opacity: 1, transform: "none" }], {
      delay: wait + Math.min(i, 18) * 34, // many projects: the last ones come together
      duration: 460,
      easing: "cubic-bezier(.16,1,.3,1)",
      fill: "backwards",
    }),
  );
}
