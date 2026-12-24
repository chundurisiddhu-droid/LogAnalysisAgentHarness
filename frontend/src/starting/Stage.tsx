import { memo } from "react";
import { HEAD, LogoColours, LogoNodes, PANEL, RING, STAR, WIRES } from "../opening/LogoDrawing";

/** The small ring drawn upwards, so that the whole ring closes at the top. */
const RING2 = "M666 446C684 352 666 262 627 189";
export const ROWS = 10; // lines that fit into the log window
export const FLYING = 6; // files on their way at the same time
export const PLACES = 6; // drawn at most, there can be more
export const WAITING = 4;

function Rows({ className }: { className: string }) {
  return (
    <g className={className}>
      {Array.from({ length: ROWS }, (_, i) => (
        <g key={i}>
          <text x="76" />
          <rect x="76" width="84" height="13" rx="5" />
          <rect x="183" width="44" height="13" rx="5" />
          <rect x="250" height="13" rx="5" />
        </g>
      ))}
    </g>
  );
}

/** The parts of the start animation, all of them at rest. Scene moves them: React draws this once.
 * The logo comes together from the steps: the ring is the space, the window takes the logs, the
 * magnifier indexes them, the wires are the code graph, the head is the agent, the star is "ready". */
export const Stage = memo(function Stage({ parts }: { parts: string[] }) {
  return (
    <>
      <canvas className="start-net" />
      <svg className="start-logo" viewBox="-30 -26 801 731" aria-hidden="true">
        <LogoColours id="st" />
        <defs>
          <clipPath id="st-in-panel">
            <path d={PANEL} />
          </clipPath>
          <clipPath id="st-in-head">
            <rect className="fill" x="380" y="280" width="330" height="400" />
          </clipPath>
          <clipPath id="st-in-glass">
            <circle r="90" />
          </clipPath>
        </defs>
        <g className="all">
          <rect className="edge" width="741" height="679" fill="none" />
          <g className="plan" fill="none" stroke="#b4c0cf" strokeWidth="2.5" strokeDasharray="7 9">
            {[RING, RING2, PANEL, HEAD, STAR].map((d) => (
              <path key={d} d={d} />
            ))}
            <circle cx="398" cy="497" r="118" />
          </g>
          <g fill="none" strokeWidth="31">
            <path className="track" pathLength={1} stroke="#e6ebf2" d={RING} />
            <path className="track" pathLength={1} stroke="#e6ebf2" d={RING2} />
            <path className="ring" pathLength={1} stroke="url(#st-ring)" d={RING} />
            <path className="ring" pathLength={1} stroke="url(#st-ring2)" d={RING2} />
            <path className="light" pathLength={1} stroke="#8fe0ff" d={RING} />
            <path className="light" pathLength={1} stroke="#c9c4ff" d={RING2} />
          </g>
          <g className="panel">
            <path d={PANEL} fill="none" stroke="#b9cbdd" strokeWidth="13" />
            <path d={PANEL} fill="url(#st-panel)" stroke="url(#st-edge)" strokeWidth="10" />
            <g clipPath="url(#st-in-panel)">
              <Rows className="rows" />
              <rect className="scan" x="46" width="466" height="40" fill="#4fc3f7" />
            </g>
          </g>
          <g strokeLinejoin="round">
            <path className="line" pathLength={1} d={HEAD} fill="none" stroke="#b9cbdd" strokeWidth="18" />
            <path className="line" pathLength={1} d={HEAD} fill="none" stroke="#dcf3fc" strokeWidth="15" />
            <g clipPath="url(#st-in-head)">
              <path d={HEAD} fill="url(#st-head)" />
            </g>
          </g>
          <g fill="none" stroke="url(#st-wire)" strokeWidth="9" strokeLinecap="round" strokeLinejoin="round">
            {WIRES.map((d) => (
              <path key={d} className="wire" pathLength={1} d={d} />
            ))}
          </g>
          <LogoNodes className="node" />
          <g className="mag">
            <g fill="none" stroke="#a9bfd4">
              <path d="M80 79L137 138" strokeWidth="45" strokeLinecap="round" />
              <circle r="120.5" strokeWidth="3" />
            </g>
            <path d="M80 79L137 138" stroke="url(#st-frame)" strokeWidth="42" strokeLinecap="round" />
            <circle r="120" fill="url(#st-frame)" />
            <circle r="92" fill="url(#st-glass)" />
            <g className="lens" clipPath="url(#st-in-glass)">
              <Rows className="rows2" />
            </g>
            <g className="bars" fill="url(#st-bar)">
              <rect x="-57" y="5" width="25" height="44" rx="4" />
              <rect x="-17" y="-20" width="25" height="69" rx="4" />
              <rect x="23" y="-51" width="25" height="100" rx="4" />
            </g>
          </g>
          <circle className="flash" cx="585" cy="155" r="96" fill="none" stroke="#8f5cf5" strokeWidth="7" />
          <path className="star" d={STAR} fill="url(#st-star)" />
          {Array.from({ length: FLYING }, (_, i) => (
            <g key={i} className="file">
              <rect width="250" height="54" rx="4" fill="#fff" stroke="#b9c6d6" strokeWidth="2" />
              <path d="M16 12h16l8 8v22H16zM32 12v8h8" fill="none" stroke="#0f55cc" strokeWidth="2.5" />
              <text x="52" y="34" />
            </g>
          ))}
          {parts.map((name) => {
            const w = name.length * 11.5 + 40;
            return (
              <g key={name} className="part">
                <rect x={-w / 2} y="-22" width={w} height="44" rx="22" fill="#fff" stroke="#0f55cc" strokeWidth="2.5" />
                <text textAnchor="middle" y="7">
                  {name}
                </text>
              </g>
            );
          })}
        </g>
        <g transform="translate(-150 -340) scale(1.3)">
          <g className="queue">
            <text className="running" y="694" textAnchor="middle" />
            <text className="own" y="694" textAnchor="middle">
              This one
            </text>
            <path
              d="M304 737h14m-6 -7l7 7l-7 7"
              fill="none"
              stroke="#7b8796"
              strokeWidth="3"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            {Array.from({ length: PLACES }, (_, i) => (
              <g key={i} className="place">
                <rect x="-24" y="-24" width="48" height="48" rx="6" fill="#fff" stroke="#b4c0cf" strokeWidth="2.5" />
                <g fill="#1484f8">
                  <rect x="-14" width="7" rx="2" />
                  <rect x="-3.5" width="7" rx="2" />
                  <rect x="7" width="7" rx="2" />
                </g>
              </g>
            ))}
            {/* the ones that wait, and one that moves to its place */}
            {Array.from({ length: WAITING + 1 }, (_, i) => (
              <g key={i} className="token">
                <rect x="-24" y="-24" width="48" height="48" rx="6" strokeWidth="2.5" />
                <path d="M-9 -12h11l7 7v17h-18zM2 -12v7h7" fill="none" strokeWidth="2.5" strokeLinejoin="round" />
              </g>
            ))}
          </g>
        </g>
      </svg>
    </>
  );
});
