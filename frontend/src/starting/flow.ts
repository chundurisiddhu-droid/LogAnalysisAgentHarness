// What the start screen shows and when. LUMINA says which step it is at; that is always what this
// goes by. Steps that take no time are shown for a moment (SHOWN), so that a person can see them, and
// only to who pressed "Start investigation" just now: everyone else sees where LUMINA is.

import { AGENT_LABELS, type StartStatus, type StartStep } from "../api";
import { count, fmtBytes } from "../format";
import { clamp } from "../opening/clock";

/** How long a step is shown at least, in milliseconds. */
const SHOWN: Record<StartStep, number> = { space: 900, logs: 1500, ticket: 1200, index: 1700, graph: 1100, agent: 2100 };
/** How much of the whole each one is, for the ring. */
const SHARE: Record<StartStep, number> = { space: 1, logs: 2, ticket: 2, index: 5, graph: 1, agent: 2 };
/** The finished logo stays this long before the investigation shows. */
export const READY_MS = 950;
/** No frames for so long: the tab was in the background. What happened there isn't played again. */
const AWAY_MS = 1500;
const LONG_AGO = 1e6;

export type Mood = "go" | "wait" | "stopped" | "ready";

export interface View {
  mood: Mood;
  head: string;
  line: string;
  /** The file it reads, or how long it has waited. */
  small: string;
  /** Whether the bar is shown: only while LUMINA knows how far it is. */
  bar: boolean;
  steps: { key: StartStep; name: string; state: "done" | "now" | "later" }[];
}

export function stepsOf(s: StartStatus): StartStep[] {
  const logs = Boolean(s.start?.logs);
  const graph = Boolean(s.start?.graph) || s.start?.step === "graph";
  return ["space", logs ? "logs" : "ticket", ...(logs ? ["index" as const] : []), ...(graph ? ["graph" as const] : []), "agent"];
}

const isStopped = (s: StartStatus) => s.status === "failed" || s.status === "cancelled";

/** The start is over, for good or until someone tries it again. */
export const isDone = (s: StartStatus) => !s.start || s.start.step === "done";
export const hasStopped = (s: StartStatus) => isStopped(s) && !isDone(s);

/** Where LUMINA is: the number of its step, or the number of steps when the agent works. */
function position(s: StartStatus, keys: StartStep[]): number {
  if (isDone(s)) return keys.length;
  return Math.max(0, keys.indexOf(s.start!.step as StartStep));
}

/** How much of LUMINA's own step is done, or null if it can't know. */
function measured(s: StartStatus): number | null {
  const p = s.start;
  return p && p.total > 0 ? clamp(p.done / p.total) : null;
}

/** All of the start, 0 to 1, with the current step as far as given. */
function whole(keys: StartStep[], at: number, now: number): number {
  let done = 0;
  let all = 0;
  keys.forEach((k, i) => {
    all += SHARE[k];
    done += SHARE[k] * (i < at ? 1 : i === at ? now : 0);
  });
  return done / all;
}

export function overall(s: StartStatus): number {
  const keys = stepsOf(s);
  return whole(keys, position(s, keys), measured(s) ?? 0.5);
}

/** The step that the words are about: LUMINA's own one. */
export function stepOf(s: StartStatus): StartStep {
  const keys = stepsOf(s);
  return keys[Math.min(position(s, keys), keys.length - 1)];
}

function title(step: StartStep, s: StartStatus): string {
  switch (step) {
    case "space":
      return "Creating the investigation space";
    case "logs":
      return "Adding the logs";
    case "ticket":
      return s.ticket_key ? "Adding the ticket" : "Adding your description";
    case "index":
      return "Indexing the logs";
    case "graph":
      return "Connecting the code graph";
    case "agent":
      return "Building the agent";
  }
}

const NAMES: Record<StartStep, string> = {
  space: "Space",
  logs: "Logs",
  ticket: "Ticket",
  index: "Search index",
  graph: "Code graph",
  agent: "Agent",
};

/** "about 4 minutes left", once it is known well enough. */
function timeLeft(done: number, total: number, seconds: number): string {
  if (seconds < 5 || done < total * 0.02) return "";
  const minutes = ((total - done) * seconds) / done / 60;
  if (minutes < 1) return "less than a minute left";
  if (minutes > 90) return `about ${Math.round(minutes / 60)} hours left`;
  return `about ${count(Math.ceil(minutes), "minute")} left`;
}

/** The line below the headline. ``waited``: milliseconds since LUMINA said so. */
function detail(step: StartStep, s: StartStatus, waited: number): string {
  const p = s.start!;
  const own = p.step === step; // the step on the screen can be behind LUMINA's
  const { done, total } = p;
  const seconds = p.seconds + waited / 1000;
  switch (step) {
    case "space":
      // Three workers unpack files, also those that people only look into.
      return own && seconds > 10 ? "Waiting until other files are unpacked" : "A place of its own on the server";
    case "ticket":
      return s.ticket_key ? `${s.ticket_key} with its description` : "What you wrote about the fault";
    case "logs":
      if (own && total) return `${fmtBytes(done)} of ${fmtBytes(total)} unpacked`;
      return `${count(p.file_count, "file")}, ${fmtBytes(s.input_bytes)}`;
    case "index":
      if (!own || !total) return "Every line, so that the agent can search them";
      if (done >= total) return "Every line is read. Finishing the index";
      return [`${fmtBytes(done)} of ${fmtBytes(total)}`, timeLeft(done, total, seconds)].filter(Boolean).join(" · ");
    case "graph":
      return p.graph || "The code of the project";
    case "agent":
      return `${s.agent === "flow" ? "The" : AGENT_LABELS[s.agent]} agent with its skills, tools and helpers`;
  }
}

function queueText({ places, before }: { places: number; before: number }): string {
  const running = places === 1 ? "1 investigation is running." : `${places} investigations are running.`;
  return `${running} ${before ? `${before} ${before === 1 ? "is" : "are"} waiting before this one.` : "This one is next."}`;
}

export function minutesSeconds(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** What the small card says. It has no animation, so it always tells where LUMINA is. */
export function cardText(s: StartStatus): { head: string; line: string } {
  if (hasStopped(s)) {
    return { head: s.status === "failed" ? "Couldn't start" : "The start was cancelled", line: s.status_detail };
  }
  if (isDone(s)) return { head: "The agent is working", line: "Everything it needs is in place" };
  if (s.start!.queue) return { head: "Waiting for a free place", line: queueText(s.start!.queue) };
  const step = stepOf(s);
  return { head: title(step, s), line: detail(step, s, 0) };
}

/** One start as it is on the screen: follows LUMINA, never runs before it. */
export class Flow {
  keys: StartStep[];
  /** The step on the screen, and the time it has been there. */
  at = 0;
  shown = 0;
  /** The time since the agent works. */
  after = 0;
  /** How far the step on the screen is, 0 to 1. It moves evenly, LUMINA tells once a second. */
  private now = 0;
  private told = 0;

  /** ``paced``: the person has just pressed "Start investigation" and sees every step. */
  constructor(
    public status: StartStatus,
    private paced: boolean,
  ) {
    this.keys = stepsOf(status);
    if (!paced) this.jump();
  }

  /** What LUMINA says now. */
  take(s: StartStatus) {
    const again = s.start?.attempt !== this.status.start?.attempt;
    const step = this.step;
    this.status = s;
    this.told = 0;
    this.keys = stepsOf(s);
    const at = step ? this.keys.indexOf(step) : this.keys.length;
    // Tried again, or cut off by a restart: LUMINA is back at an earlier step.
    if (again || at < 0 || position(s, this.keys) < at) {
      this.at = position(s, this.keys);
      this.shown = this.now = this.after = 0;
    } else this.at = at;
  }

  tick(ms: number) {
    this.told += ms;
    if (this.ready) {
      this.after += ms;
      return;
    }
    const over = isStopped(this.status);
    if (ms <= AWAY_MS && !over) return this.walk(ms);
    // Cancelled or failed: that is what counts now, not the steps before it. If the agent had
    // begun, there is nothing more to show here.
    if (over && isDone(this.status)) this.paced = false;
    if (!this.stopped) this.jump();
  }

  private walk(ms: number) {
    if (!this.waiting) this.shown += ms;
    const behind = position(this.status, this.keys) > this.at;
    if (!this.stopped) this.now += (this.goal() - this.now) * Math.min(1, ms / 260);
    const long = this.paced ? SHOWN[this.step!] : 400;
    if (behind && this.shown >= long && this.now > 0.97) {
      this.at++;
      this.shown = this.now = 0;
    }
  }

  /** To where LUMINA is now. */
  jump() {
    this.at = position(this.status, this.keys);
    this.shown = LONG_AGO;
    this.now = this.ready ? 0 : this.goal();
    this.after = this.ready && !this.paced ? LONG_AGO : 0;
  }

  private goal(): number {
    const shown = this.paced ? clamp(this.shown / (SHOWN[this.step!] * 0.8)) : 1;
    if (position(this.status, this.keys) > this.at) return Math.max(this.now, shown);
    if (this.waiting) return 0;
    // Without a number it comes closer and closer, but never to the end.
    return Math.min(shown, measured(this.status) ?? 0.85 * (1 - Math.exp(-this.shown / 1500)));
  }

  get ready(): boolean {
    return this.at >= this.keys.length;
  }
  get step(): StartStep | undefined {
    return this.keys[this.at];
  }
  /** LUMINA itself is at the step on the screen. */
  get going(): boolean {
    return !this.ready && position(this.status, this.keys) === this.at;
  }
  get stopped(): boolean {
    return this.going && isStopped(this.status);
  }
  get queue() {
    return this.going && !this.stopped ? (this.status.start?.queue ?? null) : null;
  }
  get waiting(): boolean {
    return this.queue !== null;
  }

  /** How far a step is, 0 to 1. */
  part(key: StartStep): number {
    const i = this.keys.indexOf(key);
    if (i < 0) return 0;
    return i < this.at ? 1 : i === this.at ? this.now : 0;
  }
  /** Milliseconds since a step came on the screen; -1 before that. */
  since(key: StartStep): number {
    const i = this.keys.indexOf(key);
    if (i < 0 || i > this.at) return -1;
    return i < this.at ? LONG_AGO : this.shown;
  }
  get all(): number {
    return whole(this.keys, this.at, this.now);
  }

  view(): View {
    const s = this.status;
    const steps = this.keys.map((key, i) => ({
      key,
      name: key === "ticket" && !s.ticket_key ? "Request" : NAMES[key],
      state: i < this.at ? ("done" as const) : i === this.at ? ("now" as const) : ("later" as const),
    }));
    const base = { steps, small: "", bar: false };
    if (this.ready) {
      return { ...base, mood: "ready", head: "Ready, the agent starts now", line: "Everything it needs is in place" };
    }
    if (this.stopped) {
      const failed = s.status === "failed";
      const head = failed ? "The investigation couldn't start" : "The start was cancelled";
      return { ...base, mood: "stopped", head, line: s.status_detail };
    }
    const step = this.step!;
    if (this.queue) {
      const small = `Waiting for ${minutesSeconds(this.queue.seconds + this.told / 1000)}`;
      return { ...base, mood: "wait", head: "Waiting for a free place", line: queueText(this.queue), small };
    }
    const bar = this.going && measured(s) !== null && this.shown > 2000;
    const small = this.going ? (s.start?.file ?? "") : "";
    return { ...base, mood: "go", head: title(step, s), line: detail(step, s, this.told), small, bar };
  }
}
