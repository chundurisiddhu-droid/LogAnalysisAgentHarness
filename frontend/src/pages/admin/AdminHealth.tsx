import { useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { adminApi, healthApi, type HealthDays, type HealthFilter } from "../../api";
import { Failures } from "../../components/health/Failures";
import { Now } from "../../components/health/Now";
import { Numbers } from "../../components/health/Numbers";
import { PartDialog } from "../../components/health/PartDialog";
import { Times } from "../../components/health/Times";
import { WarnDialog } from "../../components/health/WarnDialog";
import { usePolled } from "../../components/health/bits";
import { Tabs } from "../../components/Tabs";
import { inText } from "../../format";
import { HEALTH, PERIODS, verdict } from "../../health";
import { useAsync } from "../../useAsync";
import { useAdminHome } from "./AdminLayout";

const DAYS = Object.keys(PERIODS) as HealthDays[];

/** /admin/health: does LUMINA work, what failed, and how long does everything take? (F-50) */
export function AdminHealth() {
  const { tab = "now" } = useParams();
  const [search, setSearch] = useSearchParams();
  const now = usePolled(healthApi.now, [], 30);
  const home = useAdminHome();
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [limits, setLimits] = useState(false);
  const [short, setShort] = useState("");
  const parts = now.data?.parts ?? [];
  const part = parts.find((p) => p.id === search.get("part"));

  const reload = () => {
    now.reload();
    home.reload();
  };
  const set = (values: Record<string, string>) => {
    const next = new URLSearchParams(search);
    for (const [key, value] of Object.entries(values)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setSearch(next, { replace: true });
  };

  async function check() {
    setChecking(true);
    setError(null);
    try {
      await healthApi.check();
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setChecking(false);
    }
  }

  const days = DAYS.find((d) => d === search.get("days")) ?? "7";
  const filter: HealthFilter = { days, project: search.get("project") ?? "" };
  // The time and the project stay when someone goes to another tab.
  const kept = new URLSearchParams({ days, ...(filter.project ? { project: filter.project } : {}) });

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Health</h1>
          <p>{now.data ? verdict(parts) : " "}</p>
        </div>
        <div className="hth-acts">
          <span className="muted" role="status">
            {now.data && (now.data.checked_at ? `Checked ${inText(now.data.checked_at)}` : "Not checked yet")}
          </span>
          <button className="btn" disabled={checking} onClick={() => void check()}>
            {checking ? "Checking…" : "Check now"}
          </button>
          <button className="btn" disabled={!now.data} onClick={() => setLimits(true)}>
            When to warn
          </button>
        </div>
      </div>
      <Tabs
        label="Parts of Health"
        tabs={[
          { to: HEALTH, name: "Now", count: parts.filter((p) => p.state === "fail" || p.state === "warn").length },
          { to: `${HEALTH}/failed?${kept}`, name: "What failed" },
          { to: `${HEALTH}/times?${kept}`, name: "How long it takes" },
          { to: `${HEALTH}/numbers?${kept}`, name: "All numbers" },
        ]}
      />
      {(error ?? now.error) && <div className="error">{error ?? now.error}</div>}
      {tab === "now" ? (
        now.data && <Now now={now.data} open={(id) => set({ part: id })} reload={reload} />
      ) : (
        <>
          <Filters filter={filter} set={set} short={short} />
          {tab === "numbers" ? (
            <Numbers filter={filter} row={search.get("row") ?? ""} pick={(row) => set({ row })} />
          ) : (
            <div className="adm-scroll">
              {tab === "failed" ? <Failures filter={filter} parts={parts} say={setShort} /> : <Times filter={filter} />}
            </div>
          )}
        </>
      )}
      {part && <PartDialog key={part.id} part={part} reload={reload} onClose={() => set({ part: "" })} />}
      {limits && now.data && (
        <WarnDialog
          places={now.data.places}
          onClose={() => setLimits(false)}
          onSaved={() => {
            setLimits(false);
            reload();
          }}
        />
      )}
    </>
  );
}

function Filters({
  filter,
  set,
  short,
}: {
  filter: HealthFilter;
  set: (values: Record<string, string>) => void;
  short: string;
}) {
  const projects = useAsync(() => adminApi.projects());
  return (
    <div className="hth-filt">
      <div className="hth-seg" role="group" aria-label="Period">
        {DAYS.map((d) => (
          <button key={d} aria-pressed={filter.days === d} onClick={() => set({ days: d })}>
            {PERIODS[d].name}
          </button>
        ))}
      </div>
      <select aria-label="Project" value={filter.project} onChange={(e) => set({ project: e.target.value })}>
        <option value="">All projects</option>
        {(projects.data ?? []).map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
      <p role="status">{short}</p>
    </div>
  );
}
