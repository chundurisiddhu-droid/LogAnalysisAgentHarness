// The one page for everyone with an ID (F-40): LUMINA Admins, Project Admins and Graph Managers. What they
// look after decides where they get to. A LUMINA Admin sends a new person a link that works once, on
// which they choose their password.

import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, Navigate, useLocation, useSearchParams } from "react-router-dom";
import { adminApi, ApiError, loginApi, type LoginAnswer } from "../api";
import { EntranceFrame } from "../components/EntranceFrame";
import { PasswordInput } from "../components/PasswordForm";
import { cleanName, setUserName, useCompany, useLogin } from "../identity";
import { MIN_PASSWORD, readLink } from "../passwords";
import { firstPage, LOGIN_PAGE, ownPage, whatTheyAre } from "../roles";
import { useAsync } from "../useAsync";

/** /login. ``?to=`` is the page that someone wanted to open. */
export function AdminLogin() {
  const company = useCompany();
  const login = useLogin();
  const [params] = useSearchParams();
  const status = useAsync(adminApi.status);
  const [loginId, setLoginId] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  /** What is missing: a password of one's own, or the name of whoever uses an ID that several have. */
  const [asked, setAsked] = useState<LoginAnswer | null>(null);
  const [help, setHelp] = useState(false);
  const { error, busy, run } = useTry();
  const justNow = useRef(false);

  if (login || company?.admin) {
    const to = ownPage(params.get("to")) ?? (login ? firstPage(login) : "/admin");
    return <Navigate to={to} replace state={justNow.current ? { until: login?.expires_at } : null} />;
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (asked?.name_needed) setUserName(cleanName(name));
    justNow.current = true;
    await run(async () => {
      const said = await loginApi.signIn(loginId, password);
      setAsked(said.token ? null : said);
    });
  }

  if (asked?.must_change)
    return <ChoosePassword who={asked} first={password} onSaved={() => undefined} title="Choose your own password" />;
  if (status.data && !status.data.has_login)
    return (
      <EntranceFrame title="Admin login" foot={<Link to="/">Go on without a login</Link>}>
        <p>
          Nobody has an ID yet. On the server, run <code>lumina set-admin-password</code>, or start LUMINA once with{" "}
          <code>LUMINA_ADMIN_PASSWORD</code> set.
        </p>
      </EntranceFrame>
    );
  return (
    <EntranceFrame
      title="Admin login"
      foot={
        company ? (
          <Link to="/">Back to the company sign-in</Link>
        ) : (
          <>
            You only investigate? <Link to="/">Go on without a login</Link>
          </>
        )
      }
    >
      <p>
        {company
          ? "For LUMINA Admins, while the company sign-in doesn't answer."
          : "For LUMINA Admins, Project Admins and Graph Managers. The role decides which page opens."}
      </p>
      <form className="en-form" onSubmit={(e) => void submit(e)} aria-label="Admin login">
        <label className="field">
          ID
          <input
            autoFocus
            value={loginId}
            onChange={(e) => setLoginId(e.target.value)}
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
          />
        </label>
        <PasswordInput label="Password" value={password} onChange={setPassword} autoComplete="current-password" />
        {asked?.name_needed && (
          <label className="field">
            Your name
            <input autoFocus value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" maxLength={80} />
            <span className="hint">Several people use this ID, so LUMINA writes down who you are.</span>
          </label>
        )}
        {error && (
          <div className="error" role="alert">
            {error}
          </div>
        )}
        <button
          className="btn-red btn-wide"
          type="submit"
          disabled={busy || !loginId.trim() || !password || (asked?.name_needed && !cleanName(name))}
        >
          Log in
        </button>
      </form>
      <div className="en-help">
        <button type="button" className="elk" aria-expanded={help} onClick={() => setHelp(!help)}>
          I forgot my ID or password
        </button>
        {help && (
          <p>
            Ask a LUMINA Admin. You get a new link and choose a new password. If no LUMINA Admin can log in, run{" "}
            <code>lumina set-admin-password</code> on the server.
          </p>
        )}
      </div>
    </EntranceFrame>
  );
}

/** /start#ID.first-password: the link for someone new, or for who forgot their password. What stands behind
 * the # stays in the browser: no server and no log gets to see it. */
export function StartPage() {
  const { hash } = useLocation();
  const login = useLogin();
  const [saved, setSaved] = useState(false);
  if (saved && login) return <Navigate to={firstPage(login)} replace state={{ until: login.expires_at }} />;
  return <FromLink key={hash} hash={hash} onSaved={() => setSaved(true)} />;
}

const USED = "used";

function FromLink({ hash, onSaved }: { hash: string; onSaved: () => void }) {
  const link = readLink(hash);
  const { id, first } = link ?? { id: "", first: "" };
  const [who, setWho] = useState<LoginAnswer | null>(null);
  const [problem, setProblem] = useState<string | null>(link ? null : USED);
  const [round, setRound] = useState(0);
  const saved = useRef(onSaved);

  useEffect(() => {
    if (!id) return;
    let live = true;
    setProblem(null);
    loginApi.signIn(id, first).then(
      (said) => {
        if (!live) return;
        if (said.token) saved.current();
        else setWho(said);
      },
      (e: Error) => live && setProblem(e instanceof ApiError && e.status === 401 ? USED : e.message),
    );
    return () => {
      live = false;
    };
  }, [id, first, round]);

  if (who?.must_change) return <ChoosePassword who={who} first={first} onSaved={onSaved} />;
  if (problem === USED)
    return (
      <EntranceFrame title="This link doesn't work any more">
        <p>
          It works once. If you have used it, log in with your ID and the password that you chose. If you haven't, tell
          your LUMINA Admin, who gives you a new one.
        </p>
        <Link className="btn-red btn-wide" to={LOGIN_PAGE}>
          Admin login
        </Link>
      </EntranceFrame>
    );
  if (problem)
    return (
      <EntranceFrame title="That didn't work" foot={<Link to="/">Open LUMINA</Link>}>
        <p role="alert">{problem}</p>
        <button className="btn-red btn-wide" onClick={() => setRound(round + 1)}>
          Try again
        </button>
      </EntranceFrame>
    );
  return null;
}

/** Someone's first password opens only this: they choose their own, and are logged in. */
function ChoosePassword({
  who,
  first,
  title = `Hello ${who.name}, choose your password`,
  onSaved,
}: {
  who: LoginAnswer;
  first: string;
  title?: string;
  onSaved: () => void;
}) {
  const [own, setOwn] = useState("");
  const { error, busy, run } = useTry();
  const enough = own.length >= MIN_PASSWORD;
  const role = whatTheyAre(who);
  return (
    <EntranceFrame title={title}>
      <p>{role ? `You are ${role}.` : "You have an ID in LUMINA."} Only you will know this password.</p>
      <form
        className="en-form"
        aria-label="Choose your password"
        onSubmit={(e) => {
          e.preventDefault();
          void run(async () => {
            await loginApi.signIn(who.login_id, first, own);
            onSaved();
          });
        }}
      >
        <label className="en-id">
          Your ID
          <input className="mono" value={who.login_id} autoComplete="username" readOnly />
        </label>
        <PasswordInput
          label="Password"
          value={own}
          onChange={setOwn}
          autoComplete="new-password"
          autoFocus
          hint={<span className={enough ? "hint en-ok" : "hint"}>{enough ? "Long enough" : `At least ${MIN_PASSWORD} characters`}</span>}
        />
        {error && (
          <div className="error" role="alert">
            {error}
          </div>
        )}
        <button className="btn-red btn-wide" type="submit" disabled={busy || !enough}>
          {who.admin ? "Save and open LUMINA Admin" : who.roles.length === 1 ? "Save and open my project" : "Save and go on"}
        </button>
      </form>
    </EntranceFrame>
  );
}

function useTry(): { error: ReactNode; busy: boolean; run: (what: () => Promise<void>) => Promise<void> } {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return {
    error,
    busy,
    run: async (what) => {
      setBusy(true);
      setError(null);
      try {
        await what();
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setBusy(false);
      }
    },
  };
}
