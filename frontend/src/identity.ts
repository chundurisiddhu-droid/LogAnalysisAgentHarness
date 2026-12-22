// The typed name (no login, F-21) lives in localStorage so this browser remembers it.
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

export function getUserName(): string | null {
  return localStorage.getItem(NAME_KEY);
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

export function useAdminToken(): string | null {
  return useSyncExternalStore(subscribe, getAdminToken);
}

export function useGraphToken(project: string): string | null {
  return useSyncExternalStore(subscribe, () => getGraphToken(project));
}
