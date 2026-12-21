// Small client for the LUMINA REST API (/api/v1).
// Every request carries the typed name (there is no login); admin requests also carry the
// LUMINA Admin token, and a project's graph page the LUMINA Admin's or its Graph Manager's.

import {
  getAdminToken,
  getGraphToken,
  getUserName,
  setAdminToken,
  setGraphToken,
} from "./identity";

export type TrackerType = "jira" | "rtc";
export type AgentType = "rca" | "rca_fta";
export type ProjectStatus = "active" | "locked" | "deleted";

export interface ModelRef {
  id: string;
  name: string;
  provider?: ModelProvider;
}

export type ModelProvider = "proxy" | "demo";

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
  /** The live code graph, if there is one. */
  graph: GraphBrief | null;
}

export interface AdminProject extends Project {
  graph_password_set: boolean;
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
  provider: ModelProvider;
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

// --- Phase 2: tickets, uploads, investigations ---------------------------------------------

export interface Comment {
  id: string;
  author: string;
  created: string | null;
  body: string;
}

export type DownloadStatus = "none" | "queued" | "downloading" | "ready" | "failed";
export type InventoryStatus = "pending" | "working" | "ready" | "failed";

export interface Attachment {
  id: string;
  filename: string;
  size: number | null;
  mime_type: string;
  author: string;
  created: string | null;
  present: boolean;
  tag: string;
  tag_why: string;
  suggested: boolean;
  locked: boolean;
  download_status: DownloadStatus;
  bytes_done: number;
  download_error: string;
  inventory_status: InventoryStatus | null;
  inventory_error: string;
  kind: "file" | "archive" | null;
  entry_count: number;
  unpacked_size: number;
}

export type InvestigationStatus =
  | "preparing"
  | "queued"
  | "running"
  | "waiting"
  | "completed"
  | "failed"
  | "cancelled";

export interface InvestigationBrief {
  id: string;
  project_key: string;
  project_name: string;
  ticket_key: string | null;
  title: string;
  status: InvestigationStatus;
  status_detail: string;
  agent: AgentType;
  model_name: string;
  started_by: string;
  created_at: string;
  input_bytes: number;
  file_count: number;
  cost: number;
  cost_missing: boolean;
  input_tokens: number;
  output_tokens: number;
  report_version: number | null;
  root_cause_label: RootLabel | null;
  root_cause: string | null;
}

export interface InvestigationFile {
  input_path: string;
  size: number;
  source: "attachment" | "upload";
  source_name: string;
  member: string;
  why: string;
}

export interface Investigation extends InvestigationBrief {
  ticket_url: string | null;
  description: string;
  additional_request: string;
  comment_ids: string[];
  updated_at: string;
  files: InvestigationFile[];
  model_id: string | null;
  turns: Turn[];
  question: QuestionCard | null;
  reports: ReportBrief[];
  /** The code graph its turns use (the one that was live when it started). */
  graph: GraphBrief | null;
}

// --- Phase 4: reports, review, search, stats ------------------------------------------------

export type EvidenceLabel = "confirmed" | "hypothesis" | "ruled_out";
export type RootLabel = "confirmed" | "hypothesis";

export const LABEL_TEXT: Record<EvidenceLabel, string> = {
  confirmed: "Confirmed",
  hypothesis: "Hypothesis",
  ruled_out: "Ruled out",
};

export interface ReportBrief {
  version: number;
  created_at: string;
  turn_number: number;
  requested_by: string;
  agent: AgentType;
  model_name: string;
  label: RootLabel;
  root_cause: string;
  summary: string;
  views: number;
  graph_label: string;
}

export interface ReviewItem {
  item: string;
  title: string;
  label: EvidenceLabel;
}

export interface Report extends ReportBrief {
  template_id: string;
  template_version: string;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  content: Record<string, any>;
  items: ReviewItem[];
  /** Set when the code graph it cited was deleted later; the cited code stays in the report. */
  graph_replaced: string;
}

export interface ReportView {
  viewer: string;
  kind: "view" | "download";
  created_at: string;
}

export interface ReviewChange {
  item: string;
  label: EvidenceLabel;
  why: string;
}

export interface SearchParams {
  q?: string;
  project?: string;
  agent?: AgentType | "";
  status?: string;
  label?: "confirmed" | "hypothesis" | "none" | "";
  started_by?: string;
  days?: number | null;
  limit?: number;
  offset?: number;
}

export interface ProjectStats {
  key: string;
  name: string;
  status: string;
  total: number;
  active: number;
  completed: number;
  failed: number;
  confirmed: number;
  hypothesis: number;
  no_report: number;
  cost: number;
  last_at: string | null;
}

// --- Phase 3: turns, trace, questions, usage, workspace -------------------------------------

export type TurnStatus = "queued" | "running" | "waiting" | "done" | "failed" | "cancelled";

export interface Turn {
  id: number;
  number: number;
  kind: "start" | "message" | "retry";
  status: TurnStatus;
  channel: "ui" | "mcp";
  requested_by: string;
  message: string;
  model_name: string;
  error: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface QuestionItem {
  text: string;
  why: string;
  options: string[];
  multi_select: boolean;
  allow_text: boolean;
  assumption: string;
}

export interface QuestionCard {
  id: string;
  turn_id: number;
  status: string;
  questions: QuestionItem[];
  created_at: string;
}

export interface TraceEvent {
  id: number;
  turn_id: number | null;
  kind: string;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  data: Record<string, any>;
  created_at: string;
}

export interface UsageRow {
  key: string;
  calls: number;
  input_tokens: number;
  cached_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
  cost: number;
  cost_missing: boolean;
}

export interface Usage {
  total: UsageRow;
  turns: UsageRow[];
  models: UsageRow[];
  agents: UsageRow[];
}

export interface WorkspaceEntry {
  path: string;
  name: string;
  type: "dir" | "file";
  size: number;
  modified: string;
}

export interface WorkspaceFile {
  path: string;
  size: number;
  content: string;
  truncated: boolean;
}

export interface Answer {
  choices: string[];
  text: string;
}

export interface ProxySettings {
  api_style: "azure" | "openai";
  base_url: string;
  api_version: string;
  has_key: boolean;
  cost_field: string;
  cost_header: string;
  verify_tls: boolean;
  ca_bundle: string;
  timeout_seconds: number;
  extra_headers: Record<string, string>;
}

export interface HarnessSettings {
  large_output_tokens: number;
  preview_tokens: number;
}

export interface Ticket {
  id: string;
  project_key: string;
  key: string;
  url: string;
  summary: string;
  description: string;
  status: string;
  priority: string;
  component: string;
  reporter: string;
  created: string | null;
  fetched_at: string;
  comments: Comment[];
  attachments: Attachment[];
  investigations: InvestigationBrief[];
}

export type Why = "name" | "log" | "excl" | "none" | "later" | "";

export interface TreeNode {
  id: string;
  name: string;
  type: "file" | "dir" | "archive";
  size: number;
  why: Why;
  why_text: string;
  ticked: boolean;
  locked: boolean;
  error: string;
  files: number;
  children: TreeNode[];
}

export interface FileTree {
  source: "attachment" | "upload";
  id: string;
  name: string;
  state: "waiting" | "looking" | "ready" | "failed";
  error: string;
  tree: TreeNode | null;
}

export interface Upload {
  id: string;
  filename: string;
  size: number;
  received: number;
  status: "receiving" | "processing" | "ready" | "failed" | "removed";
  uploaded_by: string;
  inventory_status: InventoryStatus | null;
  inventory_error: string;
  kind: "file" | "archive" | null;
  unpacked_size: number;
  chunk_size: number;
}

export interface FilePick {
  source: "attachment" | "upload";
  id: string;
  member: string;
}

export interface Limits {
  max_file_bytes: number;
  max_investigation_bytes: number;
  max_upload_bytes: number;
  archive_max_depth: number;
  upload_chunk_bytes: number;
}

export interface TrackerConnection {
  configured: boolean;
  tracker_type: TrackerType;
  auth_types: string[];
  mode: "live" | "demo";
  base_url: string;
  auth_type: string;
  username: string;
  has_secret: boolean;
  api_version: string;
  ticket_prefixes: string[];
  verify_tls: boolean;
  ca_bundle: string;
  timeout_seconds: number;
  extra: Record<string, unknown>;
  updated_by: string;
  updated_at: string | null;
}

export interface FileRules {
  include: string[];
  exclude: string[];
  log_patterns: string[];
  peek: boolean;
}

export interface FileRulesState extends FileRules {
  is_default: boolean;
  defaults: FileRules;
}

// --- Phase 5: code graphs ------------------------------------------------------------------

export type GraphStatus =
  | "receiving"
  | "checking"
  | "checked"
  | "live"
  | "retired"
  | "failed"
  | "deleted";
export type CheckResult = "pass" | "warn" | "fail" | "info";

export interface GraphBrief {
  id: string;
  number: number;
  status: GraphStatus;
  code_date: string;
  software_version: string;
  built_at_commit: string;
  graphify_version: string;
  live_at: string | null;
  deleted_at: string | null;
  /** "v2 · code date 2026-12-12 · software 24.12.1 · commit 49e4eb8" */
  label: string;
}

export interface GraphCheck {
  area: string;
  name: string;
  result: CheckResult;
  detail: string;
}

export interface DiffCount {
  before: number;
  after: number;
  added: number;
  removed: number;
  changed?: number;
}

export interface GraphDiff {
  nodes: DiffCount;
  edges: DiffCount;
  log_statements: DiffCount;
  files: DiffCount;
  changed_files: { path: string; change: "added" | "removed" | "changed" }[];
}

export interface GraphStats {
  nodes?: number;
  edges?: number;
  files?: number;
  functions?: number;
  functions_logging?: number;
  log_nodes?: number;
  log_statements?: number;
  kinds?: Record<string, number>;
  langs?: Record<string, number>;
  log_langs?: Record<string, number>;
  relations?: Record<string, number>;
  log_levels?: Record<string, number>;
}

export interface GraphVersion extends GraphBrief {
  filename: string;
  upload_size: number;
  received: number;
  json_size: number | null;
  sha256: string;
  notes: string;
  make_live_if_pass: boolean;
  uploaded_by: string;
  uploaded_role: string;
  created_at: string;
  checked_at: string | null;
  result: "pass" | "warn" | "fail" | null;
  checks: GraphCheck[];
  stats: GraphStats;
  diff: GraphDiff | null;
  progress: { stage?: string; done?: number; total?: number };
  error: string;
  override_reason: string;
  live_by: string;
  retired_at: string | null;
  deleted_by: string;
  /** Investigations that use (or used) this version. */
  investigations: number;
}

export interface GraphAccess {
  role: "lumina_admin" | "graph_manager";
  actor: string;
  project_key: string;
  expires_at: string;
  can_delete: boolean;
  can_override: boolean;
  token?: string | null;
}

export interface GraphPage {
  project_key: string;
  project_name: string;
  password_set: boolean;
  access: GraphAccess | null;
  versions: GraphVersion[];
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

/** Which sign-in a request carries: none, the LUMINA Admin's, or the one a project's graph
 * page uses (see graphSignIn). */
type Auth = boolean | { graph: string };

interface SignIn {
  token: string | null;
  /** Forget the token after the server says it is no longer valid. */
  forget: () => void;
}

/** A project's graph page uses the LUMINA Admin's sign-in when there is one (it may do
 * more), otherwise the project's Graph Manager sign-in. */
export function graphSignIn(projectKey: string): SignIn & { admin: boolean } {
  const admin = getAdminToken();
  if (admin) return { token: admin, admin: true, forget: () => setAdminToken(null) };
  return {
    token: getGraphToken(projectKey),
    admin: false,
    forget: () => setGraphToken(projectKey, null),
  };
}

function signIn(auth: Auth): SignIn | null {
  if (auth === true) return { token: getAdminToken(), forget: () => setAdminToken(null) };
  if (auth) return graphSignIn(auth.graph);
  return null;
}

async function request<T>(method: string, path: string, body?: unknown, auth: Auth = false): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const name = getUserName();
  if (name) headers["X-Lumina-User"] = encodeURIComponent(name);
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const who = signIn(auth);
  if (who?.token) headers.Authorization = `Bearer ${who.token}`;
  const res = await fetch(`/api/v1${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (who?.token && res.status === 401) who.forget();
    throw new ApiError(res.status, detailText(data.detail));
  }
  return data as T;
}

/** Send raw bytes (an upload chunk). Network errors throw a TypeError, like fetch. */
async function putBytes<T>(path: string, data: Blob, auth: Auth = false): Promise<T> {
  const headers: Record<string, string> = {
    Accept: "application/json",
    "Content-Type": "application/octet-stream",
  };
  const name = getUserName();
  if (name) headers["X-Lumina-User"] = encodeURIComponent(name);
  const who = signIn(auth);
  if (who?.token) headers.Authorization = `Bearer ${who.token}`;
  const res = await fetch(`/api/v1${path}`, { method: "PUT", headers, body: data });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (who?.token && res.status === 401) who.forget();
    throw new ApiError(res.status, detailText(body.detail));
  }
  return body as T;
}

export const api = {
  health: () => request<{ status: string; database: string; version: string }>("GET", "/health"),
  projects: () => request<Project[]>("GET", "/projects"),
  models: () => request<ModelRef[]>("GET", "/models"),
  limits: () => request<Limits>("GET", "/limits"),

  fetchTicket: (projectKey: string, ref: string, refresh = false) =>
    request<Ticket>("POST", `/projects/${encodeURIComponent(projectKey)}/tickets/fetch`, {
      ref,
      refresh,
    }),
  ticket: (id: string) => request<Ticket>("GET", `/tickets/${id}`),
  download: (ticketId: string, attachmentIds: string[]) =>
    request<Ticket>("POST", `/tickets/${ticketId}/downloads`, { attachment_ids: attachmentIds }),
  attachmentTree: (id: string) => request<FileTree>("GET", `/attachments/${id}/tree`),

  createUpload: (projectKey: string, filename: string, size: number) =>
    request<Upload>("POST", "/uploads", { project_key: projectKey, filename, size }),
  upload: (id: string) => request<Upload>("GET", `/uploads/${id}`),
  putChunk: (id: string, offset: number, data: Blob) =>
    putBytes<Upload>(`/uploads/${id}?offset=${offset}`, data),
  completeUpload: (id: string) => request<Upload>("POST", `/uploads/${id}/complete`),
  removeUpload: (id: string) => request<void>("DELETE", `/uploads/${id}`),
  uploadTree: (id: string) => request<FileTree>("GET", `/uploads/${id}/tree`),

  startInvestigation: (body: {
    project_key: string;
    ticket_id: string | null;
    description: string;
    additional_request: string;
    agent: AgentType;
    model_id: string | null;
    comment_ids: string[];
    files: FilePick[];
  }) => request<Investigation>("POST", "/investigations", body),
  investigations: (params: { project?: string; ticket?: string; active?: boolean; limit?: number }) => {
    const q = new URLSearchParams();
    if (params.project) q.set("project", params.project);
    if (params.ticket) q.set("ticket", params.ticket);
    if (params.active) q.set("active", "true");
    if (params.limit) q.set("limit", String(params.limit));
    return request<InvestigationBrief[]>("GET", `/investigations?${q}`);
  },
  investigation: (id: string) => request<Investigation>("GET", `/investigations/${id}`),
  search: (p: SearchParams) => {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(p)) {
      if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
    }
    return request<{ items: InvestigationBrief[]; total: number }>(
      "GET",
      `/investigations/search?${q}`,
    );
  },
  stats: () => request<ProjectStats[]>("GET", "/stats"),

  reports: (id: string) => request<ReportBrief[]>("GET", `/investigations/${id}/reports`),
  report: (id: string, version: number) =>
    request<Report>("GET", `/investigations/${id}/reports/${version}`),
  reportViews: (id: string, version: number) =>
    request<ReportView[]>("GET", `/investigations/${id}/reports/${version}/views`),
  review: (id: string, version: number, changes: ReviewChange[], comment: string) =>
    request<Turn>("POST", `/investigations/${id}/reports/${version}/review`, { changes, comment }),
  /** The report's HTML (records a view, or a download, under the typed name). */
  reportHtml: async (id: string, version: number, download = false): Promise<string> => {
    const headers: Record<string, string> = {};
    const name = getUserName();
    if (name) headers["X-Lumina-User"] = encodeURIComponent(name);
    const res = await fetch(
      `/api/v1/investigations/${id}/reports/${version}/html${download ? "?download=true" : ""}`,
      { headers },
    );
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new ApiError(res.status, detailText(data.detail));
    }
    return res.text();
  },

  events: (id: string, after = 0) =>
    request<{ events: TraceEvent[]; last_id: number }>(
      "GET",
      `/investigations/${id}/events?after=${after}`,
    ),
  sendMessage: (id: string, text: string, modelId: string | null) =>
    request<Turn>("POST", `/investigations/${id}/messages`, { text, model_id: modelId }),
  retry: (id: string, modelId: string | null) =>
    request<Turn>("POST", `/investigations/${id}/retry`, { model_id: modelId }),
  answer: (id: string, questionId: string, answers: Answer[], skipped: boolean) =>
    request<{ status: string }>("POST", `/investigations/${id}/questions/${questionId}/answer`, {
      answers,
      skipped,
    }),
  // Sends the admin token too when signed in to LUMINA Admin (admins may cancel any run).
  cancel: (id: string) =>
    request<{ turns: number }>("POST", `/investigations/${id}/cancel`, undefined, true),
  usage: (id: string) => request<Usage>("GET", `/investigations/${id}/usage`),
  notes: (id: string) => request<WorkspaceFile[]>("GET", `/investigations/${id}/notes`),
  workspace: (id: string, path: string) =>
    request<WorkspaceEntry[]>(
      "GET",
      `/investigations/${id}/workspace?path=${encodeURIComponent(path)}`,
    ),
  workspaceFile: (id: string, path: string) =>
    request<WorkspaceFile>(
      "GET",
      `/investigations/${id}/workspace/file?path=${encodeURIComponent(path)}`,
    ),
  workspaceDownloadUrl: (id: string, path: string) =>
    `/api/v1/investigations/${id}/workspace/file?path=${encodeURIComponent(path)}&download=true`,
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

  project: (id: string) => request<AdminProject>("GET", `/admin/projects/${id}`, undefined, true),
  tracker: (id: string) =>
    request<TrackerConnection>("GET", `/admin/projects/${id}/tracker`, undefined, true),
  saveTracker: (
    id: string,
    body: Partial<Omit<TrackerConnection, "configured" | "tracker_type" | "auth_types">> & {
      secret?: string | null;
      clear_secret?: boolean;
    },
  ) => request<TrackerConnection>("PUT", `/admin/projects/${id}/tracker`, body, true),
  testTracker: (id: string) =>
    request<{ ok: boolean; message: string }>(
      "POST",
      `/admin/projects/${id}/tracker/test`,
      undefined,
      true,
    ),
  fileRules: (id: string) =>
    request<FileRulesState>("GET", `/admin/projects/${id}/file-rules`, undefined, true),
  saveFileRules: (id: string, body: FileRules) =>
    request<FileRulesState>("PUT", `/admin/projects/${id}/file-rules`, body, true),
  resetFileRules: (id: string) =>
    request<FileRulesState>("DELETE", `/admin/projects/${id}/file-rules`, undefined, true),

  models: () => request<LlmModel[]>("GET", "/admin/models", undefined, true),
  createModel: (body: {
    name: string;
    deployment: string;
    provider: ModelProvider;
    context_window: number;
    soft_limit_tokens: number | null;
    hard_limit_tokens: number | null;
    enabled: boolean;
    notes: string;
  }) => request<LlmModel>("POST", "/admin/models", body, true),
  updateModel: (id: string, body: Partial<Omit<LlmModel, "id" | "created_at" | "updated_at">>) =>
    request<LlmModel>("PATCH", `/admin/models/${id}`, body, true),

  proxy: () => request<ProxySettings>("GET", "/admin/llm-proxy", undefined, true),
  saveProxy: (
    body: Partial<Omit<ProxySettings, "has_key">> & { key?: string | null; clear_key?: boolean },
  ) => request<ProxySettings>("PUT", "/admin/llm-proxy", body, true),
  testProxy: (modelId: string) =>
    request<{ ok: boolean; message: string }>(
      "POST",
      "/admin/llm-proxy/test",
      { model_id: modelId },
      true,
    ),
  harness: () => request<HarnessSettings>("GET", "/admin/harness", undefined, true),
  saveHarness: (body: HarnessSettings) =>
    request<HarnessSettings>("PUT", "/admin/harness", body, true),

  audit: (params: { entity?: string; actor?: string; before_id?: number }) => {
    const q = new URLSearchParams();
    if (params.entity) q.set("entity", params.entity);
    if (params.actor) q.set("actor", params.actor);
    if (params.before_id) q.set("before_id", String(params.before_id));
    return request<AuditPage>("GET", `/admin/audit?${q}`, undefined, true);
  },
};

const g = (key: string) => `/projects/${encodeURIComponent(key)}/graphs`;

/** A project's code graph page (phase 5): its Graph Manager or the LUMINA Admin. */
export const graphApi = {
  page: (key: string) => request<GraphPage>("GET", g(key), undefined, { graph: key }),
  /** Graph Manager sign-in; the token is kept for this project in this tab. */
  signIn: async (key: string, password: string) => {
    const access = await request<GraphAccess>("POST", `${g(key)}/sign-in`, { password });
    setGraphToken(key, access.token ?? null);
    return access;
  },
  signOut: async (key: string) => {
    await request<void>("POST", `${g(key)}/sign-out`, undefined, { graph: key }).catch(
      () => undefined,
    );
    setGraphToken(key, null);
  },
  create: (
    key: string,
    body: {
      filename: string;
      size: number;
      code_date: string;
      software_version: string;
      notes: string;
      make_live_if_pass: boolean;
    },
  ) => request<GraphVersion>("POST", g(key), body, { graph: key }),
  version: (key: string, id: string) =>
    request<GraphVersion>("GET", `${g(key)}/${id}`, undefined, { graph: key }),
  putChunk: (key: string, id: string, offset: number, data: Blob) =>
    putBytes<GraphVersion>(`${g(key)}/${id}/content?offset=${offset}`, data, { graph: key }),
  complete: (key: string, id: string) =>
    request<GraphVersion>("POST", `${g(key)}/${id}/complete`, undefined, { graph: key }),
  graphMd: async (key: string, id: string): Promise<string> => {
    const who = graphSignIn(key);
    const headers: Record<string, string> = {};
    const name = getUserName();
    if (name) headers["X-Lumina-User"] = encodeURIComponent(name);
    if (who.token) headers.Authorization = `Bearer ${who.token}`;
    const res = await fetch(`/api/v1${g(key)}/${id}/graph.md`, { headers });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      if (who.token && res.status === 401) who.forget();
      throw new ApiError(res.status, detailText(data.detail));
    }
    return res.text();
  },
  setNotes: (key: string, id: string, notes: string) =>
    request<GraphVersion>("PUT", `${g(key)}/${id}/notes`, { notes }, { graph: key }),
  makeLive: (key: string, id: string, confirmWarnings: boolean, overrideReason = "") =>
    request<GraphVersion>(
      "POST",
      `${g(key)}/${id}/live`,
      { confirm_warnings: confirmWarnings, override_reason: overrideReason },
      { graph: key },
    ),
  remove: (key: string, id: string) =>
    request<GraphVersion>("DELETE", `${g(key)}/${id}`, undefined, { graph: key }),
  /** LUMINA Admin: set the project's Graph Manager password, or turn it off with null. */
  setPassword: (projectId: string, password: string | null) =>
    request<void>("PUT", `/admin/projects/${projectId}/graph-password`, { password }, true),
};
