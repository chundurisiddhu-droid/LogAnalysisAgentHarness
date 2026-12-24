// The code graph of the opening: made-up points and lines, a red path from the error to the root cause,
// and the same points as the letters of LUMINA. Everything is drawn from the time alone.

import { clamp, easeInOut, easeOut, part, type Point } from "./clock";
import type { Frame } from "./frame";

interface GNode {
  x: number;
  y: number;
  r: number;
  colour: string;
  /** Neighbours. */
  to: number[];
  /** How far from the error, 0 to about 1: the graph grows out from there. */
  far: number;
  label?: string;
  /** Its place in a letter, if it gets one. */
  letter?: Point;
}

export interface CodeGraph {
  nodes: GNode[];
  edges: [number, number][];
  /** The red path, and its length up to each of its points. */
  path: number[];
  lengths: number[];
}

/** The moments, in milliseconds. */
export interface Times {
  graph: number;
  signal: number;
  root: number;
  shrink: number;
  logo: number;
}

const COLOURS = ["#4aa0ff", "#2ab8f4", "#4aa0ff", "#8f7dff"];
const NAMES = [
  "readFrame()", "onTimeout()", "openSession()", "lampCheck()", "initSensor()",
  "writeBlock()", "pollQueue()", "parseHeader()", "startPump()",
];

/** Random numbers that are the same every time, so that everyone sees the same opening. */
export function numbers(seed: number) {
  let s = seed;
  return () => {
    s = (s + 0x6d2b79f5) | 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const distance = (a: { x: number; y: number }, b: { x: number; y: number }) => Math.hypot(a.x - b.x, a.y - b.y);

export function makeGraph(f: Frame, error: Point, root: Point): CodeGraph {
  const random = numbers(77);
  const nodes: GNode[] = [error, root].map(([x, y]) => ({ x, y, r: 8, colour: COLOURS[0], to: [], far: 0 }));
  const size = (f.w * f.h) / (1536 * 800);
  for (let i = 0; i < 9000 * size && nodes.length < 132 * size; i++) {
    const p = { x: 60 + random() * (f.w - 120), y: 50 + random() * (f.h - 100) };
    if (nodes.some((n) => distance(n, p) <= 78)) continue;
    const r = 3.5 + random() * random() * 7;
    nodes.push({ ...p, r, colour: COLOURS[Math.floor(random() * COLOURS.length)], to: [], far: 0 });
  }

  // Each point is joined to its three nearest ones.
  const edges: [number, number][] = [];
  nodes.forEach((n, i) => {
    n.far = distance(n, nodes[0]) / 1500;
    const near = nodes.map((m, j) => ({ d: distance(n, m), j })).sort((a, b) => a.d - b.d);
    for (const { d, j } of near.slice(1, 4)) {
      if (d >= 190 || n.to.includes(j)) continue;
      edges.push([i, j]);
      n.to.push(j);
      nodes[j].to.push(i);
    }
  });

  const path = way(nodes);
  const lengths = [0];
  for (let i = 1; i < path.length; i++) lengths.push(lengths[i - 1] + distance(nodes[path[i]], nodes[path[i - 1]]));

  const free = nodes.filter((n, i) => !path.includes(i) && n.x < f.w - 220);
  NAMES.forEach((name, k) => {
    const n = free[Math.floor(((k + 0.5) * free.length) / NAMES.length)];
    if (n) n.label = name;
  });
  return { nodes, edges, path, lengths };
}

/** The shortest way from point 0 to point 1 that stays near the straight line between them. */
function way(nodes: GNode[]): number[] {
  const [a, b] = nodes;
  const off = (n: GNode) => Math.abs((b.x - a.x) * (a.y - n.y) - (a.x - n.x) * (b.y - a.y)) / distance(a, b);
  const cost = nodes.map((_, i) => (i ? Infinity : 0));
  const before = nodes.map(() => -1);
  const open = new Set(nodes.keys());
  while (open.size) {
    const i = [...open].reduce((x, y) => (cost[y] < cost[x] ? y : x));
    open.delete(i);
    for (const j of nodes[i].to) {
      const c = cost[i] + distance(nodes[i], nodes[j]) * (1 + off(nodes[j]) / 130);
      if (c < cost[j]) {
        cost[j] = c;
        before[j] = i;
      }
    }
  }
  if (before[1] < 0) return [0, 1]; // never seen: the two are in separate parts of the graph
  const path = [1];
  while (path[0] !== 0) path.unshift(before[path[0]]);
  return path;
}

/** The point at part u of the red path, and the number of the piece it is on. */
function along(g: CodeGraph, u: number): { p: Point; piece: number } {
  const d = clamp(u) * g.lengths[g.lengths.length - 1];
  let i = 1;
  while (i < g.lengths.length - 1 && g.lengths[i] < d) i++;
  const [a, b] = [g.nodes[g.path[i - 1]], g.nodes[g.path[i]]];
  const f = clamp((d - g.lengths[i - 1]) / (g.lengths[i] - g.lengths[i - 1] || 1));
  return { p: [a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f], piece: i };
}

/** A softer line along the path for the magnifier, which would shake if it took every corner. */
export function follow(g: CodeGraph, u: number): Point {
  const w = Math.min(0.12, u, 1 - u);
  const sum: Point = [0, 0];
  for (let k = -4; k <= 4; k++) {
    const { p } = along(g, u + (w * k) / 4);
    sum[0] += p[0] / 9;
    sum[1] += p[1] / 9;
  }
  return sum;
}

interface Stroke {
  char: string;
  line: Point[];
  points: Point[];
  nodes: number[];
}

export interface Letters {
  strokes: Stroke[];
  thick: number;
  top: number;
  base: number;
}

/** The letters of LUMINA as lines through the middle of the letters of the real font. */
export function makeLetters(c: CanvasRenderingContext2D, size: number, x: number, y: number): Letters {
  c.font = `700 ${size}px "IBM Plex Sans"`;
  const cap = 0.698 * size;
  const base = y + 0.875 * size; // the font's baseline in a line as high as the letters
  const thick = 0.152 * size;
  const top = base - cap + thick / 2;
  const low = base - thick / 2;
  const e = thick / 2;
  const strokes: Stroke[] = [];
  for (const char of "LUMINA") {
    const m = c.measureText(char);
    const l = x - m.actualBoundingBoxLeft + e;
    const r = x + m.actualBoundingBoxRight - e;
    const mid = (l + r) / 2;
    for (const line of shape(char, { l, r, mid, top, low, cap, e })) {
      strokes.push({ char, line, points: spread(line, size * 0.19), nodes: [] });
    }
    x += m.width + 0.02 * size;
  }
  return { strokes, thick, top: base - cap, base };
}

function shape(
  char: string,
  { l, r, mid, top, low, cap, e }: Record<"l" | "r" | "mid" | "top" | "low" | "cap" | "e", number>,
): Point[][] {
  switch (char) {
    case "L":
      return [[[l, top - e], [l, low], [r + e, low]]];
    case "U": {
      const R = (r - l) / 2;
      const bow = Array.from({ length: 9 }, (_, k): Point => {
        const a = (Math.PI * k) / 8;
        return [mid - R * Math.cos(a), low - R + R * Math.sin(a)];
      });
      return [[[l, top - e], ...bow, [r, top - e]]];
    }
    case "M":
      return [[[l, low + e], [l, top], [mid, top + cap * 0.5], [r, top], [r, low + e]]];
    case "I":
      return [[[mid, top], [mid, low]], [[l - e, top], [r + e, top]], [[l - e, low], [r + e, low]]];
    case "N":
      return [[[l, low + e], [l, top], [r, low], [r, top - e]]];
    default: // A
      return [
        [[l, low + e], [mid, top], [r, low + e]],
        [[l + (mid - l) * 0.36, low - cap * 0.2], [r - (r - mid) * 0.36, low - cap * 0.2]],
      ];
  }
}

/** Points along a line, about one every ``step``, with all its corners. */
function spread(line: Point[], step: number): Point[] {
  const out: Point[] = [];
  for (let i = 1; i < line.length; i++) {
    const [a, b] = [line[i - 1], line[i]];
    const n = Math.max(1, Math.round(Math.hypot(b[0] - a[0], b[1] - a[1]) / step));
    for (let k = 0; k < n; k++) out.push([a[0] + ((b[0] - a[0]) * k) / n, a[1] + ((b[1] - a[1]) * k) / n]);
  }
  return [...out, line[line.length - 1]];
}

/** Gives every point of a letter the nearest free node. The red path becomes the I. */
export function giveLetters(g: CodeGraph, letters: Letters) {
  const red = new Set(g.path);
  const blue = new Set([...g.nodes.keys()].filter((i) => !red.has(i)));
  const isI = (s: Stroke) => (s.char === "I" ? 0 : 1);
  for (const s of [...letters.strokes].sort((a, b) => isI(a) - isI(b))) {
    s.nodes = s.points.flatMap((p) => {
      const from = (s.char === "I" && red.size) || !blue.size ? red : blue;
      if (!from.size) return [];
      const d = (i: number) => Math.hypot(g.nodes[i].x - p[0], (g.nodes[i].y - p[1]) * 0.8);
      const best = [...from].reduce((a, b) => (d(b) < d(a) ? b : a));
      from.delete(best);
      g.nodes[best].letter = p;
      return [best];
    });
  }
}

const mix = (a: string, b: string, u: number) =>
  "#" +
  [1, 3, 5]
    .map((i) => Math.round(parseInt(a.slice(i, i + 2), 16) * (1 - u) + parseInt(b.slice(i, i + 2), 16) * u))
    .map((v) => v.toString(16).padStart(2, "0"))
    .join("");

/** Draws the graph at the time t: light on the dark wall first, then as letters on the light page.
 * It is drawn twice, whole and larger inside the magnifier (``inLens``). */
export function drawGraph(
  c: CanvasRenderingContext2D,
  g: CodeGraph,
  letters: Letters,
  f: Frame,
  t: number,
  T: Times,
  signal: number,
  view: { zoom: number; x: number; y: number },
  inLens = false,
) {
  c.setTransform(1, 0, 0, 1, 0, 0);
  c.clearRect(0, 0, c.canvas.width, c.canvas.height);
  if (t < T.graph) return;
  c.setTransform(view.zoom, 0, 0, view.zoom, view.x, view.y);
  c.lineCap = c.lineJoin = "round";

  const { nodes, edges, path, lengths } = g;
  const end = path[path.length - 1];
  const gone = part(t, T.shrink, T.shrink + 240); // the graph, once its points leave for the letters
  const day = part(t, T.shrink + 200, T.logo - 80); // from the dark wall to the light page
  const calm = 1 - 0.5 * part(t, T.signal + 300, T.root) * (1 - gone); // the rest steps back from the path
  const red = mix("#ff5a6b", "#d1001f", day);
  const grown = (n: GNode) => {
    const start = T.graph + 160 + n.far * 620;
    return easeOut(part(t, start, start + 360));
  };
  const P = nodes.map((n): Point => {
    if (!n.letter) return [n.x, n.y];
    const wait = (n.letter[0] / f.w) * 160;
    const u = easeInOut(part(t, T.shrink + 40 + wait, T.logo - 160 + wait));
    return [n.x + (n.letter[0] - n.x) * u, n.y + (n.letter[1] - n.y) * u];
  });

  if (gone < 1) {
    c.lineWidth = 1.6;
    c.strokeStyle = "#5f8fd0";
    for (const [i, j] of edges) {
      const u = Math.min(grown(nodes[i]), grown(nodes[j]));
      if (u <= 0) continue;
      const [a, b] = nodes[i].far < nodes[j].far ? [P[i], P[j]] : [P[j], P[i]];
      c.globalAlpha = u * (1 - gone) * calm * 0.75;
      c.beginPath();
      c.moveTo(...a);
      c.lineTo(a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u);
      c.stroke();
    }
    if (signal > 0) {
      const { p, piece } = along(g, signal);
      c.globalAlpha = 1 - gone;
      c.strokeStyle = red;
      c.lineWidth = 5;
      c.beginPath();
      c.moveTo(...P[path[0]]);
      for (let k = 1; k < piece; k++) c.lineTo(...P[path[k]]);
      c.lineTo(...(gone > 0 ? P[path[piece]] : p));
      c.stroke();
    }
  }

  // The letters: thin lines between the points, which then grow as thick as the font.
  const seen = part(t, T.logo - 120, T.logo + 40);
  const fat = easeInOut(part(t, T.logo + 20, T.logo + 330));
  if (seen > 0 && !inLens) {
    c.save();
    c.lineCap = "butt";
    c.lineJoin = "miter";
    if (fat > 0) {
      c.beginPath(); // the letters of the font end flat
      c.rect(0, letters.top, f.w, letters.base - letters.top);
      c.clip();
    }
    c.globalAlpha = seen;
    c.lineWidth = letters.thick * (0.06 + 0.94 * fat);
    for (const s of letters.strokes) {
      c.strokeStyle = s.char === "I" && fat < 1 ? "#d1001f" : fat > 0.55 ? "#1a1a1a" : "#0c307f";
      c.beginPath();
      (fat > 0 ? s.line : s.nodes.map((i) => P[i])).forEach((p, k) => (k ? c.lineTo(...p) : c.moveTo(...p)));
      c.stroke();
    }
    c.restore();
  }

  nodes.forEach((n, i) => {
    const first = i === path[0];
    const u = first ? easeOut(part(t, T.graph + 180, T.graph + 330)) : grown(n);
    const alpha = n.letter ? 1 - fat : 1 - gone;
    if (u <= 0 || alpha <= 0) return;
    const step = path.indexOf(i);
    const lit = first || (step > 0 && signal > 0 && signal * lengths[lengths.length - 1] >= lengths[step] - 1);
    const r = lit ? Math.max(n.r, first || i === end ? 10 : 7) : n.r;
    c.globalAlpha = Math.min(1, u) * alpha * (lit ? 1 : calm);
    c.fillStyle = lit ? red : mix(n.colour, "#1577f7", day);
    c.beginPath();
    c.arc(...P[i], (r + (3.6 - r) * day) * u, 0, 7);
    c.fill();
  });

  c.textBaseline = "middle";
  c.font = '400 14px "IBM Plex Mono"';
  c.fillStyle = "#a9c6ea";
  for (const n of nodes) {
    if (!n.label) continue;
    const start = T.graph + 300 + n.far * 620;
    c.globalAlpha = part(t, start, start + 300) * (1 - gone) * calm;
    c.fillText(n.label, n.x + n.r + 8, n.y);
  }

  const ring = part(t, T.root, T.root + 420);
  if (ring > 0 && ring < 1) {
    c.globalAlpha = 1 - ring;
    c.strokeStyle = red;
    c.lineWidth = 3;
    c.beginPath();
    c.arc(nodes[end].x, nodes[end].y, 10 + 36 * easeOut(ring), 0, 7);
    c.stroke();
  }
  if (!inLens) {
    const [from, to] = [nodes[path[0]], nodes[end]];
    tag(c, "ERROR", from.x - 40, from.y + 42, part(t, T.signal + 260, T.signal + 400) * (1 - gone));
    tag(c, "Root cause", to.x + 168, to.y, part(t, T.root - 20, T.root + 110) * (1 - gone));
  }
  c.globalAlpha = 1;
}

function tag(c: CanvasRenderingContext2D, text: string, x: number, y: number, alpha: number) {
  if (alpha <= 0) return;
  c.globalAlpha = alpha;
  c.font = '600 19px "IBM Plex Mono"';
  c.fillStyle = "#d1001f";
  c.beginPath();
  c.roundRect(x, y - 17, c.measureText(text).width + 22, 34, 3);
  c.fill();
  c.fillStyle = "#fff";
  c.fillText(text, x + 11, y + 1);
}
