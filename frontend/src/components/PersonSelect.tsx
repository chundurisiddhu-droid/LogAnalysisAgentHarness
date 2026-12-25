import type { Person } from "../api";

/** Pick someone. Two people can have the same name, so the e-mail or the ID is there too. */
export function PersonSelect({
  people,
  value,
  onChange,
  label,
  id,
}: {
  people: Person[];
  value: string;
  onChange: (id: string) => void;
  /** For screen readers, when no visible label belongs to it. */
  label?: string;
  id?: string;
}) {
  const names = people.filter((p) => !p.blocked_at).sort((a, b) => a.name.localeCompare(b.name));
  return (
    <select id={id} aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">Choose a person</option>
      {names.map((p) => (
        <option key={p.id} value={p.id}>
          {p.name}
          {(p.email || p.login) && ` (${p.email || p.login?.login_id})`}
        </option>
      ))}
    </select>
  );
}
