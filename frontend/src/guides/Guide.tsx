import { useEffect, useRef, useState, type ReactNode } from "react";
import type { GuideText } from "./read";

/** A guide: the list of its sections stays, the text next to it is read from top to bottom. */
export function Guide({ guide, before }: { guide: GuideText; before?: ReactNode }) {
  const { title, lead, sections } = guide;
  const text = useRef<HTMLElement>(null);
  const [at, setAt] = useState(sections[0].id);

  // A link to one section: the browser looked for it before the page was there.
  useEffect(() => {
    if (window.location.hash) document.getElementById(window.location.hash.slice(1))?.scrollIntoView?.();
  }, [guide]);

  // The section that is being read is marked in the list.
  useEffect(() => {
    if (!("IntersectionObserver" in window)) return;
    const seen = new Set<string>();
    const watch = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (e.isIntersecting) seen.add(e.target.id);
          else seen.delete(e.target.id);
        }
        const first = sections.find((s) => seen.has(s.id));
        if (first) setAt(first.id);
      },
      { rootMargin: "-70px 0px -55% 0px" },
    );
    text.current?.querySelectorAll("section").forEach((s) => watch.observe(s));
    return () => watch.disconnect();
  }, [sections]);

  const groups = [...new Set(sections.map((s) => s.group))];
  return (
    <div className="guide wide">
      <nav className="gd-toc" aria-label="On this page">
        {groups.map((g) => (
          <div key={g}>
            <b>{g}</b>
            {sections
              .filter((s) => s.group === g)
              .map((s) => (
                <a key={s.id} href={`#${s.id}`} aria-current={s.id === at ? "true" : undefined}>
                  {s.name}
                </a>
              ))}
          </div>
        ))}
      </nav>
      <article className="ecard gd" ref={text}>
        <header>
          {before}
          <h1>{title}</h1>
          <p className="gd-lead">{lead}</p>
          <p className="muted">
            All tickets, projects, names and results in the pictures are made up. Click a picture to make it larger.
          </p>
        </header>
        {sections.map((s) => (
          <section key={s.id} id={s.id} aria-labelledby={`${s.id}-h`}>
            <h2 id={`${s.id}-h`}>{s.name}</h2>
            {s.body}
          </section>
        ))}
      </article>
    </div>
  );
}
