import type { ReactNode } from "react";
import { Logo } from "./Logo";

/** The white card of the pages in front of LUMINA: signing in, logging in with an ID, a page that isn't
 * for this person. */
export function EntranceFrame({ title, foot, children }: { title: string; foot?: ReactNode; children: ReactNode }) {
  return (
    <main className="csi">
      <section className="card-form en-card">
        <span className="csi-brand">
          <Logo size={44} />
          <b>LUMINA</b>
        </span>
        <h1>{title}</h1>
        {children}
      </section>
      {foot && <p className="csi-foot">{foot}</p>}
    </main>
  );
}
