// The LUMINA logo (docs/brand/lumina-logo.png) drawn again as shapes, so that its parts can move.
// The opening moves them, and the start screen of an investigation builds the logo from them
// (starting/Stage.tsx). Everywhere else LUMINA shows the picture itself: components/Logo.tsx.

export const LOGO_W = 741;
export const LOGO_H = 679;

/** y, slope, time, level, length of the bar, colour of the text, colour of the bar */
const ROWS: [number, number, string, string, number, string, string][] = [
  [273, 3.2, "10:24:01", "INFO", 166, "#6fb6f2", "#3f74b8"],
  [314, 2.6, "10:24:03", "WARN", 147, "#8cc4f0", "#3f74b8"],
  [355, 1.9, "10:24:07", "ERROR", 126, "#ff7384", "#ff6272"],
  [395, 1.2, "10:24:10", "INFO", 78, "#a9cdee", "#34548c"],
  [436, 0.4, "10:24:12", "DEBUG", 41, "#a9cdee", "#34548c"],
];

export const HEAD =
  "M404 384C420 330 466 297 530 297C590 296 640 326 655 384C663 414 660 436 664 450C669 466 681 480 687 496" +
  "C691 509 683 513 671 515C664 517 665 524 666 532C668 538 666 543 660 547C664 552 663 558 656 562" +
  "C650 567 652 576 652 588C652 602 642 609 628 608C612 607 594 600 580 602C570 605 568 616 567 630" +
  "C566 652 556 669 534 669C520 669 513 660 504 651L440 588Z";
export const PANEL = "M66 200L482 243Q516 247 516 284V484Q516 511 488 512L74 526Q41 527 41 494V226Q41 198 66 200Z";
export const RING = "M553 119A299 299 0 1 0 474 620";
export const STAR = "M585 64Q601 139 676 155Q601 171 585 246Q569 171 494 155Q569 139 585 64Z";
export const WIRES = ["M514 425L522 416V380L506 362", "M529 457L545 441V399L567 377", "M534 491L581 447"];
/** x, y, radius, colour, and the ones with a light edge */
export const NODES: [number, number, number, string, boolean][] = [
  [498, 354, 16, "#c9effb", false],
  [579, 367, 13, "#1238a6", true],
  [594, 438, 13, "#1238a6", true],
];

function Gradient({ id, box, stops }: { id: string; box?: [number, number, number, number]; stops: [number, string][] }) {
  const [x1, y1, x2, y2] = box ?? [0, 0, 0, 1];
  return (
    <linearGradient id={id} gradientUnits={box ? "userSpaceOnUse" : "objectBoundingBox"} x1={x1} y1={y1} x2={x2} y2={y2}>
      {stops.map(([at, colour]) => (
        <stop key={at} offset={at} stopColor={colour} />
      ))}
    </linearGradient>
  );
}

/** The colours of its parts, as "<id>-ring" and so on: two drawings on one page need their own. */
export function LogoColours({ id }: { id: string }) {
  return (
    <defs>
      <Gradient
        id={`${id}-ring`}
        box={[70, 0, 566, 0]}
        stops={[[0, "#0a2c74"], [0.2, "#0f55cc"], [0.38, "#1484f8"], [0.6, "#2bcbfa"], [0.86, "#45d2fb"], [1, "#bdeafd"]]}
      />
      <Gradient
        id={`${id}-ring2`}
        box={[0, 180, 0, 450]}
        stops={[[0, "#d9d6fc"], [0.22, "#7d73f7"], [0.6, "#4d49f8"], [1, "#3e7bf6"]]}
      />
      <Gradient id={`${id}-panel`} box={[60, 500, 480, 220]} stops={[[0, "#05193a"], [0.5, "#07264f"], [1, "#0b4a94"]]} />
      <Gradient id={`${id}-edge`} box={[0, 200, 0, 530]} stops={[[0, "#e9f0f9"], [1, "#bfeaf6"]]} />
      <Gradient
        id={`${id}-head`}
        box={[452, 560, 700, 440]}
        stops={[[0, "#0a2450"], [0.4, "#0f3796"], [0.72, "#1557e8"], [0.88, "#1a86fd"], [1, "#22bdf8"]]}
      />
      <Gradient id={`${id}-glass`} box={[333, 432, 463, 562]} stops={[[0, "#0a56a6"], [1, "#052250"]]} />
      <Gradient id={`${id}-frame`} box={[330, 380, 540, 650]} stops={[[0, "#f6fafc"], [1, "#c4f0f8"]]} />
      <Gradient id={`${id}-bar`} stops={[[0, "#8bedfb"], [1, "#36a6ec"]]} />
      <Gradient id={`${id}-star`} box={[520, 210, 650, 105]} stops={[[0, "#22b4f6"], [0.5, "#4f6ef5"], [1, "#9a35f2"]]} />
      <Gradient id={`${id}-wire`} box={[530, 490, 580, 350]} stops={[[0, "#5fb4f2"], [1, "#d6f3fb"]]} />
    </defs>
  );
}

export function LogoNodes({ className }: { className: string }) {
  return NODES.map(([x, y, r, colour, edge]) => (
    <circle
      key={y}
      className={className}
      cx={x}
      cy={y}
      r={r}
      fill={colour}
      {...(edge && { stroke: "#dcf5fc", strokeWidth: 10 })}
    />
  ));
}

export function LogoDrawing() {
  return (
    <svg className="op-svg" viewBox={`0 0 ${LOGO_W} ${LOGO_H}`} width={LOGO_W} height={LOGO_H}>
      <LogoColours id="op" />
      <g fill="none" strokeWidth="31">
        <path className="op-ring" pathLength={1} stroke="url(#op-ring)" d={RING} />
        <path className="op-ring op-ring2" pathLength={1} stroke="url(#op-ring2)" d="M627 189C666 262 684 352 666 446" />
      </g>
      <g className="op-panel">
        <path
          d={PANEL}
          fill="url(#op-panel)"
          stroke="url(#op-edge)"
          strokeWidth="10"
        />
        {ROWS.map(([y, slope, time, level, length, text, bar]) => (
          <g key={y} transform={`rotate(${slope} 76 ${y})`} fill={text}>
            <text x="76" y={y}>
              {time}
            </text>
            <text x="183" y={y}>
              {level}
            </text>
            <rect x="244" y={y - 12} width={length} height="13" rx="5" fill={bar} />
          </g>
        ))}
      </g>
      <g className="op-head">
        <path d={HEAD} fill="none" stroke="#dcf3fc" strokeWidth="15" strokeLinejoin="round" />
        <path d={HEAD} fill="url(#op-head)" />
      </g>
      <g fill="none" stroke="url(#op-wire)" strokeWidth="9" strokeLinecap="round" strokeLinejoin="round">
        {WIRES.map((d) => (
          <path key={d} className="op-wire" pathLength={1} d={d} />
        ))}
      </g>
      <LogoNodes className="op-node" />
      <g className="op-mag">
        <path d="M478 576L535 635" stroke="url(#op-frame)" strokeWidth="42" strokeLinecap="round" />
        <circle cx="398" cy="497" r="120" fill="url(#op-frame)" />
        <circle cx="398" cy="497" r="92" fill="url(#op-glass)" />
        <g fill="url(#op-bar)">
          <rect className="op-bar" x="341" y="502" width="25" height="44" rx="4" />
          <rect className="op-bar" x="381" y="477" width="25" height="69" rx="4" />
          <rect className="op-bar" x="421" y="446" width="25" height="100" rx="4" />
        </g>
      </g>
      <circle className="op-flash" cx="585" cy="155" r="96" fill="none" stroke="#8f5cf5" strokeWidth="7" />
      <path
        className="op-star"
        d={STAR}
        fill="url(#op-star)"
      />
    </svg>
  );
}
