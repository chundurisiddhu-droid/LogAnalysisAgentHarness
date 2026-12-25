import { useEffect, useState, type ReactNode } from "react";
import { Link, Navigate, useLocation, useSearchParams } from "react-router-dom";
import { Logo } from "../components/Logo";
import { announceSignedIn, companySignOutUrl, goSignIn, justTried } from "../companySignIn";
import { useCompany } from "../identity";

/** What went wrong at the company's sign-in page, for the person who came back from it. */
const PROBLEMS: Record<string, string> = {
  expired: "That took longer than 10 minutes, or it was started in another browser. Please sign in again.",
  refused:
    "Your company's sign-in service didn't let you in. If you need LUMINA, ask your IT team for access to it.",
  unreachable: "LUMINA can't reach your company's sign-in service right now. Try again in a few minutes.",
  failed:
    "The sign-in didn't work. Try once more. If it fails again, tell the LUMINA Admin: the reason is in LUMINA's log.",
  blocked: "Your access to LUMINA is blocked. The LUMINA Admin can open it again.",
  cookies:
    "You came back from your company's sign-in, but this browser didn't keep it. LUMINA needs cookies: allow them for this address.",
};

function Frame({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="csi">
      <section className="card-form">
        <span className="csi-brand">
          <Logo size={44} />
          <b>LUMINA</b>
        </span>
        <h2>{title}</h2>
        {children}
      </section>
      <p className="csi-foot">
        <Link to="/admin">LUMINA Admin</Link> also opens with an ID and a password.
      </p>
    </main>
  );
}

function SignInButton({ to, children }: { to: string; children: ReactNode }) {
  return (
    <button className="btn-red btn-wide" onClick={() => goSignIn(to)}>
      {children}
    </button>
  );
}

/** Any page, for someone who isn't signed in: straight on to the company's page, which most people
 * pass without typing anything, and then back here. */
export function SignInPage() {
  const { pathname, search, hash } = useLocation();
  const to = pathname + search + hash;
  const [stopped] = useState(justTried);

  useEffect(() => {
    if (!stopped) goSignIn(to);
  }, [stopped, to]);

  if (!stopped) {
    return (
      <Frame title="Opening your company's sign-in page…">
        <p>You come back to this page of LUMINA afterwards.</p>
      </Frame>
    );
  }
  return (
    <Frame title="Sign in to LUMINA">
      <p>{PROBLEMS.cookies}</p>
      <SignInButton to={to}>Sign in with your company account</SignInButton>
    </Frame>
  );
}

/** /signed-out: after signing out, and after a sign-in that didn't work. */
export function SignedOutPage() {
  const company = useCompany();
  const [params] = useSearchParams();
  const problem = params.get("problem");
  const to = params.get("to") ?? "/";
  const companyOut = companySignOutUrl();
  if (!company || company.name) return <Navigate to={to.startsWith("/") ? to : "/"} replace />;
  if (problem) {
    return (
      <Frame title="You are not signed in">
        <p role="alert">{PROBLEMS[problem] ?? PROBLEMS.failed}</p>
        <SignInButton to={to}>Sign in with your company account</SignInButton>
      </Frame>
    );
  }
  return (
    <Frame title="You are signed out of LUMINA">
      <p>
        Your company account may still be signed in for other applications.
        {companyOut && (
          <>
            {" "}
            On a computer that others use, <a href={companyOut}>sign out of it too</a>.
          </>
        )}
      </p>
      <SignInButton to="/">Sign in again</SignInButton>
    </Frame>
  );
}

/** /signed-in: the tab that was opened to sign in again. It has done its job and closes. */
export function SignedInPage() {
  const company = useCompany();
  const done = Boolean(company?.name);
  useEffect(() => {
    if (!done) return;
    announceSignedIn();
    window.close();
  }, [done]);
  if (company && !done) return <SignInPage />;
  return (
    <Frame title="You are signed in again">
      <p>
        Go back to the tab where you were: everything is still there. You can close this one, or{" "}
        <Link to="/">open LUMINA here</Link>.
      </p>
    </Frame>
  );
}
