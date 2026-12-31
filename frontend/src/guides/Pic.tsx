import { useState, type ReactNode } from "react";
import { Dialog } from "../components/Dialog";
import sizes from "./pictures.json";

export type Picture = keyof typeof sizes;

const FILES = import.meta.glob<string>("../assets/guides/*.webp", { eager: true, query: "?url", import: "default" });

/** A picture of LUMINA. ``marks`` says what the numbers in it are, in their order. */
export function Pic({
  name,
  alt,
  marks = [],
  children,
}: {
  name: Picture;
  alt: string;
  marks?: ReactNode[];
  /** What stands under it. */
  children?: ReactNode;
}) {
  const [large, setLarge] = useState(false);
  const [width, height] = sizes[name];
  const image = <img src={FILES[`../assets/guides/${name}.webp`]} alt={alt} width={width} height={height} loading="lazy" />;
  return (
    <figure className={width < 700 ? "gd-pic small" : "gd-pic"}>
      <button type="button" aria-label={`Make this picture larger: ${alt}`} onClick={() => setLarge(true)}>
        {image}
      </button>
      <figcaption>
        {children && <p>{children}</p>}
        {marks.length > 0 && (
          <ol className="gd-marks">
            {marks.map((m, i) => (
              <li key={i}>{m}</li>
            ))}
          </ol>
        )}
      </figcaption>
      {large && (
        <Dialog title={alt} className="gd-large" onClose={() => setLarge(false)}>
          <div className="gd-large-i">{image}</div>
          <div className="dlg-actions">
            <button type="button" className="btn" onClick={() => setLarge(false)}>
              Close
            </button>
          </div>
        </Dialog>
      )}
    </figure>
  );
}
