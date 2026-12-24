// Moves the parts of Stage.tsx, one picture at a time, from what Flow says. It keeps no time of its
// own for the steps: an hour of indexing looks like a second of it, only longer.

import { shorten } from "../format";
import { numbers } from "../opening/codeGraph";
import { clamp, easeInOut, part } from "../opening/clock";
import type { Flow } from "./flow";
import { WAITING } from "./Stage";

const LONG_BYTES = 200 * 1024 ** 2; // the files come in more slowly when there is time to look
const NAMED = 15; // rows that show a file's name; the ones below are log lines
const ROW = 41;
const FLY_MS = 620;

const ease = (u: number) => 1 - (1 - clamp(u)) ** 3;
const inOut = (u: number) => easeInOut(clamp(u));
const random = (k: number) => numbers(k * 7919 + 13)();
const place = (el: Element, x: number, y: number, scale = 1, turn = 0) =>
  el.setAttribute("transform", `translate(${x} ${y})${turn ? ` rotate(${turn})` : ""} scale(${scale})`);

/** A dashed line that is drawn as far as u. */
function draw(path: SVGElement, u: number) {
  path.style.strokeDasharray = "1 1";
  path.style.strokeDashoffset = String(1 - u);
}

/** A value that follows another one instead of jumping there. ``ms``: about how long it takes. */
class Smooth {
  constructor(public value: number) {}
  to(goal: number, dt: number, ms: number): number {
    return (this.value += (goal - this.value) * Math.min(1, dt / ms));
  }
}

interface Move {
  at: number;
  own: boolean;
  slot: number;
}

export class Scene {
  private time = 0;
  private readonly el: Record<string, SVGElement[]> = {};
  private readonly net: HTMLCanvasElement;
  private readonly names: string[];
  private readonly logs: boolean;
  private readonly long: boolean;

  private landed = 0; // files that are in the window
  private loading = true; // the files are still coming
  private readonly scroll: Smooth;
  private readonly magnifier: Smooth;
  private readonly glass: Smooth;
  private readonly magAt = [new Smooth(398), new Smooth(497)];
  private readonly waits: Smooth;

  private queue: Flow["queue"] = null;
  private seen: Flow["queue"] = null; // the last one: it stays until its last move has ended
  private seenUntil = -1;
  private moves: Move[] = [];

  private size = [0, 0];
  private near: number[][] = [];
  private readonly points;

  constructor(
    host: HTMLElement,
    private readonly flow: Flow,
    papers: string[],
    /** Less motion: only what the steps change is shown. */
    private readonly still = false,
  ) {
    const { start, input_bytes } = flow.status;
    this.logs = Boolean(start?.logs);
    this.names = this.logs ? (start?.files ?? []) : papers;
    this.long = input_bytes > LONG_BYTES;
    this.net = host.querySelector("canvas")!;
    for (const el of host.querySelectorAll<SVGElement>("svg [class]")) (this.el[el.getAttribute("class")!] ??= []).push(el);
    const later = flow.at > 1; // someone came when it was on its way
    this.scroll = new Smooth(later && this.logs ? 60 : 0);
    this.magnifier = new Smooth(later && !flow.waiting ? 1 : 0);
    this.glass = new Smooth(flow.step === "index" && !flow.waiting ? 1 : 0);
    this.waits = new Smooth(flow.waiting ? 1 : 0);
    const r = numbers(5);
    const colours = ["#9db8d8", "#8cc6e6", "#b9b3ea"];
    this.points = Array.from({ length: 120 }, () => ({
      x: r(),
      y: r(),
      r: 1.6 + r() * r() * 4,
      phase: r() * 6.3,
      colour: colours[Math.floor(r() * 3)],
    }));
  }

  private one(name: string): SVGElement {
    return this.el[name][0];
  }

  /** The next picture, ``dt`` milliseconds later. */
  draw(dt: number) {
    if (!this.still) this.time += dt;
    this.space();
    this.window(dt);
    this.drawQueue(dt);
    this.glassMoves(dt);
    this.graph();
    this.agent();
    this.star();
    const small = 1 - this.waits.value * 0.27;
    const sway = this.flow.ready ? 0 : Math.sin(this.time / 1300) * 5;
    place(this.one("all"), (741 * (1 - small)) / 2, sway - this.waits.value * 12, small);
    this.drawNet();
  }

  /** The ring closes as the whole start goes on. */
  private space() {
    const made = this.flow.part("space");
    this.one("plan").style.opacity = String(ease(made * 1.6) * 0.9);
    for (const p of this.el.track) draw(p, inOut(made));
    this.el.ring.forEach((p, i) => {
      const u = i ? part(this.flow.all, 0.78, 1) : part(this.flow.all, 0, 0.78);
      p.style.strokeDasharray = `${u} 2`;
      p.style.opacity = u > 0.002 ? "1" : "0";
    });
  }

  /** One row of the log window: a file's name, or a line of a log. */
  private row(g: SVGElement, k: number, y: number, lit: boolean) {
    const name = k < NAMED ? this.names[k] : undefined;
    const hide = y < 200 || y > 560 || k < 0 || (this.loading && (k >= this.landed || name === undefined));
    g.style.display = hide || (!this.logs && name === undefined) ? "none" : "";
    if (g.style.display) return;
    g.setAttribute("transform", `rotate(${3.2 - ((y - 273) / 163) * 2.8} 76 ${y})`);
    const [text, ...bars] = [...g.children] as SVGElement[];
    text.style.display = name === undefined ? "none" : "";
    for (const b of bars) b.style.display = name === undefined ? "" : "none";
    if (name !== undefined) {
      const short = shorten(name, 25);
      if (text.textContent !== short) text.textContent = short;
      text.setAttribute("y", String(y));
      text.setAttribute("fill", lit ? "#bfe9ff" : "#7fb0dd");
      return;
    }
    const colour = random(k) > 0.9 ? "#ff6272" : random(k + 5000) > 0.86 ? "#ffd27a" : "#4fc3f7";
    bars[0].setAttribute("fill", lit ? "#3f74b8" : "#1d427a");
    bars[1].setAttribute("fill", lit ? colour : "#24508c");
    bars[2].setAttribute("fill", lit ? colour : "#24508c");
    bars[2].setAttribute("width", String(50 + random(k + 900) * 170));
    for (const b of bars) b.setAttribute("y", String(y - 12));
  }

  /** The files fly into the window and scroll by while they are read. */
  private window(dt: number) {
    const f = this.flow;
    const adding = this.logs ? "logs" : "ticket";
    const reading = f.step === "index" && !f.waiting && !f.stopped;
    const since = f.since(adding);
    const gap = this.long ? 430 : 165;
    const n = this.names.length;
    this.loading = f.step === adding || f.step === "space";
    this.one("panel").style.opacity = String(ease(f.part(adding) * 5));

    if (since >= 0) this.landed = Math.max(this.landed, since > 1e5 ? 1e6 : Math.floor((since - FLY_MS * 0.8) / gap) + 1);
    if (this.loading) this.scroll.to(Math.max(0, Math.min(this.landed, n) - 6.2), dt, 160);
    else if (reading && this.logs) this.scroll.value += (dt / 1000) * (this.long ? 3.4 : 6.5);
    else if (!this.logs) this.scroll.to(0, dt, 160);

    const scanY = 362 + Math.sin(this.time / 900) * 22;
    const dark = this.loading || f.waiting || (f.stopped && f.step === "index");
    const litTo = reading ? scanY : dark ? -1 : 999;
    const blink = f.waiting ? Math.floor(this.time / 260) % 11 : -1;
    const first = Math.floor(this.scroll.value) - 1;
    const yOf = (k: number) => 262 + (k - this.scroll.value) * ROW;
    const rows = [...this.one("rows").children] as SVGElement[];
    rows.forEach((g, i) => {
      const [k, y] = [first + i, yOf(first + i)];
      this.row(g, k, y, !this.logs || y < litTo || (this.loading && k === this.landed - 1) || i === blink);
    });
    const scan = this.one("scan");
    scan.style.opacity = reading ? "0.2" : "0";
    scan.setAttribute("y", String(scanY - 30));

    this.el.file.forEach((g, i) => {
      const round = gap * this.el.file.length;
      const k = Math.floor((since - i * gap) / round) * this.el.file.length + i;
      const u = (since - k * gap) / FLY_MS;
      // All names have come, and LUMINA still unpacks: they come again.
      const more = k < n || (this.logs && n > 0 && f.going);
      const flies = f.step === adding && !f.stopped && since >= 0 && k >= 0 && u >= 0 && u < 1 && more;
      g.style.display = flies ? "" : "none";
      if (!flies) return;
      const name = shorten(this.names[k % n], 30);
      const e = inOut(u);
      const from = 60 + random(k + 3) * 560;
      if (g.children[2].textContent !== name) {
        g.children[2].textContent = name;
        g.children[0].setAttribute("width", String(Math.max(150, name.length * 10.9 + 70)));
      }
      place(g, -640 + 790 * e, from + (330 - from) * e - Math.sin(e * Math.PI) * 60, 1.45 - 0.95 * e, (random(k) - 0.5) * 26 * (1 - e));
      g.style.opacity = String(Math.min(1, u * 6, (1 - u) * 5));
    });

    if (this.glass.value > 0.02) {
      const g = this.one("rows2");
      const [x, y] = this.magAt;
      g.setAttribute("transform", `scale(1.55) translate(${-x.value} ${-y.value})`);
      ([...g.children] as SVGElement[]).forEach((r, i) => this.row(r, first + i, yOf(first + i), true));
    }
  }

  /** The magnifier goes over the lines while LUMINA indexes them; else it lies in its place. */
  private glassMoves(dt: number) {
    const f = this.flow;
    const reading = f.step === "index" && !f.waiting && !f.stopped;
    const there = this.logs ? f.since("index") >= 0 && !f.waiting : f.part("agent") > 0.3;
    const u = this.magnifier.to(there ? 1 : 0, dt, 220);
    const goal = reading
      ? [235 + Math.sin(this.time / 1000) * 120, 365 + Math.sin(this.time / 640) * 34]
      : [398, 497];
    const [x, y] = this.magAt.map((m, i) => m.to(goal[i], dt, 260));
    const mag = this.one("mag");
    place(mag, x + (1 - u) * 330, y + (1 - u) * 260);
    mag.style.opacity = String(u);
    const glass = this.glass.to(reading ? 1 : 0, dt, 200);
    this.one("lens").style.opacity = String(glass);
    this.one("bars").style.opacity = String(1 - glass);
  }

  private graph() {
    const u = this.flow.part("graph") || (this.flow.keys.includes("graph") ? 0 : this.flow.part("agent"));
    this.el.wire.forEach((p, i) => {
      draw(p, ease(part(u, 0.35 + i * 0.12, 0.8 + i * 0.1)));
      p.style.opacity = u > 0.35 ? "1" : "0";
    });
    this.el.node.forEach((c, i) => {
      const beat = this.flow.step === "graph" ? 1 + 0.25 * Math.sin(this.time / 120 + i) : 1;
      c.style.transform = `scale(${ease(part(u, 0.25 + i * 0.12, 0.55 + i * 0.12)) * beat})`;
    });
  }

  /** The head fills up as its parts arrive. */
  private agent() {
    const u = this.flow.part("agent");
    for (const p of this.el.line) {
      draw(p, inOut(part(u, 0, 0.4)));
      p.style.opacity = u > 0 ? "1" : "0";
    }
    this.one("fill").setAttribute("y", String(676 - 390 * inOut(part(u, 0.18, 0.95))));
    const wide = this.size[0] > this.size[1] * 1.6;
    this.el.part.forEach((g, i) => {
      const t = (this.flow.since("agent") - 100 - i * 260) / 760;
      const comes = this.flow.step === "agent" && t > 0 && t < 1;
      g.style.display = comes ? "" : "none";
      if (!comes) return;
      const angle = [-2.6, -1.2, 2.5, -1.9, 1.75, -2.2][i % 6];
      const e = inOut(t);
      const far = 560 * (1 - e);
      place(g, 555 + Math.cos(angle) * far * (wide ? 1.9 : 1.05), 450 + Math.sin(angle) * far * (wide ? 0.62 : 0.8), 1.4 - 0.95 * e);
      g.style.opacity = String(Math.min(1, t * 5, (1 - t) * 4));
    });
  }

  private star() {
    const t = this.flow.ready ? this.flow.after / 520 : 0;
    const size = t <= 0 ? 0 : Math.max(0, 1 + Math.exp(-t * 4) * Math.sin(t * 9) * 0.5 - Math.exp(-t * 7));
    const turn = (1 - Math.min(1, t)) * -90;
    this.one("star").setAttribute("transform", `translate(585 155) scale(${size}) rotate(${turn}) translate(-585 -155)`);
    const flash = this.one("flash");
    flash.style.opacity = t > 0 && t < 1 ? String(1 - t) : "0";
    flash.setAttribute("r", String(40 + 170 * ease(t)));
  }

  /** All places are taken: the ones at work move, the waiting ones move up, a light goes round. */
  private drawQueue(dt: number) {
    const now = this.time;
    const { queue: was } = this;
    const q = this.flow.queue;
    const drawn = Math.min(this.el.place.length, (q ?? this.seen)?.places ?? 1);
    const go = (own: boolean) => this.moves.push({ at: now, own, slot: (this.moves.length * 3 + 1) % drawn });
    if (was && !this.still) {
      for (let i = q ? q.before : was.before; i < was.before; i++) go(false);
      if (!q && !this.flow.stopped) go(true);
    }
    this.queue = q;
    if (q) [this.seen, this.seenUntil] = [q, this.still ? 0 : now + 1150];

    const u = this.waits.to(q || now < this.seenUntil ? 1 : 0, dt, 200);
    const box = this.one("queue");
    box.style.opacity = String(u);
    box.style.display = u < 0.01 ? "none" : "";
    const round = (now / 2600) % 1;
    this.el.light.forEach((p, i) => {
      const t = i ? part(round, 0.72, 1) : part(round, 0, 0.76);
      const length = i ? 0.42 : 0.16;
      p.style.strokeDasharray = `${length} 3`;
      p.style.strokeDashoffset = String(length - t * (1 + length));
      p.style.opacity = t > 0 && t < 1 ? String(u * 0.85) : "0";
    });
    if (!this.seen || u < 0.01) return;

    const placeX = (i: number) => 356 + i * 62;
    const waitX = (i: number) => 268 - i * 58;
    const y = 737;
    place(box, (this.el.place.length - drawn) * 31, 0); // few places: in the middle too
    const move = this.moves.at(-1);
    const t = move ? inOut((now - move.at) / 850) : 1;
    const running = this.one("running");
    running.textContent = `${this.seen.places} running`;
    running.setAttribute("x", String((placeX(0) + placeX(drawn - 1)) / 2));
    this.el.place.forEach((g, i) => {
      g.style.display = i < drawn ? "" : "none";
      const changes = move?.slot === i;
      place(g, placeX(i), y, changes && t > 0.85 ? 1 + (1 - t) * 0.9 : 1);
      const works = changes && t < 1 ? Math.max(0, 1 - t * 2) : 1;
      [...g.children[1].children].forEach((bar, b) => {
        const h = 1.4 * works * (9 + 11 * (0.5 + 0.5 * Math.sin(now / 210 + i * 1.7 + b * 1.3)));
        bar.setAttribute("height", String(h));
        bar.setAttribute("y", String(14 - h));
      });
    });
    const label = this.one("own");
    label.style.opacity = q || (move?.own && t < 1) ? "1" : "0";
    const last = q ? Math.min(WAITING - 1, q.before) : -1;
    this.el.token.forEach((g, i) => {
      const moving = i === WAITING;
      const hidden = moving ? !move || t >= 1 : i > last;
      g.style.display = hidden ? "none" : "";
      if (hidden) return;
      const own = moving ? move!.own : i === last;
      const x = moving
        ? waitX(0) + (placeX(move!.slot) - waitX(0)) * t
        : t < 1
          ? waitX(i + 1) + (waitX(i) - waitX(i + 1)) * t
          : waitX(i);
      place(g, x, y + (moving ? Math.sin(t * Math.PI) * 56 : own ? Math.sin(now / 380) * 4 : 0));
      g.children[0].setAttribute("fill", own ? "#d1001f" : "#fff");
      g.children[0].setAttribute("stroke", own ? "#d1001f" : "#b4c0cf");
      g.children[1].setAttribute("stroke", own ? "#fff" : "#7b8796");
      if (own) label.setAttribute("x", String(x));
    });
  }

  /** The size of the stage in the window. Only told, so that no picture has to measure it. */
  resize(w: number, h: number) {
    const dots = Math.min(2, window.devicePixelRatio || 1);
    this.size = [w, h];
    this.net.width = Math.round(w * dots);
    this.net.height = Math.round(h * dots);
    this.net.getContext("2d")?.setTransform(dots, 0, 0, dots, 0, 0);
    // Each point is joined to its three nearest ones.
    this.near = this.points.map((a, i) =>
      this.points
        .map((b, j) => ({ j, far: j === i ? Infinity : Math.hypot((a.x - b.x) * w, (a.y - b.y) * h) }))
        .sort((p, q) => p.far - q.far)
        .slice(0, 3)
        .map((e) => e.j),
    );
  }

  /** The points behind the logo, which the code graph joins. */
  private drawNet() {
    const [w, h] = this.size;
    const pen = w ? this.net.getContext("2d") : null;
    if (!pen) return;
    const t = this.time;
    const joined = this.flow.part("graph") || (this.flow.keys.includes("graph") ? 0 : this.flow.part("agent"));
    const busy = this.flow.step === "graph" || this.flow.step === "agent";
    const at = this.points.map((p) => [p.x * w + Math.sin(t / 3000 + p.phase) * 9, p.y * h + Math.cos(t / 3600 + p.phase) * 9]);
    pen.clearRect(0, 0, w, h);
    pen.lineWidth = 1.4;
    const dot = (x: number, y: number, r: number, colour: string) => {
      pen.fillStyle = colour;
      pen.beginPath();
      pen.arc(x, y, r, 0, 7);
      pen.fill();
    };
    at.forEach(([x, y], i) => {
      const u = clamp(joined * 2 - Math.hypot(x - w / 2, y - h / 2) / (w / 2));
      for (const j of u > 0 ? this.near[i] : []) {
        const [dx, dy] = [at[j][0] - x, at[j][1] - y];
        pen.globalAlpha = u * 0.55;
        pen.strokeStyle = "#c3d0e0";
        pen.beginPath();
        pen.moveTo(x, y);
        pen.lineTo(x + dx * u, y + dy * u);
        pen.stroke();
        if (!busy || u < 1 || i % 3) continue;
        const run = 1 - ((t / 900 + i * 0.37) % 1);
        pen.globalAlpha = 0.7;
        dot(x + dx * run, y + dy * run, 2.6, "#1484f8");
      }
      pen.globalAlpha = 0.3 + 0.35 * u;
      dot(x, y, this.points[i].r * (1 + 0.5 * u), this.points[i].colour);
    });
    pen.globalAlpha = 1;
  }
}
