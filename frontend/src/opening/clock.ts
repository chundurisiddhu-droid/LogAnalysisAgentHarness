// One clock for a whole opening. Every part is put on it once; then a single number, the time, says
// how everything looks. So it can be built again in the middle when the window changes its size.

export const OUT = "cubic-bezier(.16,1,.3,1)";
export const INOUT = "cubic-bezier(.7,0,.2,1)";
export const BACK = "cubic-bezier(.3,1.7,.5,1)";

export const clamp = (v: number) => Math.max(0, Math.min(1, v));
/** How far t is on its way from a to b, from 0 to 1. */
export const part = (t: number, a: number, b: number) => clamp((t - a) / (b - a));
export const easeInOut = (u: number) => (u < 0.5 ? 4 * u ** 3 : 1 - (-2 * u + 2) ** 3 / 2);
export const easeOut = (u: number) => 1 - (1 - u) ** 4;
export const easeSine = (u: number) => 0.5 - Math.cos(Math.PI * u) / 2;

export type Point = [number, number];

export class Clock {
  time = 0;
  private parts: Animation[] = [];
  private ticks: ((t: number) => void)[] = [];
  private frame = 0;

  /** Puts an animation on the clock. A second one for the same property needs the fill "forwards". */
  add(
    on: Element | Element[],
    frames: Keyframe[],
    start: number,
    duration: number,
    easing = OUT,
    fill: FillMode = "both",
  ) {
    for (const el of Array.isArray(on) ? on : [on]) {
      const a = el.animate(frames, { delay: start, duration, easing, fill });
      a.pause();
      this.parts.push(a);
    }
  }

  tick(f: (t: number) => void) {
    this.ticks.push(f);
  }

  seek(t: number) {
    this.time = t;
    for (const a of this.parts) a.currentTime = t;
    for (const f of this.ticks) f(t);
  }

  /** Runs on from the current time. A tab in the background waits: it gets no frames. */
  play(end: number, done: () => void, failed: (e: unknown) => void) {
    let last = performance.now();
    const step = (now: number) => {
      try {
        // A slow frame makes it longer, it doesn't make it jump.
        this.seek(Math.min(end, this.time + Math.max(0, Math.min(50, now - last))));
        last = now;
        if (this.time >= end) return done();
        this.frame = requestAnimationFrame(step);
      } catch (e) {
        failed(e);
      }
    };
    this.frame = requestAnimationFrame(step);
  }

  /** Stops it and takes every effect away. */
  clear() {
    cancelAnimationFrame(this.frame);
    for (const a of this.parts) a.cancel();
    this.parts = [];
    this.ticks = [];
  }
}
