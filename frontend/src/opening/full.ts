// The full opening on its clock: what moves when. The moments are milliseconds.

import type { Brand } from "./brand";
import { BACK, easeInOut, easeOut, easeSine, INOUT, part, type Clock, type Point } from "./clock";
import { drawGraph, follow, giveLetters, makeGraph, makeLetters, type Times } from "./codeGraph";
import { at, LENS_K, LOGO_K, overPicture, places, ROW, WORD, WORD_K, type Frame } from "./frame";

const T: Times & { found: number; dock: number } = {
  found: 980, //   the magnifier is on the red line
  graph: 1380, //  the line draws together, the code graph grows out of it
  signal: 1640, // the signal leaves the error
  root: 2560, //   it is at the root cause
  shrink: 2960, // the wall shrinks, the points leave for the letters
  logo: 3600, //   the wall is the window of the logo
  dock: 4620, //   the logo goes to its place on the page
};
const DOCK = 640;
const ZOOM = 1.75; // in the magnifier
const GLASS = 115; // half of its glass

/** A smooth way through some points. */
function curve(p: Point[], u: number): Point {
  const last = p.length - 1;
  const i = Math.min(last - 1, Math.floor(u * last));
  const v = u * last - i;
  const q = (j: number) => p[Math.max(0, Math.min(last, j))];
  const [a, b, c, d] = [q(i - 1), q(i), q(i + 1), q(i + 2)];
  const one = (k: 0 | 1) =>
    0.5 *
    (2 * b[k] +
      (c[k] - a[k]) * v +
      (2 * a[k] - 5 * b[k] + 4 * c[k] - d[k]) * v * v +
      (3 * b[k] - a[k] - 3 * c[k] + d[k]) * v ** 3);
  return [one(0), one(1)];
}

/** The outline of the logo's window, in the units of the wall before it shrinks. */
function outline(f: Frame, points: Point[]) {
  const q = points.map(([x, y]) => `${(((x - 41) / 475) * f.w).toFixed(1)} ${(((y - 200) / 327) * f.h).toFixed(1)}`);
  return `path("M${q[0]}L${q[1]}Q${q[2]} ${q[3]}L${q[4]}Q${q[5]} ${q[6]}L${q[7]}Q${q[8]} ${q[9]}L${q[10]}Q${q[11]} ${q[12]}Z")`;
}
const WINDOW: Point[] = [
  [66, 200], [482, 243], [516, 247], [516, 284], [516, 484], [516, 511], [488, 512],
  [74, 526], [41, 527], [41, 494], [41, 226], [41, 198], [66, 200],
];
const [TL, TR, BR, BL]: Point[] = [[41, 200], [516, 200], [516, 527], [41, 527]];
const WHOLE = [TL, TR, TR, TR, BR, BR, BR, BL, BL, BL, TL, TL, TL];

/** Puts the opening on the clock and returns its length. ``below``: log lines under the one that matters. */
export function buildFull(
  clock: Clock,
  root: HTMLElement,
  f: Frame,
  brand: Brand | null,
  below: number,
  pageIn: (wait: number) => void,
): number {
  const one = (q: string) => root.querySelector<HTMLElement>(q)!;
  const all = (q: string) => [...root.querySelectorAll<HTMLElement>(q)];
  const spot = places(f);
  const [logo, word, tag] = [one(".op-logo"), one(".op-word"), one(".op-tag")];
  const [wall, lens, band, found] = [one(".op-wall"), one(".op-lens"), one(".op-band"), one(".op-found")];
  const [run, inner] = [one(".op-wall .op-lines"), one(".op-lens .op-lines")];
  const [net, zoom] = [one(".op-net") as HTMLCanvasElement, one(".op-zoom") as HTMLCanvasElement];
  const [ink, inkZoom] = [net.getContext("2d"), zoom.getContext("2d")];
  if (!ink || !inkZoom) throw new Error("This browser can't draw");

  const px = Math.min(3, f.k * (window.devicePixelRatio || 1));
  net.width = Math.round(f.w * px);
  net.height = Math.round(f.h * px);
  zoom.width = zoom.height = Math.round(2 * GLASS * px);

  const middle = {
    logo: at(...spot.logo, LOGO_K),
    word: at((f.w - word.offsetWidth * WORD_K) / 2 + 1, spot.wordY, WORD_K),
    tag: at((f.w - tag.offsetWidth) / 2, spot.tagY, 1),
  };
  const graph = makeGraph(f, spot.error, spot.root);
  const letters = makeLetters(ink, WORD * WORD_K, (f.w - word.offsetWidth * WORD_K) / 2 + 1, spot.wordY);
  giveLetters(graph, letters);

  // The wall of lines comes to rest with the line that matters at its height.
  const lines = run.childElementCount;
  const stop = spot.error[1] - ROW / 2 - (lines - 1 - below) * ROW;
  const way: Point[] = [[f.w + 224, f.h * 0.05], [f.w * 0.768, f.h * 0.31], [520, f.h * 0.74], spot.error];
  const mag = one(".op-mag");
  clock.tick((t) => {
    const y0 = stop * easeOut(part(t, 0, 960));
    const signal = easeSine(part(t, T.signal, T.root));
    const u = easeInOut(part(t, T.shrink, T.logo));
    const p = t < T.signal ? curve(way, easeSine(part(t, 160, 1010))) : follow(graph, signal);
    const x = p[0] + (spot.lens[0] - p[0]) * u;
    const y = p[1] + (spot.lens[1] - p[1]) * u;
    run.style.transform = `translateY(${y0}px)`;
    lens.style.transform = at(x, y, 1 + (LENS_K - 1) * u);
    inner.style.transform = `translate(${GLASS - x * ZOOM}px,${GLASS - (y - y0) * ZOOM}px) scale(${ZOOM})`;
    const inLogo = t >= T.logo + 150;
    lens.style.visibility = inLogo ? "hidden" : "";
    mag.style.visibility = inLogo ? "" : "hidden";
    if (t < T.logo + 500) drawGraph(ink, graph, letters, f, t, T, signal, { zoom: px, x: 0, y: 0 });
    if (!inLogo) {
      const view = { zoom: px * ZOOM, x: px * (GLASS - x * ZOOM), y: px * (GLASS - y * ZOOM) };
      drawGraph(inkZoom, graph, letters, f, t, T, signal, view, true);
    }
  });

  clock.add(wall, [{ opacity: 0 }, { opacity: 1 }], 0, 160, "linear");
  // The line is found; it draws together into one red point.
  const dim = [{ opacity: 1 }, { opacity: 0.28, offset: 0.35 }, { opacity: 0.28, offset: 0.6 }, { opacity: 0 }];
  clock.add(run, dim, T.found, 760, "linear");
  clock.add(inner, [{ opacity: 1 }, { opacity: 0 }], T.graph, 240, "linear");
  clock.add(band, [{ transform: "scaleX(0)" }, { transform: "scaleX(1)" }], T.found, 300, INOUT);
  clock.add(band, [{ transform: "scaleX(1)" }, { transform: "scale(.008,.4)" }], T.graph, 300, INOUT, "forwards");
  clock.add(band, [{ opacity: 1 }, { opacity: 0 }], T.graph + 290, 60, "linear", "forwards");
  clock.add(found, [{ opacity: 0 }, { opacity: 1 }], T.found + 40, 140, "linear");
  clock.add(found, [{ opacity: 1 }, { opacity: 0 }], T.graph, 130, "linear", "forwards");

  // The wall becomes the window of the logo, and the magnifier its magnifier.
  const [x0, y0] = [spot.logo[0] + 41 * LOGO_K, spot.logo[1] + 200 * LOGO_K];
  const small = `translate(${x0}px,${y0}px) scale(${(475 * LOGO_K) / f.w},${(327 * LOGO_K) / f.h})`;
  clock.add(
    wall,
    [{ transform: "none", clipPath: outline(f, WHOLE) }, { transform: small, clipPath: outline(f, WINDOW) }],
    T.shrink,
    T.logo - T.shrink,
    INOUT,
  );
  clock.add(wall, [{ opacity: 1 }, { opacity: 0 }], T.logo, 150, "linear", "forwards");
  clock.add(one(".op-cover"), [{ opacity: 0 }, { opacity: 1 }], T.shrink + 120, 320, "linear");
  clock.add(one(".op-panel"), [{ opacity: 0 }, { opacity: 1 }], T.logo - 20, 1, "linear");
  clock.add(
    one(".op-head"),
    [{ transform: "translateX(-90px)", opacity: 0 }, { opacity: 1, offset: 0.35 }, { transform: "none", opacity: 1 }],
    T.logo + 40,
    460,
  );
  const drawn = [{ strokeDashoffset: 1, opacity: 0 }, { opacity: 1, offset: 0.05 }, { strokeDashoffset: 0, opacity: 1 }];
  all(".op-ring").forEach((el, i) => clock.add(el, drawn, T.logo - 260 + i * 170, i ? 440 : 680, INOUT));
  all(".op-bar").forEach((el, i) =>
    clock.add(el, [{ transform: "scaleY(0)" }, { transform: "scaleY(1)" }], T.logo + 160 + i * 90, 420, BACK),
  );
  all(".op-wire").forEach((el, i) => clock.add(el, drawn, T.logo + 200 + i * 80, 340, INOUT));
  all(".op-node").forEach((el, i) =>
    clock.add(el, [{ transform: "scale(0)" }, { transform: "scale(1)" }], T.logo + 460 + i * 80, 300, BACK),
  );
  const turn = [{ transform: "rotate(-120deg) scale(0)" }, { transform: "rotate(0) scale(1)" }];
  clock.add(one(".op-star"), turn, T.logo + 330, 520, BACK);
  const flash = [{ transform: "scale(.3)", opacity: 0.9 }, { transform: "scale(1.7)", opacity: 0 }];
  clock.add(one(".op-flash"), flash, T.logo + 460, 520, undefined, "forwards");

  // The points wrote the name; the real letters take over.
  clock.add(net, [{ opacity: 1 }, { opacity: 0 }], T.logo + 330, 150, "linear");
  clock.add(word, [{ opacity: 0 }, { opacity: 1 }], T.logo + 220, 130, "linear");
  clock.add(tag, [{ opacity: 0 }, { opacity: 1 }], T.logo + 420, 320, "linear");

  // To its place on the page. Without one, it fades where it is.
  const move = (el: HTMLElement, from: string, to: string) =>
    clock.add(el, [{ transform: from }, { transform: to }], T.dock, DOCK, INOUT);
  if (brand) {
    const box = (b: Brand["logo"]) => ({ x: b.x / f.k, y: b.y / f.k, w: b.w / f.k, h: b.h / f.k });
    const text = (b: Brand["name"], size: number) => at(b.x / f.k, b.y / f.k, b.font / f.k / size);
    move(logo, middle.logo, overPicture(box(brand.logo)));
    move(word, middle.word, text(brand.name, WORD));
    move(tag, middle.tag, text(brand.line, 24));
  } else {
    move(logo, middle.logo, middle.logo);
    move(word, middle.word, middle.word);
    move(tag, middle.tag, middle.tag);
    clock.add([logo, word, tag], [{ opacity: 1 }, { opacity: 0 }], T.dock, 300, "linear", "forwards");
  }
  clock.add(one(".op-ground"), [{ opacity: 1 }, { opacity: 0 }], T.dock + 200, 380, "linear");
  clock.tick((t) => {
    if (t >= T.dock) pageIn(T.dock + 400 - t);
  });
  return T.dock + DOCK;
}
