// Makes the cited lines in a report open the log view.
//
// A report is one HTML file in a closed-off frame: LUMINA can't reach into it, and it can't reach
// LUMINA. So LUMINA puts a small script of its own into the page when it is shown. The script
// sends the cited line to the page around the frame, which opens the log. The report as it is stored
// and downloaded has no such script. That way it works for every report, also for old ones and for
// those in an uploaded template, which only has to keep `data-ref` (docs/19).

import { parseCitation, type LogPlace } from "./logPlace";

export interface LogLinks {
  /** The full address of the log view; the citation is added at its end. */
  page: string;
  /** The log files are deleted: a click goes to the copy in the report, as before. */
  gone: boolean;
  /** The full address of the page with the good run beside the log with the problem. */
  compare?: string;
  /** The part of the report to begin at: the id of an element. */
  show?: string;
}

/** What the script in the frame says: someone clicked a cited line. */
export interface LogClick {
  place: LogPlace;
  /** False when the log isn't there any more. */
  here: boolean;
}

export function readClick(data: unknown): LogClick | null {
  const d = data as { lumina?: unknown; ref?: unknown; here?: unknown } | null;
  if (typeof d !== "object" || d === null || d.lumina !== "log" || typeof d.ref !== "string") return null;
  const place = parseCitation(d.ref);
  return place && { place, here: d.here !== false };
}

const POLICY = /(<meta http-equiv="Content-Security-Policy" content=")([^"]*)(">)/i;
const HEAD = /<head(\s[^>]*)?>/i;

/** The report with the script in it. A report without scripts of its own still can't run any: its
 * policy lets only this one run, by a number that is new each time. */
export function withLogLinks(html: string, scripts: boolean, links: LogLinks): string {
  const settings = JSON.stringify(links).replace(/</g, "\\u003c");
  return withScript(html, scripts, `(${inFrame.toString()})(${settings});`);
}

/** A page with a script of LUMINA's in it. ``scripts``: whether the page may run its own. */
export function withScript(html: string, scripts: boolean, code: string): string {
  const add = (page: string, tag: string) => page.replace(HEAD, (head) => head + tag);
  if (scripts) return add(html, `<script>${code}</script>`);
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  const once = [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
  const rule = `script-src 'nonce-${once}'`;
  const page = POLICY.test(html)
    ? html.replace(POLICY, (_, a: string, policy: string, b: string) => `${a}${policy}; ${rule}${b}`)
    : add(
        html,
        `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; ${rule}">`,
      );
  // After the policy: a script before it would run whatever the policy says.
  return page.replace(POLICY, (policy) => `${policy}<script nonce="${once}">${code}</script>`);
}

/** Runs inside the report. It is sent there as text, so it may use nothing from outside itself. */
export function inFrame(links: LogLinks): void {
  const LINES = /^\/inputs\/.+:\d+(-\d+)?$/;
  // As in logPlace.ts.
  const IN_TEXT =
    /\/inputs\/(?:[^\s`"]*?\.[A-Za-z]\w*:\d+(?:-\d+)?(?!\w|-\d|\.\w)|[^\s`"]+?:\d+(?:-\d+)?(?!\w|-\d|[:.]\w))/g;
  const refs = new Map<Element, string>();
  let clicked: Element | null = null;
  let clickedAt = 0;

  const isHere = (ref: string) => !links.gone || ref.startsWith("/inputs/ticket.md:");

  function link(a: Element, ref: string) {
    refs.set(a, ref);
    if (!isHere(ref)) return;
    // A real address too: Ctrl+click and the middle button open the log in a tab of its own.
    a.setAttribute("href", links.page + encodeURIComponent(ref));
    a.setAttribute("target", "_blank");
    a.setAttribute("rel", "noopener");
    a.setAttribute("title", `Open ${ref} in the log`);
  }

  /** What an item of the evidence list shows. Reports before 0.11.0 have it only in the title, and
   * so has "Log lines involved" before 0.24.0. */
  function shownIn(block: Element | null): string {
    const said = block?.matches("details") ? block.querySelector("summary")?.textContent : "";
    return block?.getAttribute("data-ref") ?? (said ?? "").trim().replace(/^\[\d+\]\s*/, "");
  }

  const numberOf = (el: Element) => (/^\d+$/.test(el.textContent?.trim() ?? "") ? Number(el.textContent) : 0);
  const isNumber = (n: Node | null) => n instanceof Element && n.classList.contains("ln");
  /** Whether a line has an element of its own, rather than one block of text with all lines. */
  const alone = (n: Element) => Array.from(n.parentElement?.children ?? []).filter(isNumber).length === 1;

  function canClick(n: Element) {
    n.parentElement?.classList.add("lumina-lines");
    n.parentElement?.setAttribute("title", "Click a line to see it in the log");
  }

  /** A line with its number and its text, to know it again. */
  function copyOf(n: Element): string {
    let text = "";
    for (let s = n.nextSibling; s && !isNumber(s); s = s.nextSibling) text += s.textContent;
    return `${numberOf(n)} ${text.replace(/\s+/g, " ").trim()}`;
  }

  function prepare() {
    const copied = new Map<string, string>(); // every line in the evidence list, and where it is from
    const style = document.createElement("style");
    style.textContent =
      ".lumina-open{margin-left:12px;font-size:12px;font-weight:400;color:inherit;opacity:.8;" +
      "text-decoration:underline;white-space:nowrap}.lumina-open:hover{opacity:1}" +
      ".lumina-lines{cursor:pointer}@media print{.lumina-open{display:none}}";
    document.head.append(style);

    for (const a of Array.from(document.querySelectorAll("a"))) {
      // The drawings link to the evidence list, and the list says which line that is.
      const to = a.getAttribute("href") ?? "";
      const ref = a.getAttribute("data-ref") ?? (to.startsWith("#ev-") ? shownIn(document.getElementById(to.slice(1))) : "");
      if (LINES.test(ref)) link(a, ref);
    }
    for (const block of Array.from(document.querySelectorAll("[data-ref], details"))) {
      const ref = shownIn(block);
      if (block.matches("a") || !LINES.test(ref) || !isHere(ref)) continue;
      refs.set(block, ref);
      block.classList.add("lumina-log");
      for (const n of Array.from(block.querySelectorAll(".ln"))) {
        canClick(n);
        if (!numberOf(n)) continue;
        const at = `${ref.replace(/:[\d-]+$/, "")}:${numberOf(n)}`;
        const line = copyOf(n);
        copied.set(line, (copied.get(line) ?? at) === at ? at : ""); // the same in two files: can't tell
      }
      const title = block.matches("details") ? block.querySelector("summary") : null;
      const head = title ?? (block.id.startsWith("ev-") ? block.firstElementChild : null);
      if (!head || !/^(SUMMARY|DIV|HEADER|P|H[1-6])$/.test(head.tagName)) continue;
      const open = document.createElement("a");
      open.className = "lumina-open";
      open.textContent = "Open in the log";
      link(open, ref);
      head.append(open);
    }
    // A template may show the same lines again elsewhere, for example in the timeline.
    for (const n of Array.from(document.querySelectorAll(".ln"))) {
      const ref = numberOf(n) && !n.closest(".lumina-log,a,button,summary") && copied.get(copyOf(n));
      if (!ref || !n.parentElement || !alone(n)) continue;
      canClick(n);
      n.parentElement.classList.add("lumina-copy");
      refs.set(n.parentElement, ref);
    }
    if (links.compare && !links.gone) linkGoodRun(links.compare);
    linkSentences();
    if (links.show) document.getElementById(links.show)?.scrollIntoView();
  }

  /** The section about the good run says which lines are the same step in both logs. */
  function linkGoodRun(page: string) {
    for (const place of Array.from(document.querySelectorAll("[data-good][data-problem]"))) {
      const [good, problem] = ["data-good", "data-problem"].map((name) => place.getAttribute(name) ?? "");
      if (!LINES.test(good) || !LINES.test(problem)) continue;
      const a = document.createElement("a");
      a.href = `${page}?good=${encodeURIComponent(good)}&problem=${encodeURIComponent(problem)}`;
      a.target = "_blank";
      a.rel = "noopener";
      a.style.cssText = "color:inherit;text-decoration:underline";
      a.textContent = "Open both logs side by side";
      place.append(a);
    }
  }

  /** Citations that the agent wrote in a sentence. */
  function linkSentences() {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const texts: Text[] = [];
    while (walker.nextNode()) {
      const node = walker.currentNode as Text;
      if (node.data.includes("/inputs/") && !node.parentElement?.closest("a,summary,script,style,svg,textarea,[data-ref]")) {
        texts.push(node);
      }
    }
    for (const node of texts) {
      for (const hit of Array.from(node.data.matchAll(IN_TEXT)).reverse()) {
        if (!isHere(hit[0])) continue;
        const rest = node.splitText(hit.index);
        rest.splitText(hit[0].length);
        const a = document.createElement("a");
        a.style.cssText = "color:inherit;text-decoration:underline";
        a.textContent = hit[0];
        link(a, hit[0]);
        rest.replaceWith(a);
      }
    }
  }

  /** The number of the line at the pointer; 0 between lines. */
  function lineAt(target: Element, block: Element, e: MouseEvent): number {
    for (let el: Element | null = target; el && el !== block; el = el.parentElement) {
      if (isNumber(el)) return numberOf(el);
      const numbers = Array.from(el.children).filter(isNumber);
      if (numbers.length === 1) return numberOf(numbers[0]);
      if (!numbers.length) continue;
      // All lines in one block of text: the number before the place that was clicked.
      const doc = document as Document & {
        caretPositionFromPoint?: (x: number, y: number) => { offsetNode: Node } | null;
        caretRangeFromPoint?: (x: number, y: number) => Range | null;
      };
      let at: Node | null | undefined =
        doc.caretPositionFromPoint?.(e.clientX, e.clientY)?.offsetNode ??
        doc.caretRangeFromPoint?.(e.clientX, e.clientY)?.startContainer;
      while (at && at.parentNode !== el) at = at.parentNode;
      while (at && !isNumber(at)) at = at.previousSibling;
      return at instanceof Element ? numberOf(at) : 0;
    }
    return 0;
  }

  function onClick(e: MouseEvent) {
    if (e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || !(e.target instanceof Element)) return;
    const a = e.target.closest("a");
    let ref = a ? refs.get(a) : undefined;
    if (!a) {
      const block = e.target.closest(".lumina-log,.lumina-copy");
      const whole = block ? refs.get(block) : undefined;
      // Someone who marks text to copy it doesn't want to go anywhere.
      if (!block || !whole || !getSelection()?.isCollapsed) return;
      const line = lineAt(e.target, block, e);
      if (block.matches(".lumina-copy")) ref = whole;
      else if (line) ref = whole.replace(/:[\d-]+$/, `:${line}`);
    }
    if (!ref) return;
    const here = isHere(ref);
    if (here) {
      e.preventDefault();
      e.stopPropagation();
      clicked = e.target;
      clickedAt = Date.now();
    }
    parent.postMessage({ lumina: "log", ref, here }, new URL(links.page).origin);
  }

  document.addEventListener("click", onClick, true);
  // The log opens below and takes some of the height: keep what was clicked in view.
  addEventListener("resize", () => {
    if (!clicked || Date.now() - clickedAt > 1500) return;
    const { top, bottom } = clicked.getBoundingClientRect();
    if (top < 0 || bottom > innerHeight - 24) clicked.scrollIntoView({ block: "center" });
  });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", prepare);
  else prepare();
}
