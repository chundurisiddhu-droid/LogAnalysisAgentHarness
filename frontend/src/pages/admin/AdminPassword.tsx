import { Link } from "react-router-dom";
import { PasswordForm } from "../../components/PasswordForm";
import { useLogin } from "../../identity";

/** /admin/password: change one's own password. */
export function AdminPassword() {
  const login = useLogin();
  return (
    <>
      <div className="adm-head">
        <div>
          <h1>My password</h1>
          <p>
            {!login ? (
              <>
                You are signed in with your company account, so you have no password in LUMINA. For the day that
                sign-in is down, someone needs an ID and a password: a LUMINA Admin makes one on the page{" "}
                <Link to="/admin/people">People</Link>.
              </>
            ) : login.shared ? (
              <>
                Several people use your ID, <strong>{login.login_id}</strong>, so all of them need the new password.
                Better: give each their own ID on the page <Link to="/admin/people">People</Link>.
              </>
            ) : (
              <>
                For your ID, <strong>{login.login_id}</strong>. Whoever else used your password is signed out. If
                someone forgot theirs, you get a new link for them on the page <Link to="/admin/people">People</Link>.
              </>
            )}
          </p>
        </div>
      </div>
      {login && <PasswordForm className="card pw-form" />}
    </>
  );
}
