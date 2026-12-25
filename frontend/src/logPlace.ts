// Lines of a log, as reports, the chat and the notes cite them: /inputs/<file>:<line> or
// /inputs/<file>:<first>-<last>. The log view has the same text in its address.

export interface LogPlace {
  path: string;
  /** 0 when it means the whole file, not a line. */
  first: number;
  last: number;
}

/** What "/inputs/ticket/app.log:12-14" means, or null when it is something else. */
export function parsePlace(ref: string): LogPlace | null {
  const m = /^(\/.+?)(?::(\d+)(?:-(\d+))?)?$/.exec(ref.trim());
  if (!m) return null;
  const first = Number(m[2] ?? 0);
  return { path: m[1], first, last: Math.max(first, Number(m[3] ?? first)) };
}

/** The same for a citation: one or more lines of an input file. */
export function parseCitation(ref: string): LogPlace | null {
  const place = parsePlace(ref);
  return place?.path.startsWith("/inputs/") && place.first > 0 ? place : null;
}

export function linesText({ first, last }: { first: number; last: number }): string {
  return last > first ? `${first}-${last}` : `${first}`;
}

export function placeText(place: LogPlace): string {
  return place.first ? `${place.path}:${linesText(place)}` : place.path;
}

/** The address of the log view. Slashes and colons stay readable. */
export function logPage(id: string, ref = ""): string {
  return `/investigations/${id}/log?at=${inAddress(ref)}`;
}

const inAddress = (ref: string) => encodeURIComponent(ref).replace(/%2F/g, "/").replace(/%3A/g, ":");

/** The investigation, with a question about these lines begun in the message box. */
export function askPage(id: string, ...places: LogPlace[]): string {
  return `/investigations/${id}?${places.map((p) => `ask=${inAddress(placeText(p))}`).join("&")}`;
}

/** A log and the good run side by side, lined up at these two lines. ``at``: the difference with this
 * line is shown. */
export function goodRunPage(id: string, good: string, problem: string, at = ""): string {
  const show = at && `&at=${inAddress(at)}`;
  return `/investigations/${id}/good-run?good=${inAddress(good)}&problem=${inAddress(problem)}${show}`;
}

// A file name may have a colon with digits (tombstone_10:14.txt), and a line number may be followed by one
// (app.log:303:12-10 08:00): what comes after an extension is the line.
const IN_TEXT =
  /\/inputs\/(?:[^\s`"]*?\.[A-Za-z]\w*:\d+(?:-\d+)?(?!\w|-\d|\.\w)|[^\s`"]+?:\d+(?:-\d+)?(?!\w|-\d|[:.]\w))/g;
// Log lines as the agent's tools print them: the file on a line of its own, then "  303: text".
const FILE_LINE = /^(\/inputs\/.+):$/;
const LOG_LINE = /^( +)(\d+)[:-] /;

/** Text cut into plain pieces and citations. */
export function splitCitations(text: string): { text: string; place: LogPlace | null }[] {
  const out: { text: string; place: LogPlace | null }[] = [];
  let plain = "";
  const add = (cited: string, place: LogPlace | null) => {
    if (plain) out.push({ text: plain, place: null });
    plain = "";
    out.push({ text: cited, place });
  };
  let file = "";
  text.split("\n").forEach((line, i) => {
    if (i) plain += "\n";
    const log = file ? LOG_LINE.exec(line) : null;
    if (log) {
      const n = Number(log[2]);
      plain += log[1];
      add(log[2], { path: file, first: n, last: n });
      plain += line.slice(log[1].length + log[2].length);
      return;
    }
    if (!line.startsWith(" ") && line !== "--") file = FILE_LINE.exec(line)?.[1] ?? "";
    let at = 0;
    for (const m of line.matchAll(IN_TEXT)) {
      plain += line.slice(at, m.index);
      add(m[0], parseCitation(m[0]));
      at = m.index + m[0].length;
    }
    plain += line.slice(at);
  });
  if (plain) out.push({ text: plain, place: null });
  return out;
}
