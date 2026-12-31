// The typed name (no login, F-21) lives in localStorage so this browser remembers it. When company
// sign-in is on (F-37), the name comes from the company account instead: see companySignIn.ts.
// LUMINA Admins, Project Admins and Graph Managers sign in with an ID and a password as well (F-40).
// That sign-in lives in sessionStorage, so it ends when the tab closes.

import { useSyncExternalStore } from "react";

const NAME_KEY = "lumina.userName";
const LOGIN_KEY = "lumina.login";
const listeners = new Set<() => void>();

function emit() {
  listeners.forEach((l) => l());
}

export function cleanName(raw: string): string {
  return raw.split(/\s+/).filter(Boolean).join(" ");
}

/** The company sign-in of this browser, when it is on. ``name`` is null for someone who isn't signed in. */
export interface Company {
  name: string | null;
  email: string;
  /** They have the role LUMINA Admin, so its pages open without a login. */
  admin: boolean;
  /** Project access is on (F-56): they open only the projects they were given access to. */
  limited: boolean;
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

export function getUserName(): string | null {
  return company ? company.name : localStorage.getItem(NAME_KEY);
}

export function setUserName(name: string | null) {
  if (name) localStorage.setItem(NAME_KEY, cleanName(name));
  else localStorage.removeItem(NAME_KEY);
  emit();
}

/** Who signed in with an ID and a password in this tab, and what it opens. */
export interface Login {
  token: string;
  name: string;
  login_id: string;
  /** Several people use it (from before everyone had their own). */
  shared: boolean;
  admin: boolean;
  roles: { project_key: string; project_name: string; role: "project_admin" | "graph_manager" }[];
}

let kept: { text: string; login: Login } | undefined;

export function getLogin(): Login | null {
  const text = sessionStorage.getItem(LOGIN_KEY);
  if (!text) return null;
  // The same object as long as nothing changed, as useSyncExternalStore needs it.
  if (kept?.text !== text) kept = { text, login: JSON.parse(text) as Login };
  return kept.login;
}

export function setLogin(login: Login | null) {
  if (login) sessionStorage.setItem(LOGIN_KEY, JSON.stringify(login));
  else sessionStorage.removeItem(LOGIN_KEY);
  emit();
}

function subscribe(listener: () => void) {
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

/** May this browser do what only a LUMINA Admin may: with their login, or their company account? */
export function useIsAdmin(): boolean {
  return useSyncExternalStore(subscribe, () => getLogin()?.admin === true || company?.admin === true);
}
