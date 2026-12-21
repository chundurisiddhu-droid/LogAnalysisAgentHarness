import big from "../assets/lumina-logo-256.png";
import small from "../assets/lumina-logo-96.png";

/** The LUMINA logo (Siddhu's, 21 Dec 2026). The name "LUMINA" goes next to it as text. */
export function Logo({ size = 28 }: { size?: number }) {
  return (
    <img
      className="logo"
      src={size > 48 ? big : small}
      width={size}
      height={size}
      alt=""
      aria-hidden="true"
      draggable={false}
    />
  );
}
