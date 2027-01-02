import { Fragment, useEffect, useRef, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import { AccessProvider, useAccess } from "./access";
import { api, type AccessState } from "./api";
import { askCompany, companyExpected, SIGNED_IN, SIGNED_OUT } from "./companySignIn";
import { AppShell } from "./components/AppShell";
import { FeedbackResults } from "./components/FeedbackResults";
import { PageProblem } from "./components/PageProblem";
import { SignInAgain } from "./components/SignInAgain";
import { StillLoading } from "./components/StillLoading";
import { noteNoAccess, useNoAccess } from "./denied";
import { useCompany, useLogin, useUserName } from "./identity";
import { AdminLogin, StartPage } from "./pages/AdminLogin";
import { AskPage, NoAccessPage } from "./pages/AskForAccess";
import { SignedInPage, SignedOutPage, SignInPage } from "./pages/CompanySignIn";
import { Opening } from "./opening/Opening";
import { ComparePage } from "./pages/ComparePage";
import { GoodRunPage } from "./pages/GoodRunPage";
import { Home } from "./pages/Home";
import { FeedbackPage } from "./pages/FeedbackPage";
import { GraphPage } from "./pages/GraphPage";
import { InvestigationPage } from "./pages/InvestigationPage";
import { InvestigationsPage } from "./pages/InvestigationsPage";
import { LogPage } from "./pages/LogPage";
import { ManagePage, ManageSkillsPage } from "./pages/ManagePage";
import { McpGuide } from "./pages/McpGuide";
import { NewInvestigation } from "./pages/NewInvestigation";
import { PeoplePage } from "./pages/PeoplePage";
import { ProjectPage } from "./pages/ProjectPage";
import { ReportPage } from "./pages/ReportPage";
import { GraphGuidePage, ProjectGuidePage } from "./pages/RoleGuidePage";
import { LOGIN_PAGE, loginUrl, START_PAGE } from "./roles";
import { SkillBuilder } from "./pages/SkillBuilder";
import { SkillChatPage } from "./pages/SkillChatPage";
import { UserGuidePage } from "./pages/UserGuidePage";
import { Welcome } from "./pages/Welcome";
import { AdminAccessRequests } from "./pages/admin/AdminAccessRequests";
import { AdminAllSkills, AdminSkillCost } from "./pages/admin/AdminAllSkills";
import { AdminAudit } from "./pages/admin/AdminAudit";
import { AdminContact } from "./pages/admin/AdminContact";
import { AdminGraphUpdates } from "./pages/admin/AdminGraphUpdates";
import { AdminGuides } from "./pages/admin/AdminGuides";
import { AdminHealth } from "./pages/admin/AdminHealth";
import { AdminHealthWork } from "./pages/admin/AdminHealthWork";
import { AdminHome } from "./pages/admin/AdminHome";
import { AdminLayout } from "./pages/admin/AdminLayout";
import { AdminMcpKeys } from "./pages/admin/AdminMcpKeys";
import { AdminModels } from "./pages/admin/AdminModels";
import { AdminNewProject } from "./pages/admin/AdminNewProject";
import { AdminPassword } from "./pages/admin/AdminPassword";
import { AdminPeople } from "./pages/admin/AdminPeople";
import { AdminProject } from "./pages/admin/AdminProject";
import { AdminProjects } from "./pages/admin/AdminProjects";
import { AdminReportTemplate } from "./pages/admin/AdminReportTemplate";
import { AdminSandbox } from "./pages/admin/AdminSandbox";
import { AdminScripts } from "./pages/admin/AdminScripts";
import { AdminSignIn } from "./pages/admin/AdminSignIn";
import { AdminSkills } from "./pages/admin/AdminSkills";
import { AdminStorage } from "./pages/admin/AdminStorage";
import { AdminTrackers } from "./pages/admin/AdminTrackers";

export function App() {
  return (
    <BrowserRouter>
      <Entrance />
      <StillLoading />
    </BrowserRouter>
  );
}

/** What someone needs a role for. */
const OF_A_ROLE = /^\/(admin|manage|graphs|feedback|people)(\/|$)/;

/** Who may come in. Normally there is no login: until this browser knows a name, every page asks for
 * it first. An ID brings a name. When company sign-in is on, the name comes from there. */
function Entrance() {
  const company = useCompany();
  const name = useUserName();
  const login = useLogin();
  const { pathname, search, hash } = useLocation();
  useEffect(() => {
    if (company === undefined) void askCompany();
  }, [company]);
  // A LUMINA Admin can give someone a role, or take it away, while they are logged in.
  const token = login?.token;
  useEffect(() => {
    if (!token) return;
    const again = () => void askCompany();
    window.addEventListener("focus", again);
    return () => window.removeEventListener("focus", again);
  }, [token]);

  // Someone who typed a name before doesn't wait for the answer: it is nearly always the same.
  if (company === undefined && (!name || companyExpected())) return null;
  if (pathname === LOGIN_PAGE) return <AdminLogin />;
  if (pathname === START_PAGE) return <StartPage />;
  if (pathname === SIGNED_OUT) return <SignedOutPage />;
  if (company && pathname === SIGNED_IN) return <SignedInPage />;
  // An ID opens LUMINA Admin also when the company sign-in is down.
  const inAdmin = /^\/admin(\/|$)/.test(pathname);
  if (company && !name && !company.ended && !(inAdmin && login?.admin)) return <SignInPage wait={inAdmin} />;
  if (!company && !name && OF_A_ROLE.test(pathname)) return <Navigate to={loginUrl(pathname + search + hash)} replace />;
  return (
    <>
      {name || company ? (
        <AccessProvider>
          <PageProblem at={pathname}>
            <Pages />
          </PageProblem>
        </AccessProvider>
      ) : (
        <Welcome />
      )}
      <SignInAgain />
      <Opening />
    </>
  );
}

/** The pages of something in a project: an investigation, or a chat of the skill builder. The server says
 * whether they belong to a project that the person can open. */
const OF_A_PROJECT = /^\/(investigations|skill-builder\/[^/]+)\/[^/]/;
/** Nothing of a project is here: someone can connect their assistant while they wait for a yes. */
const FOR_EVERYONE = /^\/guide\/mcp\/?$/;

/** When somebody takes a project away from this person, the page of it that is open closes too, and not
 * only with the next click on it. */
function useTakenAway(state: AccessState | null, pathname: string) {
  const had = useRef<string[]>([]);
  useEffect(() => {
    const lost = (state?.projects ?? []).filter((p) => !p.open && had.current.includes(p.key));
    had.current = (state?.projects ?? []).filter((p) => p.open).map((p) => p.key);
    if (!lost.length) return;
    const [, place, id] = pathname.split("/");
    // The address of an investigation doesn't say its project, so the server does.
    if (place === "investigations" && id) void api.investigation(id).catch(() => undefined);
    else if (place !== "projects") lost.filter((p) => p.key === id).forEach((p) => noteNoAccess(p, pathname));
  }, [state, pathname]);
}

/** A page about one thing, such as an investigation, starts anew when the address names another one.
 * Otherwise it shows the one before until the answer is there, and what was typed for that one would go
 * to this one. */
function Of({ children }: { children: ReactNode }) {
  const { key, id } = useParams();
  return <Fragment key={`${key} ${id}`}>{children}</Fragment>;
}

function Pages() {
  const { pathname } = useLocation();
  const { state, loading } = useAccess();
  useTakenAway(state, pathname);
  const refused = useNoAccess(pathname);
  // With project access on, someone can have no project yet (F-56).
  if (loading) return null;
  if (refused) return <NoAccessPage key={pathname} project={refused} pathname={pathname} />;
  const none = state !== null && !state.projects.some((p) => p.open);
  return (
    <Routes>
      <Route element={none && !OF_A_PROJECT.test(pathname) && !FOR_EVERYONE.test(pathname) ? <AskPage state={state} /> : <AppShell />}>
        <Route index element={<Home />} />
        <Route path="projects/:key" element={<Of><ProjectPage /></Of>} />
        <Route path="new" element={<NewInvestigation />} />
        <Route path="investigations" element={<InvestigationsPage />} />
        <Route path="investigations/:id" element={<Of><InvestigationPage /></Of>} />
        <Route path="active" element={<Navigate to="/investigations?status=active" replace />} />
        <Route path="skill-builder" element={<SkillBuilder />} />
        <Route path="skill-builder/:key/:id" element={<Of><SkillChatPage /></Of>} />
        <Route path="guide" element={<UserGuidePage />} />
        <Route path="guide/mcp" element={<McpGuide />} />
      </Route>
      {/* A report, a log and a comparison fill their tab: no menu. */}
      <Route path="investigations/:id/report" element={<Of><ReportPage /></Of>} />
      <Route path="investigations/:id/report/:version" element={<Of><ReportPage /></Of>} />
      <Route path="investigations/:id/log" element={<Of><LogPage /></Of>} />
      <Route path="investigations/:id/compare" element={<Of><ComparePage /></Of>} />
      <Route path="investigations/:id/good-run" element={<Of><GoodRunPage /></Of>} />
      <Route path="graphs/:key" element={<Of><GraphPage /></Of>} />
      <Route path="graphs/:key/guide" element={<Of><GraphGuidePage /></Of>} />
      <Route path="manage/:key" element={<Of><ManagePage /></Of>} />
      <Route path="manage/:key/guide" element={<Of><ProjectGuidePage /></Of>} />
      <Route path="manage/:key/all-skills" element={<Of><ManageSkillsPage /></Of>} />
      <Route path="manage/:key/all-skills/:name" element={<Of><ManageSkillsPage /></Of>} />
      <Route path="feedback/:key" element={<Of><FeedbackPage /></Of>} />
      <Route path="people/:key" element={<PeoplePage />} />
      <Route path="admin" element={<AdminLayout />}>
        <Route index element={<AdminHome />} />
        <Route path="health" element={<AdminHealth />} />
        <Route path="health/:tab" element={<AdminHealth />} />
        <Route path="health/work/:id" element={<Of><AdminHealthWork /></Of>} />
        <Route path="projects" element={<AdminProjects />} />
        <Route path="projects/new" element={<AdminNewProject />} />
        <Route path="projects/:key" element={<AdminProject />} />
        <Route path="projects/:key/:part" element={<AdminProject />} />
        <Route path="all-skills" element={<AdminAllSkills />} />
        <Route path="all-skills/cost" element={<AdminSkillCost />} />
        <Route path="all-skills/:key/:name" element={<AdminAllSkills />} />
        <Route path="skills" element={<AdminSkills />} />
        <Route path="scripts" element={<AdminScripts />} />
        <Route path="scripts/sandbox" element={<AdminSandbox />} />
        <Route path="report-template" element={<AdminReportTemplate />} />
        <Route path="feedback" element={<FeedbackResults />} />
        <Route path="trackers" element={<AdminTrackers />} />
        <Route path="graph-updates" element={<AdminGraphUpdates />} />
        <Route path="models" element={<AdminModels />} />
        <Route path="models/:part" element={<AdminModels />} />
        <Route path="people" element={<AdminPeople />} />
        <Route path="people/requests" element={<AdminAccessRequests />} />
        <Route path="mcp-keys" element={<AdminMcpKeys />} />
        <Route path="storage" element={<AdminStorage />} />
        <Route path="audit" element={<AdminAudit />} />
        <Route path="sign-in" element={<AdminSignIn />} />
        <Route path="contact" element={<AdminContact />} />
        <Route path="guides" element={<AdminGuides />} />
        <Route path="guides/:which" element={<AdminGuides />} />
        <Route path="password" element={<AdminPassword />} />
        {/* The addresses that these pages had before release 0.26. */}
        <Route path="agent-setup" element={<Navigate to="/admin/skills" replace />} />
        <Route path="sandbox" element={<Navigate to="/admin/scripts/sandbox" replace />} />
        <Route path="decision-model" element={<Navigate to="/admin/models/decision" replace />} />
        <Route path="*" element={<Navigate to="/admin" replace />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
