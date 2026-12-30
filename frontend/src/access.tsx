// Project access (F-56): with it on, people open only the projects they were given access to. This
// keeps what they may open, and what became of their requests, for every page.

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { accessApi, type AccessAdmin, type AccessProject, type AccessState } from "./api";
import { askCompany } from "./companySignIn";
import { getCompany, useCompany } from "./identity";

const EVERY = 15_000;

interface Access {
  /** null: this person opens every project, or the answer isn't there yet. */
  state: AccessState | null;
  /** The first answer is still missing. */
  loading: boolean;
  error: string | null;
  /** Ask now, after something changed. */
  reload: () => Promise<void>;
  /** What a request to the server gave back. */
  take: (state: AccessState) => void;
}

const AccessContext = createContext<Access>({
  state: null,
  loading: false,
  error: null,
  reload: () => Promise.resolve(),
  take: () => undefined,
});

export const useAccess = () => useContext(AccessContext);

export function AccessProvider({ children }: { children: ReactNode }) {
  const company = useCompany();
  const who = company?.limited && company.name ? `${company.name} ${company.email}` : null;
  const [kept, setKept] = useState<{ who: string | null; state: AccessState } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const take = useCallback((state: AccessState) => {
    const now = getCompany();
    setKept({ who: now?.name ? `${now.name} ${now.email}` : null, state });
    setError(null);
    if (!state.on || state.everything) void askCompany(); // switched off, or they are a LUMINA Admin now
  }, []);
  const reload = useCallback(
    () => accessApi.mine().then(take, (e: Error) => setError(e.message)),
    [take],
  );

  useEffect(() => {
    if (!who) return;
    void reload();
    const timer = window.setInterval(() => void reload(), EVERY);
    return () => window.clearInterval(timer);
  }, [who, reload]);

  // Whoever isn't limited asks nothing. LUMINA Admins can switch it on while a page is open.
  const name = company?.name;
  useEffect(() => {
    if (!name) return;
    const again = () => void askCompany();
    window.addEventListener("focus", again);
    return () => window.removeEventListener("focus", again);
  }, [name]);

  const value = useMemo(() => {
    const state = who && kept?.who === who && kept.state.on && !kept.state.everything ? kept.state : null;
    return { state, loading: Boolean(who) && !state && !error, error, reload, take };
  }, [who, kept, error, reload, take]);
  return <AccessContext.Provider value={value}>{children}</AccessContext.Provider>;
}

const OR = new Intl.ListFormat("en-GB", { type: "disjunction" });

/** "Asha Rao or Ben Adler decides.", as a sentence of its own. */
export function whoDecides(admins: AccessAdmin[]): string {
  const names = admins.map((a) => a.name);
  if (!names.length) return "It has no Project Admin yet, so a LUMINA Admin decides.";
  if (names.length > 3) names.splice(2, names.length, `one of ${admins.length - 2} others`);
  return `${OR.format(names)} decides.`;
}

/** An e-mail to whoever decides, in the person's own mail program. LUMINA sends none (F-56). null:
 * their addresses aren't known. */
export function mailTo(project: AccessProject, state: AccessState, name: string): string | null {
  const alone = !project.admins.length;
  const to = (alone ? state.lumina_admins : project.admins).map((a) => a.email).filter(Boolean);
  if (!to.length) return null;
  const lumina = getCompany()?.address || window.location.origin;
  const page = alone ? "/admin/people/requests" : `/people/${project.key}`;
  const subject = `Access to ${project.name} in LUMINA`;
  const body = `Hello,\n\nI asked for access to ${project.name} in LUMINA. You can answer here:\n${lumina}${page}\n\n${name}`;
  const address = (a: string) => encodeURIComponent(a).replace("%40", "@");
  return `mailto:${to.map(address).join(",")}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
}
