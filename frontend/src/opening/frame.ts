// Sizes and places. An opening is drawn on a sheet of about 1536 x 800 that is scaled to the window; in a
// window of another shape the sheet gets wider or higher, so that it always covers everything.

import type { Point } from "./clock";
import { LOGO_H, LOGO_W } from "./LogoDrawing";

export interface Frame {
  w: number;
  h: number;
  /** Pixels of the window per unit of the sheet. */
  k: number;
}

export function frameOf(width: number, height: number): Frame {
  const k = Math.max(0.05, Math.min(width / 1536, height / 800));
  return { w: width / k, h: height / k, k };
}

export const LOGO_K = 0.6; // the size of the logo in the middle
export const WORD = 220; // the name is drawn this big, and scaled
export const WORD_K = 104 / WORD;
export const LENS_K = 72 / 150; // the magnifier, once it is part of the logo
export const ROW = 34; // the height of a log line

/** Where things are in the middle of the sheet. */
export function places(f: Frame) {
  const x = (f.w - LOGO_W * LOGO_K) / 2;
  const y = f.h / 2 - 322;
  const hit = Math.round(f.h * 0.46);
  return {
    logo: [x, y] as Point,
    wordY: f.h / 2 + 120,
    tagY: f.h / 2 + 240,
    /** The middle of the magnifier in the logo. */
    lens: [x + 398 * LOGO_K, y + 497 * LOGO_K] as Point,
    /** The word ERROR in the line that matters, and where the root cause is. */
    error: [262, hit] as Point,
    root: [f.w - 396, f.h * 0.335] as Point,
  };
}

export const at = (x: number, y: number, k: number) => `translate(${x}px,${y}px) scale(${k})`;

/** Puts the drawing of the logo exactly over a picture of it (a square with the logo in the middle). */
export const overPicture = (r: { x: number; y: number; w: number; h: number }) => {
  const k = r.w / LOGO_W;
  return at(r.x, r.y + (r.h - LOGO_H * k) / 2, k);
};
