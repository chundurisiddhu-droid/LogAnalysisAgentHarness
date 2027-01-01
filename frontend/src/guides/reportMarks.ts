// Numbered boxes on the example report in the user guide. LUMINA doesn't know how an uploaded template
// looks, so the template says what gets a box: an element with data-guide="What this is." (docs/19).
// The boxes on LUMINA's own layout are here.

import type { ReportExample } from "../api";
import { withScript } from "../reportLinks";

const OWN: [selector: string, text: string][] = [
  [".rc-badge", "The label of the root cause: Confirmed, Hypothesis or Ruled out."],
  [".head .meta", "The version and the date of the report, the model, and the link to the ticket."],
  ["#s-summary", "The course of events in three sentences."],
  ["#s-expected_actual .refs", "Cited log lines. In a real report, a click opens the full log at that line."],
];

/** What the boxes say, in the order of their numbers, and the page with the boxes in it. */
export function markReport({ html, scripts, custom }: ReportExample): { html: string; texts: string[] } {
  const page = new DOMParser().parseFromString(html, "text/html");
  const own = custom ? null : OWN.filter(([selector]) => page.querySelector(selector));
  const texts = own
    ? own.map(([, text]) => text)
    : Array.from(page.querySelectorAll("[data-guide]"), (el) => el.getAttribute("data-guide") ?? "");
  if (!texts.length) return { html, texts };
  const selectors = JSON.stringify(own && own.map(([selector]) => selector));
  return { html: withScript(html, scripts, `(${drawBoxes.toString()})(${selectors});`), texts };
}

/** Runs inside the report. It is sent there as text, so it may use nothing from outside itself.
 * ``selectors``: the first element of each gets a box; null: every element with data-guide. */
export function drawBoxes(selectors: string[] | null): void {
  document.addEventListener("DOMContentLoaded", () => {
    const marked = selectors
      ? selectors.map((s) => document.querySelector(s)).filter((el) => el !== null)
      : Array.from(document.querySelectorAll("[data-guide]"));
    const boxes = marked.map((el, i) => {
      const box = document.createElement("div");
      box.setAttribute("aria-hidden", "true");
      box.style.cssText =
        "position:fixed;z-index:2147483646;pointer-events:none;box-sizing:border-box;" +
        "border:3px solid #d9480f;border-radius:9px;box-shadow:0 0 0 2px rgba(255,255,255,.45)";
      const dot = document.createElement("div");
      dot.textContent = String(i + 1);
      dot.style.cssText =
        "position:absolute;width:26px;height:26px;border-radius:50%;background:#d9480f;color:#fff;" +
        "font:700 16px/26px sans-serif;text-align:center";
      box.append(dot);
      document.body.append(box);
      return { el, box, dot };
    });
    const draw = () => {
      for (const { el, box, dot } of boxes) {
        const inside = document.createRange();
        inside.selectNodeContents(el);
        const [r, c, style] = [el.getBoundingClientRect(), inside.getBoundingClientRect(), getComputedStyle(el)];
        // As wide as what is in it: a line of text is often as wide as the page.
        const left = Math.max(2, c.left - parseFloat(style.paddingLeft) - 6);
        const right = Math.min(innerWidth - 2, c.right + parseFloat(style.paddingRight) + 6);
        const top = Math.max(2, r.top - 6);
        const bottom = Math.min(innerHeight - 2, r.bottom + 6);
        // Not while something else is in front of it, or while it is scrolled away.
        const at = document.elementFromPoint((left + right) / 2, (top + bottom) / 2);
        const seen = r.height > 0 && bottom > top && at !== null && (el.contains(at) || at.contains(el));
        box.style.display = seen ? "" : "none";
        box.style.left = `${left}px`;
        box.style.top = `${top}px`;
        box.style.width = `${right - left}px`;
        box.style.height = `${bottom - top}px`;
        dot.style.left = `${-3 - Math.min(18, left - 1)}px`;
        dot.style.top = `${-3 - Math.min(14, top)}px`;
      }
    };
    draw();
    for (const name of ["scroll", "resize", "load"]) addEventListener(name, draw, true);
    // A click may open another part of the report.
    addEventListener("click", () => requestAnimationFrame(draw));
  });
}
