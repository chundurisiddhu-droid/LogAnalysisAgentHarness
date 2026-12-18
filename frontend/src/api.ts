// Small client for the LUMINA REST API (/api/v1).
// Every request carries the typed name (there is no login); admin requests also carry the
// LUMINA Admin token.

import { getAdminToken, getUserName, setAdminToken } from "./identity";

export type TrackerType = "jira" | "rtc";
export type AgentType = "rca" | "rca_fta";
export type ProjectStatus = "active" | "locked" | "deleted";

export interface ModelRef {
  id: string;
  name: string;
}

export interface Project {
  id: string;
  key: string;
  name: string;
  description: string;
  tracker_type: TrackerType;
  default_agent: AgentType;
  default_model: ModelRef | null;
  status: ProjectStatus;
  locked_reason: string;
}

export interface AdminProject extends Project {
  deleted_at: string | null;
  keep_reports: boolean | null;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface LlmModel {
  id: string;
  name: string;
  deployment: string;
  context_window: number;
  soft_limit_tokens: number;
  hard_limit_tokens: number;
  enabled: boolean;
  notes: string;
  created_at: string;
  updated_at: string;
}

export interface AuditEvent {
  id: number;
  at: string;
  actor: string;
  actor_role: string;
  action: string;
  entity: string;
  entity_id: string;
  summary: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
}

export interface AuditPage {
  events: AuditEvent[];
  next_before_id: number | null;
}

export interface AdminSession {
  token?: string | null;
  role: string;
  actor: string;
  expires_at: string;
}

export const AGENT_LABELS: Record<AgentType, string> = { rca: "RCA", rca_fta: "RCA + FTA" };
export const TRACKER_LABELS: Record<TrackerType, string> = { jira: "Jira", rtc: "RTC" };

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

function detailText(detail: unknown): string {
  if (typeof detail === "string") return detail;
  // FastAPI validation errors: [{loc, msg}, ...]
  if (Array.isArray(detail)) {
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => {
        const field = d.loc?.filter((p) => p !== "body" && p !== "query").join(".");
        return field ? `${field}: ${d.msg}` : (d.msg ?? "");
      })
      .join(" ");
  }
  return "Something went wrong.";
}

async function request<T>(method: string, path: string, body?: unknown, admin = false): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const name = getUserName();
  if (name) headers["X-Lumina-User"] = encodeURIComponent(name);
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (admin) {
    const token = getAdminToken();
    if (token) headers.Authorization = `Bearer ${token}`;
  }
  const res = await fetch(`/api/v1${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (admin && res.status === 401) setAdminToken(null);
    throw new ApiError(res.status, detailText(data.detail));
  }
  return data as T;
}

export const api = {
  health: () => request<{ status: string; database: string; version: string }>("GET", "/health"),
  projects: () => request<Project[]>("GET", "/projects"),
  models: () => request<ModelRef[]>("GET", "/models"),
};

export const adminApi = {
  status: () => request<{ password_set: boolean }>("GET", "/admin/status"),
  signIn: (password: string) => request<AdminSession>("POST", "/admin/sign-in", { password }),
  session: () => request<AdminSession>("GET", "/admin/session", undefined, true),
  signOut: () => request<void>("POST", "/admin/sign-out", undefined, true),
  changePassword: (current_password: string, new_password: string) =>
    request<void>("POST", "/admin/password", { current_password, new_password }, true),

  projects: (includeDeleted = false) =>
    request<AdminProject[]>(
      "GET",
      `/admin/projects${includeDeleted ? "?include_deleted=true" : ""}`,
      undefined,
      true,
    ),
  createProject: (body: {
    key: string;
    name: string;
    description: string;
    tracker_type: TrackerType;
    default_agent: AgentType;
    default_model_id: string | null;
  }) => request<AdminProject>("POST", "/admin/projects", body, true),
  updateProject: (
    id: string,
    body: Partial<{
      name: string;
      description: string;
      tracker_type: TrackerType;
      default_agent: AgentType;
      default_model_id: string | null;
      clear_default_model: boolean;
    }>,
  ) => request<AdminProject>("PATCH", `/admin/projects/${id}`, body, true),
  lockProject: (id: string, reason: string) =>
    request<AdminProject>("POST", `/admin/projects/${id}/lock`, { reason }, true),
  unlockProject: (id: string) =>
    request<AdminProject>("POST", `/admin/projects/${id}/unlock`, undefined, true),
  deleteProject: (id: string, keepReports: boolean) =>
    request<AdminProject>(
      "DELETE",
      `/admin/projects/${id}?keep_reports=${keepReports}`,
      undefined,
      true,
    ),

  models: () => request<LlmModel[]>("GET", "/admin/models", undefined, true),
  createModel: (body: {
    name: string;
    deployment: string;
    context_window: number;
    soft_limit_tokens: number | null;
    hard_limit_tokens: number | null;
    enabled: boolean;
    notes: string;
  }) => request<LlmModel>("POST", "/admin/models", body, true),
  updateModel: (id: string, body: Partial<Omit<LlmModel, "id" | "created_at" | "updated_at">>) =>
    request<LlmModel>("PATCH", `/admin/models/${id}`, body, true),

  audit: (params: { entity?: string; actor?: string; before_id?: number }) => {
    const q = new URLSearchParams();
    if (params.entity) q.set("entity", params.entity);
    if (params.actor) q.set("actor", params.actor);
    if (params.before_id) q.set("before_id", String(params.before_id));
    return request<AuditPage>("GET", `/admin/audit?${q}`, undefined, true);
  },
};
