import { useEffect } from "react";
import { askCompany, onSignedIn, signInInNewTab } from "../companySignIn";
import { useCompany } from "../identity";
import { Dialog } from "./Dialog";

/** Over LUMINA's pages when the company sign-in has ended. They stay as they are, with everything that
 * was typed, and go on when the person has signed in again in another tab. */
export function SignInAgain() {
  const company = useCompany();
  const ended = Boolean(company?.ended);
  useEffect(() => {
    if (ended) return onSignedIn(() => void askCompany());
  }, [ended]);
  if (!ended) return null;
  return (
    <Dialog title="Please sign in again" onClose={() => undefined}>
      <p className="csi-again">
        LUMINA needs a new sign-in with your company account. This page stays as it is, also what you have
        typed, and goes on when you are back.
      </p>
      <div className="dlg-actions">
        <button className="btn-red" onClick={signInInNewTab}>
          Sign in (opens a new tab)
        </button>
      </div>
    </Dialog>
  );
}
