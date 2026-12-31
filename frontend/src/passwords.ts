export const MIN_PASSWORD = 10;

// 32 characters that nobody mixes up when they read or type them (no l, o, 0 or 1).
const CHARACTERS = "abcdefghijkmnpqrstuvwxyz23456789";

/** A first password for someone, such as "kf7m-9qxw-tb3r". It is in the link that
 * works once, and they replace it there. */
export function firstPassword(): string {
  const random = crypto.getRandomValues(new Uint8Array(12));
  const letters = Array.from(random, (n) => CHARACTERS[n % CHARACTERS.length]).join("");
  return letters.replace(/(.{4})(?=.)/g, "$1-");
}

/** An ID to begin with: "Meera Iyer" becomes "meera.iyer". Empty when a name has no such letters. */
export function idFor(name: string): string {
  return name
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ".")
    .replace(/^\.+|\.+$/g, "")
    .slice(0, 64);
}

/** The part of the one-time link that says who it is for: "#meera.iyer.kf7m-9qxw-tb3r". */
export const linkFor = (loginId: string, first: string) => `/start#${encodeURIComponent(loginId)}.${first}`;

/** The ID and the first password in such a link, or null. An ID can have dots, a first password has none. */
export function readLink(hash: string): { id: string; first: string } | null {
  const [, id, first] = /^#(.+)\.([^.]+)$/.exec(hash) ?? [];
  if (!id || !first) return null;
  try {
    return { id: decodeURIComponent(id), first };
  } catch {
    return null;
  }
}
