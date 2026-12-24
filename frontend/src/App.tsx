import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/AppShell";
import { useUserName } from "./identity";
import { Opening } from "./opening/Opening";
import { Dashboard } from "./pages/Dashboard";
import { GraphPage } from "./pages/GraphPage";
import { InvestigationPage } from "./pages/InvestigationPage";
import { InvestigationsPage } from "./pages/InvestigationsPage";
import { ManagePage } from "./pages/ManagePage";
import { McpGuide } from "./pages/McpGuide";
import { NewInvestigation } from "./pages/NewInvestigation";
import { ProjectPage } from "./pages/ProjectPage";
import { ReportPage } from "./pages/ReportPage";
import { Welcome } from "./pages/Welcome";
import { AdminAgentSetup } from "./pages/admin/AdminAgentSetup";
import { AdminAudit } from "./pages/admin/AdminAudit";
import { AdminLayout } from "./pages/admin/AdminLayout";
import { AdminMcpKeys } from "./pages/admin/AdminMcpKeys";
import { AdminModels } from "./pages/admin/AdminModels";
import { AdminPassword } from "./pages/admin/AdminPassword";
import { AdminProjectSetup } from "./pages/admin/AdminProjectSetup";
import { AdminProjects } from "./pages/admin/AdminProjects";
import { AdminDecision } from "./pages/admin/AdminDecision";
import { AdminReportTemplate } from "./pages/admin/AdminReportTemplate";
import { AdminSandbox } from "./pages/admin/AdminSandbox";
import { AdminScripts } from "./pages/admin/AdminScripts";
import { AdminStorage } from "./pages/admin/AdminStorage";

export function App() {
  const name = useUserName();
  return (
    <>
      {/* No login: until this browser knows a name, every page asks for it first. */}
      {name ? <Pages /> : <Welcome />}
      <Opening />
    </>
  );
}

function Pages() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<Dashboard />} />
          <Route path="projects/:key" element={<ProjectPage />} />
          <Route path="new" element={<NewInvestigation />} />
          <Route path="investigations" element={<InvestigationsPage active={false} />} />
          <Route path="investigations/:id" element={<InvestigationPage />} />
          <Route path="active" element={<InvestigationsPage active />} />
          <Route path="guide/mcp" element={<McpGuide />} />
        </Route>
        {/* A report fills its tab: no header, no menu. */}
        <Route path="investigations/:id/report" element={<ReportPage />} />
        <Route path="investigations/:id/report/:version" element={<ReportPage />} />
        <Route path="graphs/:key" element={<GraphPage />} />
        <Route path="manage/:key" element={<ManagePage />} />
        <Route path="admin" element={<AdminLayout />}>
          <Route index element={<AdminProjects />} />
          <Route path="projects/:id" element={<AdminProjectSetup />} />
          <Route path="models" element={<AdminModels />} />
          <Route path="agent-setup" element={<AdminAgentSetup />} />
          <Route path="scripts" element={<AdminScripts />} />
          <Route path="decision-model" element={<AdminDecision />} />
          <Route path="sandbox" element={<AdminSandbox />} />
          <Route path="report-template" element={<AdminReportTemplate />} />
          <Route path="mcp-keys" element={<AdminMcpKeys />} />
          <Route path="storage" element={<AdminStorage />} />
          <Route path="audit" element={<AdminAudit />} />
          <Route path="password" element={<AdminPassword />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
