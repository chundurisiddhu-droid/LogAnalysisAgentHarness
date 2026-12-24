// The typed name (no login, F-21) lives in localStorage so this browser remembers it. When company
// sign-in is on (F-37), the name comes from the company account instead: see companySignIn.ts.
// The LUMINA Admin token lives in sessionStorage, so it ends when the tab closes.
// A Graph Manager's token is kept the same way, one per project.

import { useSyncExternalStore } from "react";

const NAME_KEY = "lumina.userName";
const TOKEN_KEY = "lumina.adminToken";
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
  /** They have the role LUMINA Admin, so its pages open without the password. */
  admin: boolean;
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

export function getAdminToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setAdminToken(token: string | null) {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
  emit();
}

const graphKey = (project: string) => `lumina.graphToken.${project}`;

export function getGraphToken(project: string): string | null {
  return sessionStorage.getItem(graphKey(project));
}

export function setGraphToken(project: string, token: string | null) {
  if (token) sessionStorage.setItem(graphKey(project), token);
  else sessionStorage.removeItem(graphKey(project));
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

export function useAdminToken(): string | null {
  return useSyncExternalStore(subscribe, getAdminToken);
}

/** May this browser do what only the LUMINA Admin may: by name, or with the password? */
export function useIsAdmin(): boolean {
  return useSyncExternalStore(subscribe, () => getAdminToken() !== null || company?.admin === true);
}

export function useGraphToken(project: string): string | null {
  return useSyncExternalStore(subscribe, () => getGraphToken(project));
}
