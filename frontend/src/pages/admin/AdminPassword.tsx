import { useState, type FormEvent } from "react";
import { adminApi } from "../../api";
import { setAdminToken, useCompany } from "../../identity";

export function AdminPassword() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const byName = useCompany()?.admin === true;
  const mismatch = again.length > 0 && next !== again;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await adminApi.changePassword(current, next);
      setAdminToken(null); // every sign-in with the password ends, this one too
      for (const set of [setCurrent, setNext, setAgain]) set("");
      setDone(true);
      setBusy(false);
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
            {byName
              ? "You don't need it: you are LUMINA Admin by name. It opens LUMINA Admin on the day the company sign-in is down. Changing it ends every sign-in that was made with it."
              : "Changing it signs every admin out, you too."}{" "}
            If it's lost, reset it on the server with{" "}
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
        {done && !error && <span className="tag ok">Changed</span>}
        <div>
          <button className="btn pri" type="submit" disabled={busy || mismatch || next.length < 10}>
            Change password
          </button>
        </div>
      </form>
    </>
  );
}
