import { TRACKER_LABELS, type AdminProject, type Tracker, type TrackerType } from "../api";

const TYPES: TrackerType[] = ["jira", "rtc"];

/** What the select shows for a project: its connection, or its type while it has none. */
export const trackerValue = (p: AdminProject): string => p.tracker?.id ?? p.tracker_type;

/** What a choice in the select changes in a project. */
export function trackerChange(value: string) {
  const type = TYPES.find((t) => t === value);
  return type ? { tracker_type: type, clear_tracker: true } : { tracker_id: value };
}

/** Chooses one of the Jira and RTC connections, or "connect later". */
export function TrackerSelect({
  trackers,
  value,
  onChange,
}: {
  trackers: Tracker[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} required>
      {!value && <option value="">Choose…</option>}
      {TYPES.map((type) => (
        <optgroup key={type} label={TRACKER_LABELS[type]}>
          {trackers
            .filter((t) => t.tracker_type === type)
            .map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          <option value={type}>{TRACKER_LABELS[type]}, connect later</option>
        </optgroup>
      ))}
    </select>
  );
}
