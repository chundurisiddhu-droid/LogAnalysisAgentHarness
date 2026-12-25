// Small display helpers.

export function fmtBytes(n: number | null | undefined): string {
  if (n == null) return "size unknown";
  const gb = n / 1024 ** 3;
  if (gb >= 1) return `${gb.toFixed(2)} GB`;
  const mb = n / 1024 ** 2;
  if (mb >= 10) return `${Math.round(mb)} MB`;
  if (mb >= 1) return `${mb.toFixed(1)} MB`;
  const kb = n / 1024;
  if (kb >= 1) return `${kb.toFixed(kb >= 10 ? 0 : 1)} KB`;
  return `${n} B`;
}

const DAY = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short" });
const DATE = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", year: "numeric" });
const TIME = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" });

export function fmtDate(iso: string | null | undefined): string {
  return iso ? DATE.format(new Date(iso)) : "";
}

/** "Today 18:02", "Yesterday 09:30" or "15 Dec 14:12". */
export function fmtWhen(iso: string | null | undefined, now = new Date()): string {
  if (!iso) return "";
  const d = new Date(iso);
  const days = Math.floor(
    (new Date(now.toDateString()).getTime() - new Date(d.toDateString()).getTime()) / 86_400_000,
  );
  const time = TIME.format(d);
  if (days === 0) return `Today ${time}`;
  if (days === 1) return `Yesterday ${time}`;
  return `${DAY.format(d)} ${time}`;
}

/** The same in the middle of a sentence: "today 18:02". */
export const inText = (iso: string | null | undefined): string =>
  fmtWhen(iso).replace(/^(Today|Yesterday)/, (day) => day.toLowerCase());

export function minutesAgo(iso: string, now = Date.now()): string {
  const m = Math.max(0, Math.round((now - new Date(iso).getTime()) / 60_000));
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  return `${h} h ago`;
}

/** A date without a time ("2026-12-12") as "12 Dec 2026", with no time-zone shift. */
export function fmtDay(isoDate: string | null | undefined): string {
  if (!isoDate) return "";
  const [y, m, d] = isoDate.slice(0, 10).split("-").map(Number);
  return DATE.format(new Date(y, m - 1, d));
}

export function fmtCount(n: number | null | undefined): string {
  return n == null ? "–" : n.toLocaleString("en-GB");
}

/** "3 investigations", "1 investigation". */
export function count(n: number, one: string, many = `${one}s`): string {
  return `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;
}

/** At most n letters, the last one "…" if some are missing. */
export function shorten(text: string, n: number): string {
  return text.length > n ? `${text.slice(0, n - 1)}…` : text;
}
