// Company sign-in (SSO, F-37) in the browser. The sign-in itself is a cookie that no script can read;
// this asks the server who it belongs to, and holds requests back while someone signs in again.

import {
  getCompany,
  getLogin,
  keepLogin,
  setCompany,
  setLogin,
  setLuminaAdmins,
  type Login,
  type Role,
} from "./identity";

const KNOWN_KEY = "lumina.companySignIn"; // it was on the last time this browser asked
const TRIED_KEY = "lumina.signInTried"; // when this tab last went to the company's page
const COMPANY_OUT_KEY = "lumina.companySignOut";
const CHANNEL = "lumina.signIn";
export const SIGNED_OUT = "/signed-out";
export const SIGNED_IN = "/signed-in";

/** Was it on the last time? Then the pages wait for the answer instead of showing a typed name. */
export function companyExpected(): boolean {
  return localStorage.getItem(KNOWN_KEY) === "1";
}

let asking: Promise<boolean> | null = null;

/** Ask the server whether company sign-in is on, who is signed in here, and what they look after now:
 * roles come and go. False: no answer. */
export function askCompany(): Promise<boolean> {
  asking ??= ask().finally(() => {
    asking = null;
  });
  return asking;
}

async function ask(): Promise<boolean> {
  const before = getCompany();
  let now: {
    company?: boolean;
    name?: string | null;
    email?: string;
    admin?: boolean;
    limited?: boolean;
    address?: string;
    roles?: Role[];
    login?: Omit<Login, "token"> | null;
    lumina_admins?: string[];
  };
  const token = getLogin()?.token;
  try {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (token) headers.Authorization = `Bearer ${token}`;
    const res = await fetch("/api/v1/auth/session", { headers });
    if (!res.ok) throw new Error();
    now = await res.json();
  } catch {
    if (before === undefined) setCompany(null); // the pages say what is wrong
    return false;
  }
  if (token && now.login !== undefined && getLogin()?.token === token) {
    if (now.login) keepLogin(now.login, token);
    else setLogin(null);
  }
  setLuminaAdmins(now.lumina_admins ?? []);
  if (now.company !== true) {
    localStorage.removeItem(KNOWN_KEY);
    setCompany(null);
    release();
    return true;
  }
  localStorage.setItem(KNOWN_KEY, "1");
  const name = now.name ?? null;
  // Someone who had LUMINA open keeps their pages, below the dialog that asks to sign in again.
  const ended = !name && (before === null || Boolean(before?.name) || Boolean(before?.ended));
  setCompany({
    name,
    email: now.email ?? "",
    admin: now.admin === true,
    limited: now.limited === true,
    roles: now.roles ?? [],
    address: now.address ?? "",
    ended,
  });
  if (name) release();
  return true;
}

// --- Signing in again without losing what is on the page -----------------------------------------

let wait: { until: Promise<void>; go: () => void } | null = null;

function release() {
  wait?.go();
  wait = null;
}

/** Resolves at once, or when someone whose sign-in ended has signed in again. */
export function signedInAgain(): Promise<void> {
  if (!getCompany()?.ended) return Promise.resolve();
  if (!wait) {
    let go = () => {};
    const until = new Promise<void>((resolve) => {
      go = resolve;
    });
    wait = { until, go };
  }
  return wait.until;
}

/** The server asked for a company sign-in. Waits until there is one. True: send the request again. */
export async function signInMissing(): Promise<boolean> {
  const now = getCompany();
  if (now && !now.name && !now.ended) return false; // only the password was used, and has ended
  if (!(await askCompany())) return false;
  await signedInAgain();
  return getCompany() === null || Boolean(getCompany()?.name);
}

/** Sign in again in a new tab, so that this one stays as it is. */
export function signInInNewTab() {
  window.open(startUrl(SIGNED_IN), "_blank");
}

/** Call it when this tab may have a sign-in again. Returns how to stop listening. */
export function onSignedIn(listener: () => void): () => void {
  const channel = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel(CHANNEL);
  if (channel) channel.onmessage = listener;
  window.addEventListener("focus", listener);
  return () => {
    channel?.close();
    window.removeEventListener("focus", listener);
  };
}

/** Tell the other tabs of this browser. */
export function announceSignedIn() {
  if (typeof BroadcastChannel === "undefined") return;
  const channel = new BroadcastChannel(CHANNEL);
  channel.postMessage("signed in");
  channel.close();
}

// --- To the company's sign-in page and back ------------------------------------------------------

export function startUrl(to: string): string {
  const address = getCompany()?.address ?? "";
  return `${address}/api/v1/auth/sign-in?to=${encodeURIComponent(to)}`;
}

export function goSignIn(to: string) {
  sessionStorage.setItem(TRIED_KEY, String(Date.now()));
  sessionStorage.removeItem(COMPANY_OUT_KEY);
  window.location.assign(startUrl(to));
}

/** This tab was at the company's page a moment ago and still has no sign-in: going there again by
 * itself would never end. */
export function justTried(): boolean {
  return Date.now() - Number(sessionStorage.getItem(TRIED_KEY) ?? 0) < 30_000;
}

export async function signOut() {
  const res = await fetch("/api/v1/auth/sign-out", { method: "POST", headers: { "X-Lumina-Web": "1" } });
  const { company_url } = (await res.json().catch(() => ({}))) as { company_url?: string };
  if (company_url) sessionStorage.setItem(COMPANY_OUT_KEY, company_url);
  window.location.assign(SIGNED_OUT);
}

/** The page that ends the company's own sign-in too, right after signing out of LUMINA. */
export function companySignOutUrl(): string | null {
  return sessionStorage.getItem(COMPANY_OUT_KEY);
}
