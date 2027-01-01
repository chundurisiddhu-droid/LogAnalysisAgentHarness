// The words and the numbers of the Health page (F-50). The server only says what kind of part it is,
// how it is, and its facts (backend/lumina/services/health.py).

import type { HealthLimits, HealthNumber, HealthPart, HealthSpread } from "./api";
import { count, fmtBytes, fmtWhen, inText } from "./format";

export const HEALTH = "/admin/health";
/** Where a part shows what to do. */
export const partPage = (id: string) => `${HEALTH}?part=${encodeURIComponent(id)}`;

// -- numbers -----------------------------------------------------------------------------------
const MIN = 60_000;

/** "4 ms", "0.6 s", "48 s", "2.5 min", "25 min" or "1 h 9 min". Nothing for no value. */
export function fmtMs(ms: number | null | undefined): string {
  if (ms == null) return "";
  if (ms < 9.95) return `${ms.toFixed(1)} ms`;
  if (ms < 950) return `${Math.round(ms)} ms`;
  if (ms < 9_950) return `${(ms / 1000).toFixed(1)} s`;
  if (ms < 95_000) return `${Math.round(ms / 1000)} s`;
  if (ms < 9.95 * MIN) return `${(ms / MIN).toFixed(1)} min`;
  const min = Math.round(ms / MIN);
  return min < 90 ? `${min} min` : `${Math.floor(min / 60)} h ${min % 60} min`;
}

/** The same in a sentence: "48 seconds". */
export function inWords(ms: number): string {
  const [n, unit, ...rest] = fmtMs(ms).split(" ");
  if (rest.length) return `${n} h ${rest[0]} min`;
  const word = { ms: "millisecond", s: "second", min: "minute" }[unit];
  return `${n} ${word}${n === "1" ? "" : "s"}`;
}

/** Bytes, as short as possible: "472 GB", "1.9 TB". */
export function fmtSize(n: number | null | undefined): string {
  if (n == null) return "";
  const gb = n / 1024 ** 3;
  if (gb >= 1000) return `${(gb / 1024).toFixed(1).replace(/\.0$/, "")} TB`;
  if (gb >= 10) return `${Math.round(gb)} GB`;
  return gb >= 1 ? `${gb.toFixed(1).replace(/\.0$/, "")} GB` : fmtBytes(n);
}

export const percent = (n: number | null | undefined) => (n == null ? "" : `${Math.round(n)} %`);

/** Since when, in a sentence: only the time if it was today. */
export const since = (iso: string) => inText(iso).replace(/^today /, "");

/** "A", "A and B", "A, B and C". */
export function listed(names: string[]): string {
  return names.length < 2 ? (names[0] ?? "") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

/** A third longer than before: worth a look, if there are enough values to say so. */
export const longer = (now: number | null, before: number | null) =>
  now != null && before != null && now > 1.3 * before;

const ENOUGH: Record<"p50" | "p95" | "p99", number> = { p50: 10, p95: 20, p99: 100 };
export const isLonger = (n: HealthNumber, p: "p50" | "p95" | "p99") =>
  n.now.count >= ENOUGH[p] && n.before.count >= ENOUGH[p] && longer(n.now[p], n.before[p]);
/** With so few values, p99 is close to the longest one. */
export const isHint = (s: HealthSpread) => s.count > 0 && s.count < 100;

// -- the parts ---------------------------------------------------------------------------------
export interface PartText {
  name: string;
  /** What is wrong, as a headline. */
  title: string;
  /** Next to its name when it works, below the headline when not. */
  text: string;
  /** The first sentences of its dialog. */
  lead: string;
  stops?: string;
  todo?: string;
  /** Where to repair it. */
  fix?: { text: string; to: string };
  /** An hour in which it was like this. */
  bad: string;
}

/** Why a model gave no answer: ``problem`` is the HTTP status or the kind of error. */
export function noAnswer(problem: string): string {
  if (problem === "401" || problem === "403") return `the endpoint refused LUMINA's key (${problem})`;
  if (problem === "429") return "the endpoint says there are too many requests (429)";
  if (/^\d+$/.test(problem)) return `the endpoint answered with an error (${problem})`;
  if (/timeout/i.test(problem)) return "no answer in time";
  if (/connect/i.test(problem)) return "LUMINA can't reach the endpoint";
  return `an error (${problem})`;
}

const small = (text: string) => text[0].toLowerCase() + text.slice(1);
const doing = (kind: string, name: string) =>
  kind === "tool" ? (TOOL_WORDS[name] ? `It ${small(TOOL_WORDS[name])}.` : `It uses ${name}.`) : kind === "model" ? `It waits for ${name}.` : `It ${STARTING[kind] ?? "starts"}.`;

const WORDS: Record<string, (p: HealthPart) => PartText> = {
  tracker: (p) => {
    const f = p.facts;
    const works = p.state === "ok";
    const projects: string[] = f.projects;
    const use = projects.length
      ? `${count(projects.length, "project uses", "projects use")} it: ${listed(projects)}.`
      : "No project uses it.";
    const who = projects.length ? `${count(projects.length, "project")} can't fetch tickets.` : "No project uses it.";
    return {
      name: p.name,
      title: f.refused ? `${p.name} doesn't let LUMINA in` : `${p.name} doesn't work`,
      text: works
        ? f.demo
          ? "Made-up tickets"
          : f.ms != null
            ? `Answers in ${inWords(f.ms)}`
            : p.used
              ? "Works"
              : "Nobody used it yet"
        : `Since ${since(p.since)}. ${who}`,
      lead: works
        ? `${f.demo ? "It has made-up tickets, no server is behind it." : f.ms != null ? `It lets LUMINA in and answers in ${inWords(f.ms)}.` : "It lets LUMINA in."} ${use}`
        : `Since ${since(p.since)}. ${f.message}`,
      stops: projects.length
        ? `${listed(projects)} can't fetch tickets or their files. People can still start with files of their own.`
        : "Nothing, because no project uses it.",
      todo: f.refused
        ? "Enter a new password or token. If the account is locked, the people who run the server have to unlock it first. While the login is refused, LUMINA doesn't try it by itself, because that can lock the account."
        : "Ask the people who run the server if it is down. LUMINA tries again every 5 minutes.",
      fix: { text: "Open Jira and RTC", to: "/admin/trackers" },
      bad: "didn't work",
    };
  },
  model: (p) => {
    const f = p.facts;
    const fail = p.state === "fail";
    const refused = fail && ["401", "403"].includes(f.problem);
    const endpoint = f.endpoint ? `the endpoint ${f.endpoint}` : "its endpoint";
    const usual = f.usual_ms != null ? `, usually ${inWords(f.usual_ms)}` : "";
    return {
      name: p.name,
      title: fail ? `${p.name} gives no answer` : `${p.name} is slow`,
      text: fail
        ? `Since ${since(p.since)}: ${noAnswer(f.problem)}.`
        : p.state === "warn"
          ? `Since ${since(p.since)}. An answer takes ${inWords(f.now_ms)}${usual}.`
          : p.state === "off"
            ? "Switched off"
            : f.day_ms != null
              ? `Answers in ${inWords(f.day_ms)}`
              : "Not used in the last 24 hours",
      lead: fail
        ? `Since ${since(p.since)}: ${noAnswer(f.problem)}. ${count(f.failed, "call")} failed since the last answer.`
        : p.state === "warn"
          ? `Since ${since(p.since)}, an answer takes ${inWords(f.now_ms)}${usual}.`
          : p.state === "off"
            ? "Somebody switched it off, so no investigation can use it."
            : `${f.day_ms != null ? `In the last 24 hours, an answer took ${inWords(f.day_ms)}${usual}.` : f.answered_at ? "It answered in the last 24 hours." : "Nobody used it in the last 24 hours."} LUMINA sees this from the work of the agents and of the skill builder. It asks no test questions by itself, because they cost money.`,
      stops: fail
        ? "Investigations with this model stop and fail, after LUMINA has tried several times."
        : "Nothing. Investigations with this model only take longer.",
      todo: refused
        ? `Enter a new key for ${endpoint}, or ask the people who run it if LUMINA may use this model.`
        : `Tell the people who run ${endpoint}.${f.others ? " Until it is all right again you can switch this model off, so that new investigations use another one." : ""}`,
      fix: refused ? { text: "Open Endpoints", to: "/admin/models/endpoints" } : { text: "Open Models", to: "/admin/models" },
      bad: fail ? "gave no answer" : "was slow",
    };
  },
  disk: (p) => {
    const { free, total, per_day, days } = p.facts;
    const room = `${fmtSize(free)} of ${fmtSize(total)} are free`;
    const uses = per_day ? ` LUMINA uses about ${fmtSize(per_day)} more each day.` : "";
    const soon = days != null && days < 60;
    return {
      name: "Disk",
      title: p.state === "fail" ? "The disk is full" : soon ? `The disk is full in about ${count(Math.max(1, Math.round(days)), "day")}` : "The disk is nearly full",
      text: p.state === "ok" ? room : `${room}.${uses}`,
      lead: `${room}.${uses}${p.state === "ok" && days != null ? ` That is enough for ${days > 365 ? "more than a year" : `about ${count(Math.round(days), "day")}`}.` : ""}`,
      stops: p.state === "fail" ? "No investigation can start, and those at work can fail." : "Nothing yet. When the disk is full, no investigation can start.",
      todo: "Delete the log files of old investigations. Their reports stay.",
      fix: { text: "Open Storage", to: "/admin/storage" },
      bad: "was nearly full",
    };
  },
  app: (p) => {
    const f = p.facts;
    const day = f.p50 != null ? ` In the last 24 hours its pages needed ${inWords(f.p50)} (p50) and ${inWords(f.p95)} (p95).` : "";
    return {
      name: "LUMINA",
      title: "The pages of LUMINA are slow",
      text: p.state === "ok" ? `Runs since ${inText(f.started)}` : `Since ${since(p.since)}. 5 of 100 requests take longer than ${inWords(f.p95_now ?? 0)}.`,
      lead: `Release ${f.version} runs since ${inText(f.started)}.${day}`,
      stops: "Nothing. The pages only open slowly.",
      todo: "Look under All numbers which part is slow: the database, Jira or RTC, or the server itself.",
      fix: { text: "All numbers", to: `${HEALTH}/numbers?days=1&row=web` },
      bad: "was slow",
    };
  },
  server: (p) => {
    const f = p.facts;
    const now = p.used ? `CPU ${percent(f.cpu)}, memory ${percent(f.memory)}` : "Its load isn't known here";
    return {
      name: "Server",
      title: "The memory of the server is nearly full",
      text: p.state === "ok" ? now : `${now}. Since ${since(p.since)}.`,
      lead: p.used
        ? `${now} of ${fmtSize(f.memory_total)}, ${count(f.cores ?? 0, "core")}.${f.cpu95 != null ? ` In 95 of 100 checks of the last 24 hours, CPU was under ${percent(f.cpu95)} and memory under ${percent(f.memory95)}.` : ""}`
        : "LUMINA can read this only on Linux.",
      stops: "Nothing yet. When there is no memory left, the server ends programs, also LUMINA.",
      todo: "Look on the server which program needs it. If it is LUMINA, let fewer investigations work at once (LUMINA_AGENT_WORKERS in the env file), or give the server more memory.",
      bad: "had little memory",
    };
  },
  database: (p) => ({
    name: "Database",
    title: "The database",
    text: p.facts.ms != null ? `Answers in ${inWords(p.facts.ms)}` : "Works",
    lead: p.facts.ms != null ? `It answers in ${inWords(p.facts.ms)} and has ${fmtSize(p.facts.bytes)}.` : "It works.",
    bad: "didn't work",
  }),
  sandbox: (p) => ({
    name: "Python sandbox",
    title: "The Python sandbox isn't ready",
    text: p.state === "off" ? "Switched off" : p.state === "ok" ? "Ready" : `Since ${since(p.since)}. Agents can't run Python scripts.`,
    lead:
      p.state === "off"
        ? "Agents can't run Python scripts. They have all other tools."
        : p.state === "ok"
          ? `${p.facts.engine === "process" ? "Scripts run without a container, which is only for development." : `${p.facts.engine} is ready and has the image for the scripts of the agents.`}`
          : p.facts.message,
    stops: "Agents can't run Python scripts. They go on with their other tools.",
    todo: "Load the image again on the server, or correct its name.",
    fix: { text: "Open Python sandbox", to: "/admin/scripts/sandbox" },
    bad: "wasn't ready",
  }),
  graphs: (p) => {
    const look: string[] = p.facts.look ?? [];
    const last = p.facts.last;
    return {
      name: "New code graphs",
      title: `${count(look.length, "new code graph needs", "new code graphs need")} a look`,
      text: p.state === "off" ? "Switched off" : p.state === "ok" ? (last ? `Last one ${inText(last)}` : "None came yet") : `Of ${listed(look)}.`,
      lead:
        p.state === "off"
          ? "New code graphs don't come in by themselves. Somebody uploads them."
          : p.state === "ok"
            ? `${last ? `The last new code graph came ${inText(last)}.` : "No code graph came in by itself yet."} No project waits for one.`
            : `Something is open for ${listed(look)}.`,
      stops: "Nothing. Investigations go on with the code graph from before.",
      todo: "Look what is open for each project.",
      fix: { text: "Open New code graphs", to: "/admin/graph-updates" },
      bad: "needed a look",
    };
  },
  backup: (p) => {
    const { at, bytes } = p.facts;
    const folder = "LUMINA looks only into its own folder for backups. It can't see if there is a copy somewhere else.";
    return {
      name: "Backup of the database",
      title: at ? "The last backup is old" : "There is no backup of the database",
      text: at ? `${p.state === "ok" ? "" : "The last one is from "}${p.state === "ok" ? fmtWhen(at) : `${inText(at)}.`}` : p.state === "ok" ? "None yet" : "LUMINA found none in its folder.",
      lead: at ? `The last backup is from ${inText(at)}, with ${fmtSize(bytes)}. ${folder}` : `There is none yet. ${folder}`,
      stops: "Nothing. But if the disk breaks, everything since the last backup is lost.",
      todo: "Run lumina backup on the server, and let a job do that every night. The setup guide says how, in the step about backups.",
      bad: "was too old",
    };
  },
  still: (p) => {
    const f = p.facts;
    return {
      name: "Investigation without a step",
      title: f.count === 1 ? `“${f.title}” shows no step for ${count(Math.round(f.minutes), "minute")}` : `${f.count} investigations show no step`,
      text: `${f.count === 1 ? "" : `“${f.title}” for ${count(Math.round(f.minutes), "minute")}. `}${doing(f.doing, f.name)}`,
      lead: `“${f.title}” shows no step for ${count(Math.round(f.minutes), "minute")}. ${doing(f.doing, f.name)}`,
      stops: "It works on, but nobody sees that anything happens. It keeps its place, so others may wait.",
      todo: "Open it and look at its last step. If that can't be right, stop it and try it again.",
      fix: { text: "Open the investigation", to: `/investigations/${f.id}` },
      bad: "one showed no step",
    };
  },
  wait: (p) => {
    const f = p.facts;
    return {
      name: "Waiting for a free place",
      title: `${count(f.count, "investigation waits", "investigations wait")} for a free place`,
      text: `The longest for ${count(Math.round(f.minutes), "minute")}. ${f.places} can work at once.`,
      lead: `${count(f.count, "investigation waits", "investigations wait")}, the longest for ${count(Math.round(f.minutes), "minute")}. LUMINA works on ${f.places} at once.`,
      stops: "They start as soon as another one is done.",
      todo: "Stop one that nobody needs any more. If this happens often and the server and the LLM endpoints have room, allow more at once: LUMINA_AGENT_WORKERS in the env file.",
      fix: { text: "See what is running", to: "/investigations?status=active" },
      bad: "some waited long",
    };
  },
  failed: (p) => ({
    name: "Failed investigations",
    title: `${count(p.facts.count, "investigation")} failed in the last hour`,
    text: "Look why, before more of them fail.",
    lead: `${count(p.facts.count, "investigation")} failed in the last hour.`,
    stops: "Their people have no report.",
    todo: "Look under What failed for the reason, and try them again after that.",
    fix: { text: "See why", to: `${HEALTH}/failed?days=1` },
    bad: "many failed",
  }),
  work: (p) => {
    const { running, waiting } = p.facts;
    const now = running || waiting ? `${running} at work, ${waiting} waiting` : "None at work now";
    return { name: "Investigations", title: "Investigations", text: now, lead: `${now}. None stands still, and none waits too long.`, bad: "" };
  },
};

export function partText(p: HealthPart): PartText {
  return (WORDS[p.kind] ?? (() => ({ name: p.name || p.kind, title: p.name || p.kind, text: "", lead: "", bad: "" })))(p);
}

export const STATE_WORDS = { fail: "Doesn't work", warn: "Needs a look", ok: "Works", off: "Switched off" };
export const STATE_TAGS = { fail: "fail", warn: "warn", ok: "ok", off: "old" };

/** "1 part doesn't work, 2 need a look. Everything else works." */
export function verdict(parts: HealthPart[]): string {
  const n = (state: string) => parts.filter((p) => p.state === state).length;
  const [fail, warn] = [n("fail"), n("warn")];
  if (!fail && !warn) return "Everything works.";
  const said = [];
  if (fail) said.push(`${count(fail, "part")} ${fail === 1 ? "doesn't" : "don't"} work`);
  if (warn) said.push(`${fail ? warn : count(warn, "part")} ${warn === 1 ? "needs" : "need"} a look`);
  return `${said.join(", ")}. Everything else works.`;
}

// -- the work of an investigation ----------------------------------------------------------------
// The steps of its start: backend/lumina/services/starting.py.
const STARTING: Record<string, string> = {
  ticket: "writes down the ticket",
  logs: "unpacks the files",
  index: "indexes the logs",
  graph: "connects the code graph",
};

/** What an investigation does this moment. */
export function doingNow(r: { doing: string; name: string; step_seconds: number }): string {
  const time = fmtMs(r.step_seconds * 1000);
  if (r.doing === "model") return `Waits ${time} for ${r.name}`;
  if (r.doing === "tool") return `${toolWords(r.name)}, ${time}`;
  const said = STARTING[r.doing] ?? "starts";
  return said[0].toUpperCase() + said.slice(1);
}

export const STEP_WORDS: Record<string, string> = {
  wait: "Waits for a free place",
  files: "Fetches and unpacks files",
  index: "Indexes the logs",
  model: "The model thinks",
  tools: "Tools search and read",
  report: "Writes the report",
  other: "Everything else",
};

/** Why something failed. ``by`` a model: each model is a reason of its own. */
export const REASONS: Record<string, { title: (model: string) => string; text: string; fix?: string }> = {
  model: { title: (m) => `${m} gave no answer`, text: "LUMINA waited, and tried it several times" },
  limit: { title: (m) => `Too many requests for ${m}`, text: "Its endpoint allows only so many at a time (429)" },
  key: { title: (m) => `The endpoint refused LUMINA for ${m}`, text: "The key isn't valid, or not for this model", fix: "/admin/models/endpoints" },
  request: { title: (m) => `${m} refused a request`, text: "Something in it was not allowed, for example it was too long" },
  setup: { title: () => "The model couldn't be used", text: "It was switched off, or its endpoint isn't set up", fix: "/admin/models" },
  files: { title: () => "A file couldn't be opened", text: "It is damaged, has a password, or is something LUMINA can't unpack" },
  disk: { title: () => "The disk was full", text: "There was no room for the files", fix: "/admin/storage" },
  stopped: { title: () => "LUMINA was stopped while it worked", text: "It was restarted several times during the same investigation" },
  other: { title: () => "Something else went wrong", text: "The message of each one says what" },
};
/** Of these, each model is a line of its own. */
export const BY_MODEL = new Set(["model", "limit", "key", "request"]);

const TOOL_WORDS: Record<string, string> = {
  log_search: "Searches the logs",
  log_lines: "Reads single log lines",
  log_slice: "Reads a part of a log",
  log_inventory: "Lists the logs",
  error_groups: "Finds groups of errors",
  stacktraces: "Finds stack traces",
  compare_runs: "Compares with the good run",
  run_python: "Runs a Python script",
  graph_search: "Searches the code graph",
  graph_node: "Reads a place in the code graph",
  graph_neighbors: "Finds what is next to it in the code",
  graph_path: "Finds a way in the code",
  graph_locate: "Finds a log line in the code",
  graph_tree: "Shows the parts of the code",
  graph_community: "Reads a part of the code graph",
  graph_explore: "Looks around in the code graph",
  read_file: "Reads a file",
  write_file: "Writes a note",
  edit_file: "Changes a note",
  ls: "Lists files",
  glob: "Finds files",
  grep: "Searches in files",
  report_fill_section: "Fills a part of the report",
  report_clear_section: "Empties a part of the report",
  submit_report: "Hands in the report",
  task: "Gives work to a sub-agent",
  ask_user: "Asks a person",
  write_todos: "Writes the plan",
};
export const toolWords = (name: string) => TOOL_WORDS[name] ?? name;

const NUMBER_WORDS: Record<string, string> = {
  whole: "Whole investigation",
  wait: STEP_WORDS.wait,
  files: STEP_WORDS.files,
  index: STEP_WORDS.index,
  report: STEP_WORDS.report,
  web: "Pages and API",
  mcp: "MCP requests",
  db: "Database queries",
};
export const numberName = (n: HealthNumber) =>
  n.group === "tools" ? toolWords(n.name) : n.name || NUMBER_WORDS[n.key] || n.key;

export const GROUPS: [HealthNumber["group"], string][] = [
  ["work", "Investigations"],
  ["models", "Answers of the models"],
  ["tools", "Tools of the agent"],
  ["connections", "Jira and RTC"],
  ["lumina", "LUMINA itself"],
];

// -- time on the page --------------------------------------------------------------------------
export const PERIODS = {
  "1": { name: "24 hours", before: "the 24 hours before", per: "per hour" },
  "7": { name: "7 days", before: "the 7 days before", per: "per day" },
  "30": { name: "30 days", before: "the 30 days before", per: "per day" },
};

const f = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en-GB", o);
const HOUR = f({ hour: "2-digit", minute: "2-digit" });
const WEEKDAY = f({ weekday: "short", day: "numeric" });
const SHORT_DAY = f({ day: "numeric", month: "short" });
const LONG_DAY = f({ weekday: "long", day: "numeric", month: "long" });

export interface Slot {
  /** Below the chart; most of them have none, or they wouldn't fit. */
  label: string;
  title: string;
}

/** The parts of a chart: hours, or days. */
export function slots(edges: string[]): Slot[] {
  const times = edges.map((e) => new Date(e));
  const n = times.length - 1;
  const days = n !== 25 && n !== 24;
  return times.slice(0, -1).map((from, i) => {
    if (!days) {
      const hour = HOUR.format(from);
      return { label: i > 0 && from.getHours() % 4 === 0 ? hour : "", title: `${fmtWhen(edges[i])} to ${HOUR.format(times[i + 1])}` };
    }
    const last = i === n - 1;
    const label = last ? "Today" : n <= 7 ? WEEKDAY.format(from) : (n - 1 - i) % 5 === 0 ? SHORT_DAY.format(from) : "";
    return { label, title: last ? "Today" : LONG_DAY.format(from) };
  });
}

/** The end of an axis: a round number at or above the highest value. */
export function roundUp(most: number): number {
  if (most <= 0) return 1;
  const unit = 10 ** Math.floor(Math.log10(most));
  return unit * ([1, 2, 4, 6, 8, 10].find((x) => x * unit >= most * 0.999) ?? 10);
}

const TIMES = [1, 2, 4, 10, 20, 40, 100, 200, 400].concat(
  [1, 2, 4, 10, 20, 40, 60, 120, 240, 360, 600, 1200, 1800, 2400, 3600, 4800, 7200, 10800, 14400, 28800, 43200, 86400].map((s) => s * 1000),
);
/** The same for milliseconds, where 60 seconds are rounder than 80. */
export const roundTime = (most: number) => TIMES.find((x) => x >= most) ?? roundUp(most);

// -- when to warn --------------------------------------------------------------------------------
export interface LimitText {
  key: string;
  title: string;
  text: string;
  value: (n: number) => string;
}

export const LIMITS = (places: number): LimitText[] => [
  { key: "disk_days", title: "The disk is full in less than", text: "If it goes on filling up as in the last 30 days", value: (n) => `${n} days` },
  { key: "model_slower", title: "A model answers slower than usual", text: "p50 of the last 15 minutes, against the last 30 days", value: (n) => `${n} times` },
  { key: "still_minutes", title: "An investigation shows no step for", text: "It works on, but nobody sees that anything happens", value: (n) => `${n} minutes` },
  { key: "wait_minutes", title: "An investigation waits for a free place for", text: `All ${places} places are busy`, value: (n) => (n === 120 ? "2 hours" : `${n} minutes`) },
  { key: "failed_in_an_hour", title: "So many investigations fail in one hour", text: "Whatever the reason is", value: String },
  { key: "page_seconds", title: "The pages of LUMINA need longer than", text: "p95 of the last 15 minutes", value: (n) => count(n, "second") },
  { key: "memory_percent", title: "The memory of the server is used by more than", text: "For 15 minutes or longer", value: (n) => `${n} %` },
  { key: "backup_days", title: "The last backup of the database is older than", text: "LUMINA looks into its folder for backups", value: (n) => (n ? count(n, "day") : "Never warn") },
];

export const sameLimits = (a: HealthLimits, b: HealthLimits) => Object.keys(a).every((k) => a[k] === b[k]);
