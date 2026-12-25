import { useId, useState, type FormEvent, type ReactNode } from "react";
import { loginApi } from "../api";
import { useUserName } from "../identity";
import { NewPassword } from "./PasswordForm";

/** Sign in with an ID and a password (F-40). Whoever still has the first password that a LUMINA Admin
 * made for them chooses their own before they get in. The page behind it notices the sign-in itself. */
export function LoginForm({
  go,
  sharedIds,
  children,
}: {
  /** The button, e.g. "Open the code graph". */
  go: string;
  /** From the time of one password for everyone: whoever knows it never had an ID. */
  sharedIds: string[];
  /** What else to know, below the button. */
  children?: ReactNode;
}) {
  const hint = useId();
  const name = useUserName();
  const [loginId, setLoginId] = useState("");
  const [password, setPassword] = useState("");
  const [choose, setChoose] = useState(false);
  const [own, setOwn] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (!(await loginApi.signIn(loginId, password, choose ? (own ?? undefined) : undefined))) setChoose(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (choose) {
    return (
      <form className="login" onSubmit={submit} aria-label="Choose your own password">
        <p>
          Welcome. Someone made this password for you, so choose one of your own now. Only you will know it, and
          you sign in with it from now on.
        </p>
        <NewPassword onChange={setOwn} />
        {error && <div className="error">{error}</div>}
        <button className="go" type="submit" disabled={!own || busy}>
          Save and go on
        </button>
      </form>
    );
  }
  return (
    <form className="login" onSubmit={submit} aria-label="Sign in">
      <label className="field">
        ID
        <input
          autoFocus
          value={loginId}
          onChange={(e) => setLoginId(e.target.value)}
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          aria-describedby={sharedIds.length ? hint : undefined}
        />
      </label>
      <label className="field">
        Password
        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="current-password"
        />
      </label>
      {error && <div className="error">{error}</div>}
      <button className="go" type="submit" disabled={!loginId.trim() || !password || busy}>
        {go}
      </button>
      {sharedIds.length > 0 && (
        <p className="note" id={hint}>
          No ID of your own yet? The password that several people used so far now has the ID{" "}
          {sharedIds.map((x, i) => (
            <span key={x}>
              {i > 0 && " or "}
              <code>{x}</code>
            </span>
          ))}
          . What you do with it is recorded under the name you typed, <strong>{name}</strong>.
        </p>
      )}
      {children}
    </form>
  );
}
