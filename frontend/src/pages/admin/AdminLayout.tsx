import { createContext, Fragment, useContext, useEffect, useMemo, useRef, useState } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  adminApi,
  ApiError,
  loginApi,
  signInApi,
  type AdminHome,
  type AdminProjectUse,
  type AdminSession,
} from "../../api";
import { badge, find, MENU } from "../../adminPages";
import { askCompany, goSignIn } from "../../companySignIn";
import { AdminShell, MenuLink } from "../../components/AdminShell";
import { Gate, YourPages } from "../../components/Gate";
import { Icon } from "../../components/Icon";
import { LoginForm } from "../../components/LoginForm";
import { count } from "../../format";
import { getLogin, setLogin, useCompany, useIsAdmin, useLogin } from "../../identity";
import { useAsync } from "../../useAsync";

/** For whoever isn't a LUMINA Admin, or hasn't signed in yet. With company sign-in on, people have
 * the role with their company account, and an ID is there for the day that sign-in is down (F-40). */
function Locked() {
  const status = useAsync(adminApi.status);
  const company = useCompany();
  const login = useLogin();
  const { pathname } = useLocation();
  const [byId, setById] = useState(false);

  // Someone may have been given the role since this tab was opened.
  useEffect(() => void askCompany(), []);

  return (
    <Gate
      title="LUMINA Admin"
      about="Projects, skills, models, people, and everything else that LUMINA needs"
      home="/admin"
      back={{ to: "/", text: "Back to the dashboard" }}
    >
      {login ? (
        <>
          <p>
            You are signed in as <strong>{login.name}</strong>, who isn't a LUMINA Admin. Someone who is can give
            you that role, on the page People.
          </p>
          <YourPages login={login} />
          <button className="btn gate-other" onClick={() => void loginApi.signOut()}>
            Sign in with another ID
          </button>
        </>
      ) : company && !byId ? (
        <>
          {company.name ? (
            <p>
              You are signed in as <strong>{company.name}</strong>, who isn't a LUMINA Admin. Someone who is can
              give you that role, on the page People.
            </p>
          ) : (
            <button className="go" onClick={() => goSignIn(pathname)}>
              Sign in with your company account
            </button>
          )}
          <p className="note">
            Is the company sign-in down, or is nobody left who is a LUMINA Admin?{" "}
            <button className="lk" onClick={() => setById(true)}>
              Use an ID and a password
            </button>
          </p>
        </>
      ) : status.data && !status.data.has_login ? (
        <p className="note">
          Nobody can sign in here yet. On the server, run <code>lumina set-admin-password</code>, or start LUMINA
          once with <code>LUMINA_ADMIN_PASSWORD</code> set.
        </p>
      ) : (
        <LoginForm go="Open LUMINA Admin" sharedIds={status.data?.shared_ids ?? []}>
          <p className="note">
            Forgot your password? Another LUMINA Admin gives you a new one. If there is none, run{" "}
            <code>lumina set-admin-password</code> on the server.
          </p>
        </LoginForm>
      )}
    </Gate>
  );
}

/** On every page, for whoever still uses the login from the time of one password for everyone. */
function SharedLogin({ loginId }: { loginId: string }) {
  return (
    <div className="banner-old" role="status">
      You use the login <strong>{loginId}</strong>, which has no person's name. On the page{" "}
      <Link to="/admin/people">People</Link>, give each LUMINA Admin an ID of their own, you too. Then sign in with
      yours and remove this one.
    </div>
  );
}

/** On every page of LUMINA Admin, because nobody can sign in after that day. */
function SignInExpires() {
  const settings = useAsync(signInApi.get).data;
  if (!settings || settings.mode !== "on" || !settings.expires_soon) return null;
  const days = settings.expires_in_days ?? 0;
  const what = settings.credential_kind === "certificate" ? "certificate" : "client secret";
  return (
    <div className="banner-old" role="alert">
      The {what} of the company sign-in{" "}
      {days < 0 ? "has expired, so nobody can sign in" : `expires ${days === 0 ? "today" : `in ${count(days, "day")}`}. After that nobody can sign in`}
      . Enter a new one under <Link to="/admin/sign-in">Company sign-in</Link>.
    </div>
  );
}

interface HomeState {
  home?: AdminHome;
  error: string | null;
  /** Ask again, after something changed that the numbers and badges show. */
  reload: () => void;
}
const HomeContext = createContext<HomeState>({ error: null, reload: () => undefined });

/** What needs someone, and the numbers of the projects: asked for on every page, for the badges. */
export const useAdminHome = () => useContext(HomeContext);

/** The box that finds a page or a setting, also by the name it had before. */
function Search({ projects }: { projects: AdminProjectUse[] }) {
  const [text, setText] = useState("");
  const navigate = useNavigate();
  const found = find(text, projects);
  const list = useRef<HTMLDivElement>(null);
  const go = (to: string) => {
    setText("");
    navigate(to);
  };
  return (
    <div
      className="adm-find"
      role="search"
      onKeyDown={(e) => {
        const links = [...(list.current?.querySelectorAll("a") ?? [])];
        const at = links.indexOf(document.activeElement as HTMLAnchorElement);
        if (e.key === "Escape") setText("");
        else if (e.key === "ArrowDown" && links.length) links[Math.min(at + 1, links.length - 1)].focus();
        else if (e.key === "ArrowUp" && at > 0) links[at - 1].focus();
        else return;
        e.preventDefault();
      }}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setText("");
      }}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (found[0]) go(found[0].to);
        }}
      >
        <Icon name="search" size={16} />
        <input
          aria-label="Find a page or a setting"
          placeholder="Find a page or a setting"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </form>
      {text.trim() && (
        <div className="adm-found" ref={list}>
          {found.map((f) => (
            <Link
              key={f.name + f.to}
              to={f.to}
              onMouseDown={(e) => e.preventDefault()}
              onClick={(e) => {
                e.preventDefault();
                go(f.to);
              }}
            >
              <b>{f.name}</b>
              <span>{f.where}</span>
            </Link>
          ))}
          {found.length === 0 && <p>Nothing fits. Try another word, for example password, skill or disk.</p>}
        </div>
      )}
    </div>
  );
}

export function AdminLayout() {
  const login = useLogin();
  const admin = useIsAdmin();
  const [session, setSession] = useState<AdminSession | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setError(null);
    if (!admin) {
      setSession(null);
      return;
    }
    adminApi.session().then(setSession, (e: Error) => {
      const now = getLogin();
      // Someone took the role away. (A sign-in that has ended is forgotten already.)
      if (now && e instanceof ApiError && e.status === 403) setLogin({ ...now, admin: false });
      else setError(e.message);
    });
  }, [admin, login]);

  if (!admin) return <Locked />;
  if (!session) return error ? <p className="error adm-err">{error}</p> : null;
  return <Frame session={session} />;
}

function Frame({ session }: { session: AdminSession }) {
  const { pathname } = useLocation();
  const { data, error, reload } = useAsync(adminApi.home, [pathname]);
  const needs = data?.needs ?? [];
  const state = useMemo(() => ({ home: data, error, reload }), [data, error, reload]);
  return (
    <HomeContext.Provider value={state}>
      <AdminShell
        home="/admin"
        title="Admin"
        who={session.actor}
        role="LUMINA Admin"
        byPassword={session.by_password}
        password={<Link to="/admin/password">My password</Link>}
        back={{ to: "/", text: "Back to LUMINA" }}
        top={<Search projects={data?.projects ?? []} />}
        menu={MENU.map((group) => (
          <Fragment key={group.head ?? ""}>
            {group.head && <span className="adm-lbl">{group.head}</span>}
            {group.pages.map((p) => (
              <MenuLink key={p.to} to={p.to} end={p.to === "/admin"} badge={badge(p, needs)}>
                {p.name}
              </MenuLink>
            ))}
          </Fragment>
        ))}
      >
        <SignInExpires />
        {session.shared && session.login_id && <SharedLogin loginId={session.login_id} />}
        <Outlet />
      </AdminShell>
    </HomeContext.Provider>
  );
}
