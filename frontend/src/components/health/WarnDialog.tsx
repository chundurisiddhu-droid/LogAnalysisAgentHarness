import { useState } from "react";
import { healthApi, type HealthLimits } from "../../api";
import { LIMITS, sameLimits } from "../../health";
import { useAsync } from "../../useAsync";
import { Dialog } from "../Dialog";

/** From when on LUMINA warns. */
export function WarnDialog({ places, onClose, onSaved }: { places: number; onClose: () => void; onSaved: () => void }) {
  const saved = useAsync(healthApi.limits);
  const [changed, setChanged] = useState<HealthLimits>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const before = saved.data?.limits;
  const limits = before && { ...before, ...changed };

  async function save() {
    if (!limits || !before) return;
    setBusy(true);
    try {
      if (!sameLimits(limits, before)) await healthApi.saveLimits(limits);
      onSaved();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <Dialog title="When to warn" className="hth-dlg" onClose={onClose}>
      <p className="hth-lead">What doesn't work always shows. Here you choose from when on LUMINA also warns.</p>
      {limits && (
        <div className="hth-lines">
          {LIMITS(places).map((l) => (
            <label key={l.key}>
              <span>
                <b>{l.title}</b>
                <small>{l.text}</small>
              </span>
              <select value={limits[l.key]} onChange={(e) => setChanged({ ...changed, [l.key]: Number(e.target.value) })}>
                {saved.data!.choices[l.key].map((n) => (
                  <option key={n} value={n}>
                    {l.value(n)}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
      )}
      <p className="hth-note">
        Warnings show on this page, on Home and in the menu. LUMINA sends no mail. When LUMINA itself or its database is
        down, this page is down too: let the monitoring of your server ask <code>/api/v1/health</code>.
      </p>
      {(error ?? saved.error) && <div className="error">{error ?? saved.error}</div>}
      <div className="dlg-actions">
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
        <button className="btn pri" disabled={!limits || busy} onClick={() => void save()}>
          {busy ? "Saving…" : "Save"}
        </button>
      </div>
    </Dialog>
  );
}
