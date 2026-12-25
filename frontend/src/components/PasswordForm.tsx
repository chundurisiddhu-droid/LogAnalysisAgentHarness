import { useState, type FormEvent } from "react";
import { loginApi } from "../api";
import { MIN_PASSWORD } from "../passwords";

/** A new password, typed twice. ``onChange`` gets it once it can be used, else null. */
export function NewPassword({ onChange }: { onChange: (password: string | null) => void }) {
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");

  function change(a: string, b: string) {
    setNext(a);
    setAgain(b);
    onChange(a === b && a.length >= MIN_PASSWORD ? a : null);
  }

  return (
    <>
      <label className="field">
        New password
        <input
          type="password"
          value={next}
          onChange={(e) => change(e.target.value, again)}
          autoComplete="new-password"
          required
        />
        <span className="hint">At least {MIN_PASSWORD} characters.</span>
      </label>
      <label className="field">
        New password again
        <input
          type="password"
          value={again}
          onChange={(e) => change(next, e.target.value)}
          autoComplete="new-password"
          required
        />
        {again && next !== again && <span className="error">The two new passwords are different.</span>}
      </label>
    </>
  );
}

/** Change one's own password. They stay signed in here. */
export function PasswordForm({ className }: { className: string }) {
  const [current, setCurrent] = useState("");
  const [own, setOwn] = useState<string | null>(null);
  const [round, setRound] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!own) return;
    setBusy(true);
    setError(null);
    try {
      await loginApi.changePassword(current, own);
      setCurrent("");
      setOwn(null);
      setRound(round + 1); // empties the two fields for the new one
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className={className} onSubmit={submit} aria-label="Change your password">
      <label className="field">
        Current password
        <input
          type="password"
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
          autoComplete="current-password"
          required
        />
      </label>
      <NewPassword key={round} onChange={setOwn} />
      {error && <div className="error">{error}</div>}
      {round > 0 && !error && !current && (
        <div className="tag ok pw-done" role="status">
          Changed. You stay signed in here; everywhere else the new password is needed.
        </div>
      )}
      <div>
        <button className="btn pri" type="submit" disabled={busy || !current || !own}>
          Change password
        </button>
      </div>
    </form>
  );
}
