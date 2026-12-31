// The typed name (no login, F-21) lives in localStorage so this browser remembers it. When company
// sign-in is on (F-37), the name comes from the company account instead: see companySignIn.ts.
// LUMINA Admins, Project Admins and Graph Managers log in with an ID and a password as well (F-40).
// That login lives in localStorage too, so it counts in every tab of this browser until it ends.

import { useSyncExternalStore } from "react";

const NAME_KEY = "lumina.userName";
const LOGIN_KEY = "lumina.login";
const listeners = new Set<() => void>();

function emit() {
  watchEnd();
  listeners.forEach((l) => l());
}

export function cleanName(raw: string): string {
  return raw.split(/\s+/).filter(Boolean).join(" ");
}

/** A project that someone looks after. */
export interface Role {
  project_key: string;
  project_name: string;
  role: "project_admin" | "graph_manager";
  /** Which LUMINA Admin gave it, and when. */
  given_by: string;
  given_at: string;
}

/** The company sign-in of this browser, when it is on. ``name`` is null for someone who isn't signed in. */
export interface Company {
  name: string | null;
  email: string;
  /** They have the role LUMINA Admin, so its pages open without a login. */
  admin: boolean;
  /** Project access is on (F-56): they open only the projects they were given access to. */
  limited: boolean;
  /** The projects they look after. */
  roles: Role[];
  /** Where LUMINA is, for the company's sign-in page: people may have opened it under another name. */
  address: string;
  /** LUMINA's pages were open when the sign-in ended (or was switched on): they stay, below a dialog. */
  ended: boolean;
}

let company: Company | null | undefined;

/** undefined: not asked yet. null: people type a name. */
export function getCompany(): Company | null | undefined {
  return company;
}

export function setCompany(now: Company | null | undefined) {
  // Asked again now and then: the pages hear of it only when something is different.
  if (JSON.stringify(now) === JSON.stringify(company)) return;
  company = now;
  emit();
}

const typedName = () => localStorage.getItem(NAME_KEY);

/** An ID of one's own brings a name. One that several people use doesn't: theirs is the typed one. */
const nameOfLogin = () => {
  const login = getLogin();
  return login && !login.shared ? login.name : null;
};

export function getUserName(): string | null {
  return company ? company.name : (nameOfLogin() ?? typedName());
}

/** What was typed here before someone logged in with an ID of their own: what they started under it
 * stays theirs. */
export function getEarlierName(): string | null {
  const now = company ? null : nameOfLogin();
  return now && typedName() !== now ? typedName() : null;
}

export function setUserName(name: string | null) {
  if (name) localStorage.setItem(NAME_KEY, cleanName(name));
  else localStorage.removeItem(NAME_KEY);
  emit();
}

/** Who logged in with an ID and a password in this browser, and what it opens. */
export interface Login {
  token: string;
  name: string;
  login_id: string;
  /** Several people use it (from before everyone had their own). */
  shared: boolean;
  admin: boolean;
  roles: Role[];
  /** When the server ends it. */
  expires_at: string;
}

let kept: { text: string; login: Login } | undefined;

const over = (login: Login) => Date.parse(login.expires_at) <= Date.now();

export function getLogin(): Login | null {
  const text = localStorage.getItem(LOGIN_KEY);
  if (!text) return null;
  // The same object as long as nothing changed, as useSyncExternalStore needs it.
  if (kept?.text !== text) kept = { text, login: JSON.parse(text) as Login };
  return over(kept.login) ? null : kept.login;
}

export function setLogin(login: Login | null) {
  const text = login && JSON.stringify(login);
  if (text === localStorage.getItem(LOGIN_KEY)) return;
  if (text) localStorage.setItem(LOGIN_KEY, text);
  else localStorage.removeItem(LOGIN_KEY);
  emit();
}

/** What the server says of a login, and nothing else of its answer. */
export function keepLogin({ name, login_id, shared, admin, roles, expires_at }: Omit<Login, "token">, token: string) {
  setLogin({ token, name, login_id, shared, admin, roles, expires_at });
}

let admins: string[] = [];

/** Whom to ask for a role: the names of the LUMINA Admins, once someone has signed in. */
export function setLuminaAdmins(names: string[]) {
  if (names.join("\n") === admins.join("\n")) return;
  admins = names;
  emit();
}

let ending: number | undefined;

/** The pages hear of it when a login ends by itself. */
function watchEnd() {
  window.clearTimeout(ending);
  const left = Date.parse(getLogin()?.expires_at ?? "") - Date.now();
  if (left > 0) ending = window.setTimeout(emit, Math.min(left + 500, 2 ** 31 - 1));
}
window.addEventListener("storage", watchEnd);

function subscribe(listener: () => void) {
  if (!listeners.size) watchEnd();
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export function useUserName(): string | null {
  return useSyncExternalStore(subscribe, getUserName);
}

export function useCompany(): Company | null | undefined {
  return useSyncExternalStore(subscribe, getCompany);
}

export function useLogin(): Login | null {
  return useSyncExternalStore(subscribe, getLogin);
}

export function useLuminaAdmins(): string[] {
  return useSyncExternalStore(subscribe, () => admins);
}

const NONE: Role[] = [];

/** The projects that whoever is here looks after: by their company account, or by their login. */
export function useMyProjects(): Role[] {
  return useSyncExternalStore(subscribe, () => (company?.name ? company.roles : getLogin()?.roles) ?? NONE);
}

/** May this browser do what only a LUMINA Admin may: with their login, or their company account? */
export function useIsAdmin(): boolean {
  return useSyncExternalStore(subscribe, () => getLogin()?.admin === true || company?.admin === true);
}
