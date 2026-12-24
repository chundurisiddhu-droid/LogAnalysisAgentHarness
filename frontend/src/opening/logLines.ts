// The made-up log of the opening. One line in it matters.

import { numbers } from "./codeGraph";

export interface LogLine {
  time: string;
  level: string;
  text: string;
  hit?: boolean;
}

const HIT = "sensor.init   value read before init was done: pressure=0 state=WAITING caller=lamp.check";

/** ``before`` lines, the one that matters, and ``after`` lines. */
export function makeLog(before: number, after: number): LogLine[] {
  const random = numbers(11);
  const n = (max: number) => Math.floor(random() * max);
  const pick = <T,>(list: T[]) => list[n(list.length)];
  const kinds = [
    () => `can.rx        frame 0x${(256 + n(1500)).toString(16)} dlc=8 crc=ok seq=${n(9000)} bus=${n(4)} latency=${(random() * 2).toFixed(2)}ms`,
    () => `scheduler     task ${pick(["lamp", "pump", "diag", "net", "store"])}.update finished in ${n(900)} us, next run in ${n(90)} ms, queue ${n(12)}/64`,
    () => `net.session   keep-alive sent to peer ${n(40)}, answered after ${n(60)} ms, window ${n(64)} KB, retries 0`,
    () => `store.write   block ${n(4096)} written, ${n(512)} bytes, wear ${n(9)}, checksum ${n(1e9).toString(16)}`,
    () => `power         rail 3V3 at ${(3.2 + random() * 0.2).toFixed(3)} V, rail 5V0 at ${(4.9 + random() * 0.2).toFixed(3)} V, temperature ${30 + n(20)} C`,
    () => `lamp.check    pattern ${n(16)} applied, brightness ${n(100)}, ambient ${n(800)} lx`,
    () => `diag          request 0x22 for id 0x${(61440 + n(900)).toString(16)} answered with ${n(48)} bytes`,
  ];
  return Array.from({ length: before + 1 + after }, (_, i) => {
    const time = `12:04:${(33.907 + (i - before) * 0.043).toFixed(3).padStart(6, "0")}`;
    if (i === before) return { time, level: "ERROR", text: HIT, hit: true };
    return { time, level: pick(["INFO ", "DEBUG", "DEBUG", "INFO ", "TRACE", "WARN "]), text: pick(kinds)() };
  });
}
