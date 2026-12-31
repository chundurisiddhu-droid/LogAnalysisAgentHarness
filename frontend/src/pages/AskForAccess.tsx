// The two pages of project access (F-56) for someone without the project: the first page after the
// sign-in, and the page behind a link to something in another project.

import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AskForm, AskForOne, RequestActions, RequestChip, RequestText } from "../components/AskAccess";
import { Icon } from "../components/Icon";
import { Logo } from "../components/Logo";
import { useAccess, whoDecides } from "../access";
import type { AccessProject, AccessState } from "../api";
import { askCompany, signOut } from "../companySignIn";
import { forgetNoAccess, type NamedProject } from "../denied";
import { useCompany } from "../identity";

/** What to call someone. Company accounts can have "Weiss, Dana (Berlin)" as their name. */
export function firstName(name: string): string {
  const [first, after] = name.split(",");
  const given = (after ?? first).trim().split(/\s+/)[0];
  return !given || given.endsWith(".") ? name : given;
}

/** Someone who signed in with their company account and can't open any project yet. */
export function AskPage({ state }: { state: AccessState }) {
  const company = useCompany();
  const [asking, setAsking] = useState(false);
  const mine = state.projects.filter((p) => p.request);
  const waits = mine.some((p) => p.request?.status === "waiting");
  const form = asking || !mine.length;
  const done = waits && !form;
  const step = (n: number, now: boolean) => <span className={now ? "n now" : "n"}>{n}</span>;
  return (
    <main className="welcome pa-wel">
      <section className="welcome-l">
        <div className="pa-brand">
          <Logo size={56} />
          <span>
            <b>LUMINA</b>
            <small className="mono">Analysis workbench</small>
          </span>
        </div>
        <div className="pa-hello">
          <h1>Hello {firstName(company?.name ?? "")}. One more step.</h1>
          <p>
            You are signed in with your company account. LUMINA opens project by project, so ask for the one you
            work in.
          </p>
        </div>
        <ol>
          <li>
            {done ? (
              <span className="n done">
                <Icon name="check" size={15} />
              </span>
            ) : (
              step(1, true)
            )}
            <span>
              <strong>Choose your project.</strong> Say in a few words what you need it for.
            </span>
          </li>
          <li>
            {step(2, done)}
            <span>
              <strong>Its Project Admin decides.</strong> The answer shows on this page.
            </span>
          </li>
          <li>
            {step(3, false)}
            <span>
              <strong>LUMINA opens.</strong> You see all investigations and reports of that project and can start
              your own.
            </span>
          </li>
        </ol>
      </section>
      <section className="welcome-r pa-r">
        <p className="pa-me">
          Signed in as <strong>{company?.name}</strong>
          {company?.email && `, ${company.email}`} ·{" "}
          <button type="button" className="elk" onClick={() => void signOut()}>
            sign out
          </button>
        </p>
        {form ? (
          <div className="card-form pa-card">
            <h2>Which project do you need?</h2>
            <AskForm state={state} onDone={() => setAsking(false)} onBack={mine.length ? () => setAsking(false) : undefined} />
          </div>
        ) : (
          <div className="card-form pa-card">
            <div role="status">
              <h2>{waits ? "Your request is sent" : "Your request was declined"}</h2>
              <p>
                {waits
                  ? "When the answer is yes, LUMINA opens here by itself. You can close this page: the request stays."
                  : "You can ask again, or for another project."}
              </p>
            </div>
            <div className="pa-mine">
              {mine.map((p) => (
                <div className="pa-mi" key={p.key}>
                  <div className="pa-mih">
                    <b>{p.name}</b>
                    <RequestChip project={p} />
                  </div>
                  <RequestText project={p} />
                  <RequestActions state={state} project={p} />
                </div>
              ))}
            </div>
            <div className="pa-acts">
              <button type="button" className="ebtn" onClick={() => setAsking(true)}>
                Ask for another project
              </button>
            </div>
          </div>
        )}
      </section>
    </main>
  );
}

/** For a page of a project that isn't open to the person: ask for it, or what became of the request.
 * ``it``: what opens after a yes. */
export function AskHere({ state, project, it }: { state: AccessState; project: AccessProject; it: string }) {
  const request = project.request;
  if (request?.status === "waiting")
    return (
      <>
        <p role="status">
          <b>Your request is sent.</b> {whoDecides(project.admins)} After the yes, {it} opens here by itself. You can
          also close this page and use the same link later.
        </p>
        <RequestActions state={state} project={project} />
      </>
    );
  return (
    <>
      {request ? (
        <div className="pa-no">
          <b>Your request was declined.</b>
          <RequestText project={project} />
        </div>
      ) : (
        <p>You don't have access to this project yet. {whoDecides(project.admins)}</p>
      )}
      <AskForOne key={request?.id} project={project} />
    </>
  );
}

const THINGS: Record<string, string> = {
  report: "This report",
  log: "This log",
  compare: "This comparison",
  "good-run": "This comparison",
};

/** What the address is, for a sentence. */
function thing(pathname: string): string {
  const [, place, , part] = pathname.split("/");
  if (place === "investigations") return THINGS[part ?? ""] ?? "This investigation";
  return place === "skill-builder" ? "This skill" : "This page";
}

/** Someone opened a link to something in a project that isn't theirs. It opens by itself after the
 * yes. ``pathname``: of the page that was opened. */
export function NoAccessPage({ project, pathname }: { project: NamedProject; pathname: string }) {
  const company = useCompany();
  const { state, error, reload } = useAccess();
  // What was known before the page was opened may be old: a yes, or access that was taken away.
  const [fresh, setFresh] = useState(false);
  useEffect(() => {
    void Promise.all([askCompany(), reload()]).then(() => setFresh(true));
  }, [reload]);

  const here = fresh ? state?.projects.find((p) => p.key === project.key) : undefined;
  const open = Boolean(fresh && (here?.open || (company && !company.limited)));
  useEffect(() => {
    if (open) forgetNoAccess(pathname);
  }, [open, pathname]);

  const it = thing(pathname);
  const some = state?.projects.some((p) => p.open);
  return (
    <main className="csi">
      <section className="card-form pa-card">
        <span className="csi-brand">
          <Logo size={44} />
          <b>LUMINA</b>
        </span>
        <h2>
          {it} belongs to {project.name}
        </h2>
        {here && state ? (
          <AskHere state={state} project={here} it={it.toLowerCase().replace("this", "the")} />
        ) : (
          fresh && error && <div className="error">{error}</div>
        )}
      </section>
      <p className="csi-foot">
        Signed in as {company?.name} · <Link to="/">{some ? "Open LUMINA" : "Ask for other projects too"}</Link>
      </p>
    </main>
  );
}
