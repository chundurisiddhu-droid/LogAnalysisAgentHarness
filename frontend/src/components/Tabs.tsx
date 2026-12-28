import { NavLink } from "react-router-dom";

export interface Tab {
  to: string;
  name: string;
  /** Something is open there. */
  dot?: boolean;
  /** How much there needs someone. */
  count?: number;
}

/** The parts of a page that each have an address of their own. */
export function Tabs({ label, tabs }: { label: string; tabs: Tab[] }) {
  return (
    <nav className="tabs" aria-label={label}>
      {tabs.map((t, i) => (
        <NavLink key={t.name} to={t.to} end={i === 0} className="tab">
          {t.name}
          {!!t.count && <span className="side-n">{t.count}</span>}
          {t.dot && <span className="tab-dot" role="img" aria-label=", something is open here" title="Something is open here" />}
        </NavLink>
      ))}
    </nav>
  );
}
