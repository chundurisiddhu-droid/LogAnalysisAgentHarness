import type { SetupPage } from "../../api";

/** What is wrong with the files, or with the file at ``path``. */
export function Problems({ page, path }: { page: SetupPage; path?: string }) {
  const list = (page.contents?.problems ?? []).filter(
    (p) => path === undefined || p.path === path || (p.path.endsWith("/") && path.startsWith(p.path)),
  );
  if (!list.length) return null;
  return (
    <ul className="as-problems">
      {list.map((p, i) => (
        <li key={i} className={p.level}>
          <span className={`tag ${p.level === "error" ? "fail" : "warn"}`}>
            {p.level === "error" ? "Fix" : "Note"}
          </span>
          {path === undefined && <span className="mono">{p.path}</span>} {p.message}
        </li>
      ))}
    </ul>
  );
}
