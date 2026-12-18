import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/AppShell";
import { useUserName } from "./identity";
import { Dashboard } from "./pages/Dashboard";
import { Placeholder, ProjectPage } from "./pages/ProjectPage";
import { Welcome } from "./pages/Welcome";
import { AdminAudit } from "./pages/admin/AdminAudit";
import { AdminLayout } from "./pages/admin/AdminLayout";
import { AdminModels } from "./pages/admin/AdminModels";
import { AdminPassword } from "./pages/admin/AdminPassword";
import { AdminProjects } from "./pages/admin/AdminProjects";

export function App() {
  const name = useUserName();
  // No login: until this browser knows a name, every page asks for it first.
  if (!name) return <Welcome />;

  return (
    <BrowserRouter>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<Dashboard />} />
          <Route path="projects/:key" element={<ProjectPage />} />
          <Route
            path="investigations"
            element={
              <Placeholder
                title="Investigations"
                text="Every investigation in every project will be listed here, with filters and search."
              />
            }
          />
          <Route
            path="active"
            element={
              <Placeholder
                title="Active runs"
                text="Investigations that are running or waiting for an answer will show here."
              />
            }
          />
        </Route>
        <Route path="admin" element={<AdminLayout />}>
          <Route index element={<AdminProjects />} />
          <Route path="models" element={<AdminModels />} />
          <Route path="audit" element={<AdminAudit />} />
          <Route path="password" element={<AdminPassword />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
