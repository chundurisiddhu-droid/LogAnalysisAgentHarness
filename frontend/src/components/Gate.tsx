import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Login } from "../identity";
import { Logo } from "./Logo";

/** Stands in front of a page that not everyone may open: what it is, and (as children) how to get in. */
export function Gate({
  title,
  about,
  home = "/",
  back,
  children,
}: {
  title: string;
  about: string;
  /** Where the logo leads. */
  home?: string;
  back: { to: string; text: string };
  children: ReactNode;
}) {
  return (
    <div className="adm-login">
      <header>
        <Link to={home} className="adm-brand">
          <Logo size={30} />
          LUMINA
        </Link>
        <Link to={back.to}>{back.text}</Link>
      </header>
      <div className="wrap">
        <section>
          <Logo size={72} />
          <div>
            <h1>{title}</h1>
            <p>{about}</p>
          </div>
          {children}
        </section>
      </div>
    </div>
  );
}

/** The pages that someone's roles do open, on one that they don't. */
export function YourPages({ login }: { login: Login }) {
  if (login.roles.length === 0) return null;
  return (
    <div>
      <p>Your ID opens:</p>
      <ul className="gate-pages">
        {login.roles.map((r) => (
          <li key={r.project_key}>
            {r.project_name}: <Link to={`/graphs/${r.project_key}`}>Code graph</Link>
            {r.role === "project_admin" && (
              <>
                , <Link to={`/manage/${r.project_key}`}>Skills and instructions</Link>,{" "}
                <Link to={`/feedback/${r.project_key}`}>Root cause feedback</Link>
              </>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
