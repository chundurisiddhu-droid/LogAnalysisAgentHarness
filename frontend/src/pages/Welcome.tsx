import { useState, type FormEvent } from "react";
import { Link, useLocation } from "react-router-dom";
import { Logo } from "../components/Logo";
import { Release } from "../components/Release";
import { cleanName, setUserName } from "../identity";
import { loginUrl } from "../roles";

/** Name entry. There's no login (F-21): the name is remembered by this browser. Whoever has an ID types
 * none: it brings theirs. */
export function Welcome() {
  const { pathname, search, hash } = useLocation();
  const [name, setName] = useState("");
  const clean = cleanName(name);
  const tooLong = clean.length > 80;

  function submit(e: FormEvent) {
    e.preventDefault();
    if (clean && !tooLong) setUserName(clean);
  }

  return (
    <div className="welcome">
      <section className="welcome-l">
        <div className="welcome-brand" style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <Logo size={64} />
          <span>
            <b style={{ display: "block", fontSize: 24, letterSpacing: ".02em", lineHeight: 1 }}>
              LUMINA
            </b>
            <small className="mono" style={{ display: "block", fontSize: 13, color: "#4a4a4a" }}>
              Analysis workbench
            </small>
          </span>
        </div>
        <div style={{ maxWidth: 520 }}>
          <h1>Find the root cause once. Share it with everyone.</h1>
          <p>
            LUMINA reads a ticket's logs, matches them with the project's code graph and writes a
            report with the evidence. Everyone in the company can open it, ask follow-up questions
            and build on it.
          </p>
        </div>
        <ol>
          <li>
            <span className="n">1</span>
            <span>
              <strong>Pick a project and a ticket.</strong> LUMINA fetches the description,
              attachments and comments from Jira or RTC.
            </span>
          </li>
          <li>
            <span className="n">2</span>
            <span>
              <strong>Choose the logs.</strong> Look inside archives and tick only the files that
              matter.
            </span>
          </li>
          <li>
            <span className="n">3</span>
            <span>
              <strong>Watch the agent work.</strong> Follow every step live, answer its questions in
              the chat, and get report v1, v2 and so on.
            </span>
          </li>
        </ol>
      </section>
      <section className="welcome-r">
        <div className="en-two">
          <form className="card-form" onSubmit={submit}>
            <div>
              <h2>What's your name?</h2>
              <p>
                Your name is shown on the investigations you start and the messages you send. This browser
                remembers it, and you can change it at the top of every page.
              </p>
            </div>
            <label className="field">
              Your name
              <input
                autoFocus
                value={name}
                onChange={(e) => setName(e.target.value)}
                autoComplete="name"
                placeholder="First and last name"
                maxLength={120}
              />
              {tooLong && <span className="error">Use at most 80 characters.</span>}
            </label>
            <button className="btn-red btn-wide" type="submit" disabled={!clean || tooLong}>
              Continue to LUMINA
            </button>
            <Release />
          </form>
          <section className="en-door" aria-label="For people with an ID">
            <div>
              <b>Do you look after a project, or LUMINA?</b>
              <p>Then you have an ID. You don't need to type a name.</p>
            </div>
            <Link className="ebtn" to={loginUrl(pathname + search + hash)}>
              Admin login
            </Link>
          </section>
        </div>
      </section>
    </div>
  );
}
