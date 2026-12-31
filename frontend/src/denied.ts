// The server said that something belongs to a project which the person has no access to (F-56). The
// page about it then gives way to one where they ask for the project: see pages/AskForAccess.tsx.

import { useSyncExternalStore } from "react";

export interface NamedProject {
  key: string;
  name: string;
}

/** The addresses of the API that were refused, without what is behind a "?". */
let denied: ReadonlyMap<string, NamedProject> = new Map();
const listeners = new Set<() => void>();

function set(now: typeof denied) {
  denied = now;
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** What a page is about: an investigation, a chat of the skill builder, or a project. */
function about(pathname: string): string | undefined {
  const [, place, first, second] = pathname.split("/");
  return place === "skill-builder" ? second : first;
}

/** Whether a request was for what the page is about. An open page asks for other things as well, such
 * as an investigation that is starting, and those don't close it. */
function belongs(address: string, pathname: string): boolean {
  const it = about(pathname);
  return Boolean(it) && address.split("/").includes(it!);
}

export function noteNoAccess(project: NamedProject, address: string) {
  set(new Map(denied).set(address.split("?")[0], project));
}

/** Try the page again. */
export function forgetNoAccess(pathname: string) {
  set(new Map([...denied].filter(([address]) => !belongs(address, pathname))));
}

/** The project that this page belongs to, when the person can't open it. */
export function useNoAccess(pathname: string): NamedProject | null {
  const now = useSyncExternalStore(subscribe, () => denied);
  return [...now].find(([address]) => belongs(address, pathname))?.[1] ?? null;
}
