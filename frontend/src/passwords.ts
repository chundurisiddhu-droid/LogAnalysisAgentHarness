export const MIN_PASSWORD = 10;

// 32 characters that nobody mixes up when they read or type them (no l, o, 0 or 1).
const CHARACTERS = "abcdefghijkmnpqrstuvwxyz23456789";

/** A first password for someone, such as "kf7m-9qxw-tb3r". They replace it when they sign in. */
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
