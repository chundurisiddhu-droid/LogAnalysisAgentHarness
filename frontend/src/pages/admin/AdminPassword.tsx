import { useState, type FormEvent } from "react";
import { adminApi } from "../../api";
import { setAdminToken } from "../../identity";

export function AdminPassword() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const mismatch = again.length > 0 && next !== again;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await adminApi.changePassword(current, next);
      setAdminToken(null); // every sign-in ends, this one too
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Admin password</h1>
          <p>
            Changing it signs every admin out, you too. If it's lost, reset it on the server with{" "}
            <code>lumina set-admin-password</code>.
          </p>
        </div>
      </div>
      <form className="card" style={{ maxWidth: 460, gap: 14 }} onSubmit={submit}>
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
        <label className="field">
          New password
          <input
            type="password"
            value={next}
            onChange={(e) => setNext(e.target.value)}
            autoComplete="new-password"
            minLength={10}
            required
          />
          <span className="hint">At least 10 characters.</span>
        </label>
        <label className="field">
          New password again
          <input
            type="password"
            value={again}
            onChange={(e) => setAgain(e.target.value)}
            autoComplete="new-password"
            required
          />
          {mismatch && <span className="error">The two new passwords are different.</span>}
        </label>
        {error && <div className="error">{error}</div>}
        <div>
          <button className="btn pri" type="submit" disabled={busy || mismatch || next.length < 10}>
            Change password
          </button>
        </div>
      </form>
    </>
  );
}
