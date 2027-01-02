// Small client for the LUMINA REST API (/api/v1).
// Every request carries the typed name, or the cookie of the company sign-in when that is on. The
// requests of LUMINA Admin and of a project's graph and agent setup pages also carry the sign-in with
// an ID and a password.

import { askCompany, signedInAgain, signInMissing } from "./companySignIn";
import { noteNoAccess } from "./denied";
import { getCompany, getEarlierName, getLogin, getUserName, keepLogin, setLogin, type Login } from "./identity";
import { waitFor } from "./waiting";

export type TrackerType = "jira" | "rtc";
/** "flow" is the one flow: LUMINA picks its stages. The others are the agents of earlier releases. */
export type AgentType = "flow" | "rca" | "rca_fta" | "fta";
export type OlderAgent = Exclude<AgentType, "flow">;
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
  /** People may pick an older agent, to compare it with the one flow. */
  agent_choice: boolean;
  default_model: ModelRef | null;
  status: ProjectStatus;
  locked_reason: string;
  /** The live code graph, if there is one. When people can choose, the default. */
  graph: GraphBrief | null;
  /** The versions that people can choose, the newest code first. Empty: nothing to choose. */
  graphs?: GraphBrief[];
}

export interface AdminProject extends Project {
  /** The Jira or RTC connection its tickets come from. */
  tracker: { id: string; name: string; mode: "live" | "demo" } | null;
  ticket_prefixes: string[];
  /** What a ticket gets once its analysis is done. Empty for nothing. */
  ticket_tag: string;
  auto_tag: boolean;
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
  /** null for a demo model. */
  endpoint_id: string | null;
  context_window: number;
  soft_limit_tokens: number;
  hard_limit_tokens: number;
  enabled: boolean;
  notes: string;
  /** How long it thinks before it answers; "" is the model's own default. */
  effort: ModelEffort;
  created_at: string;
  updated_at: string;
}

export type ModelEffort = "" | "none" | "low" | "medium" | "high" | "xhigh" | "max";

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

/** Something a LUMINA Admin should do. adminNeeds.ts has the words. */
export interface AdminNeed {
  kind: string;
  level: "fail" | "warn" | "info";
  project_key: string | null;
  project_name: string | null;
  name: string;
  count: number;
  message: string;
  by: string;
  at: string | null;
}

/** What a project has, and how much it was used in the last 30 days. */
export interface AdminProjectUse {
  key: string;
  name: string;
  status: string;
  investigations: number;
  people: number;
  skills: number;
  /** Changes of its skills and instructions that are not live yet. */
  waiting_by: string;
  waiting_at: string | null;
  graph_number: number | null;
  graph_code_date: string | null;
  graph_live_at: string | null;
  /** The agent gets the source code too, so many lines. None: the live graph has no source code yet. */
  source_on?: boolean;
  source_lines?: number;
  source_fits?: boolean;
}

export interface AdminHome {
  /** What doesn't work or needs a look. health.ts has the words. */
  health: HealthPart[];
  needs: AdminNeed[];
  /** Requests for access to a project that wait for an answer. Not there before release 0.40. */
  asking?: number;
  projects: AdminProjectUse[];
  this_week: number;
  running: number;
}

export interface AdminSession {
  role: string;
  actor: string;
  expires_at: string;
  /** Signed in with an ID and a password, else with a company account. */
  by_password: boolean;
  login_id: string | null;
  /** Several people use this login. */
  shared: boolean;
}

// --- Phase 2: tickets, uploads, investigations ---------------------------------------------

export interface Comment {
  id: string;
  author: string;
  created: string | null;
  body: string;
  /** The summary of an earlier report, which LUMINA posted. */
  by_lumina?: boolean;
}

export type DownloadStatus = "none" | "queued" | "downloading" | "ready" | "failed";
export type InventoryStatus = "pending" | "working" | "ready" | "failed";

export interface Attachment {
  id: string;
  filename: string;
  /** Of a split zip: the names of its parts in order. It is one attachment, with the size of all. */
  parts: string[];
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
  /** You started it. LUMINA decides: names alone don't tell, once people sign in. */
  mine: boolean;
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
  /** A test run of an agent setup (left out of lists). */
  test_run?: boolean;
  started_via?: "ui" | "mcp";
  /** Set once its log files are deleted: it can be read, but not continued. */
  files_deleted_at?: string | null;
  files_deleted_by?: string | null;
  run_number?: number;
  /** Only when it was run more than once: a list shows all its runs as one row. */
  run_group?: RunGroup | null;
}

/** The runs of an investigation, in a list. */
export interface RunGroup {
  count: number;
  ids: string[];
  /** The first run. */
  started_by: string;
  started_at: string;
  /** The newest run that is at work now. */
  active_id: string | null;
  active_status: InvestigationStatus | null;
}

/** One run of an investigation. */
export interface InvestigationRun {
  id: string;
  number: number;
  model_name: string;
  started_by: string;
  created_at: string;
  status: InvestigationStatus;
  report_version: number | null;
  root_cause_label: RootLabel | null;
  /** The lists show this one. */
  stands: boolean;
  /** The software of its code graph, when the runs have different ones. */
  software?: string;
}

/** What another run would get. */
export interface RunPlan {
  number: number;
  /** What people wrote; `question`: of the agent, that it answers. */
  said: { run: number; author: string; at: string; text: string; question: string }[];
  /** The code graphs to choose from. Empty: nothing to choose. */
  graphs?: GraphBrief[];
}

export interface InvestigationFile {
  input_path: string;
  size: number;
  source: "attachment" | "upload";
  source_id: string;
  source_name: string;
  member: string;
  why: string;
  /** Only for files that were added later: the turn they came with, by whom, and what for. */
  turn_number: number | null;
  added_by: string | null;
  added_at: string | null;
  gap: string | null;
  /** Added, but the agent hasn't got it yet: it works, or its turn was cancelled. */
  waiting: boolean;
  /** A log of a run that worked: LUMINA compares the other logs with it. */
  good_run: boolean;
}

/** Something the latest report says is missing, and the paths of what was added for it. */
export interface Missing {
  missing: string;
  would_decide: string;
  files: string[];
  /** What is missing is a log of a run that worked. */
  good_run: boolean;
}

/** A file to add: one from the ticket or an upload; `gap` is the missing item it is for. */
export interface FilePick {
  source: "attachment" | "upload";
  id: string;
  member: string;
  gap?: string;
  good_run?: boolean;
}

export interface Investigation extends InvestigationBrief {
  ticket_url: string | null;
  description: string;
  additional_request: string;
  comment_ids: string[];
  updated_at: string;
  files: InvestigationFile[];
  missing: Missing[];
  model_id: string | null;
  turns: Turn[];
  question: QuestionCard | null;
  reports: ReportBrief[];
  /** All its runs, this one too. */
  runs?: InvestigationRun[];
  /** What a later run was started from, and how many messages from there it got. */
  run_from?: { id: string; number: number; said: number } | null;
  /** The code graph its turns use (the one that was live when it started, or was chosen). */
  graph: GraphBrief | null;
  /** The software versions that its logs are from. Empty: nobody could choose when it started. */
  logs_versions?: string[];
  /** Those versions, when the graph is of another one. */
  other_software?: string;
  /** A test run of an agent setup: the investigation it copies, and what it tests. */
  test_of_id?: string | null;
  test_of_title?: string | null;
  test_setup?: string | null;
  /** How far its start is; null for test runs and investigations from before release 0.18.0. */
  start?: StartProgress | null;
  /** Which stages of the one flow run; empty for the older agents. */
  stages?: FlowStage[];
}

/** A stage of the one flow (backend: services/flow.py). */
export interface FlowStage {
  id: string;
  number: number;
  title: string;
  runs: boolean;
  /** Why it is left out, or what it has to do without. */
  note: string;
}

export type StartStep = "space" | "ticket" | "logs" | "index" | "graph" | "agent";

/** From "Start investigation" to the agent's first step (backend: services/starting.py). */
export interface StartProgress {
  /** "done": the agent works. */
  step: StartStep | "done";
  /** Counts up when the files are prepared again. */
  attempt: number;
  /** Since the step began. */
  seconds: number;
  /** Bytes, while logs are unpacked and indexed. */
  done: number;
  total: number;
  /** The file it is at. */
  file: string;
  lines: number;
  logs: boolean;
  file_count: number;
  /** The names of the first ones. */
  files: string[];
  /** The code graph's name, or nothing. */
  graph: string;
  /** Set while all places are taken. */
  queue: { places: number; before: number; seconds: number } | null;
}

/** What the start screen asks for once a second. An investigation has all of it too. */
export type StartStatus = Pick<
  Investigation,
  "id" | "ticket_key" | "title" | "status" | "status_detail" | "agent" | "input_bytes" | "start"
>;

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
  /** "Root cause", or "Leading cause" when no log could show what happened. */
  cause?: string;
  root_cause: string;
  summary: string;
  views: number;
  graph_label: string;
  /** "Jira" or "RTC" when this version's summary can be posted to the ticket now. */
  post_to?: string;
  posted?: TicketPost | null;
  /** Nothing when the project has no tag, or this ticket gets none. */
  ticket_tag?: TicketTag | null;
  /** Where the code doesn't do what it should. */
  gaps?: { id: string; statement: string; label: "confirmed" | "hypothesis"; refs: string[] }[];
}

/** The project's tag on the ticket, as far as one report version is concerned. */
export interface TicketTag {
  /** open: a person can add it. adding: LUMINA is about to do it by itself. there: the ticket had it
   * already. failed: a person can try again. stopped: the analysis wasn't done to its end. */
  state: "open" | "adding" | "added" | "there" | "failed" | "stopped";
  tracker: string;
  ticket_key: string;
  tag: string;
  /** Of the ticket. Empty for a demo ticket. */
  url: string;
  /** Who added it, or who stopped the analysis. Empty: LUMINA added it by itself. */
  by: string;
  at: string | null;
  /** Why it failed. */
  error: string;
}

/** The summary of a report version, as a comment in its ticket. */
export interface TicketPost {
  /** unsure: no clear answer came back, so it may be in the ticket or not. */
  state: "sending" | "posted" | "unsure";
  tracker: string;
  ticket_key: string;
  /** Of the comment, or of the ticket. Empty for a demo ticket. */
  url: string;
  posted_by: string;
  posted_at: string;
}

export interface CommentSpan {
  text: string;
  bold?: boolean;
  code?: boolean;
  href?: string;
}

export interface CommentBlock {
  /** The last two can be left out. */
  part: "main" | "next_steps" | "ask_for_logs";
  kind: "text" | "list";
  lines: CommentSpan[][];
}

/** What the comment will say. */
export interface TicketComment {
  tracker: string;
  ticket_key: string;
  /** Whose name is in the comment. */
  by: string;
  label: RootLabel;
  blocks: CommentBlock[];
  /** The earlier report version whose summary is in the ticket. */
  replaces: number | null;
  posted: TicketPost | null;
}

export interface TicketCommentChoice {
  note: string;
  next_steps: boolean;
  ask_for_logs: boolean;
  /** It was posted already, and the person wants it once more. */
  again: boolean;
}

/** A citation in a comparison; `both`: the other report cites it too. */
export interface Cite {
  ref: string;
  text: string;
  kind: "line" | "code" | "other";
  both: boolean;
}

/** What one report says in a row of a comparison. */
export interface CompareCell {
  label: EventLabel | "";
  id: string;
  title: string;
  where: string;
  text: string;
  refs: Cite[];
  parts: { title: string; points: { text: string; refs: Cite[]; note: string }[] }[];
}

export interface CompareRow {
  left: CompareCell | null;
  right: CompareCell | null;
  /** In words; "left" or "right" when only that report has it. */
  tag: string;
  same: boolean;
}

export interface CompareSide {
  id: string;
  run: number;
  version: number;
  model_name: string;
  agent: AgentType;
  label: RootLabel;
  created_at: string;
  requested_by: string;
  seconds: number;
  cost: number;
  cost_missing: boolean;
  stands: boolean;
  files_deleted: boolean;
}

export type ComparePart = "ticket" | "model" | "agent" | "files" | "code_graph" | "agent_setup" | "messages";

export interface CompareCount {
  both: number;
  left: number;
  right: number;
}

/** Two reports of one investigation. */
export interface Comparison {
  choices: { run: number; version: number; model_name: string; label: RootLabel }[];
  left: CompareSide;
  right: CompareSide;
  same: ComparePart[];
  differs: ComparePart[];
  sections: { id: string; title: string; rows: CompareRow[] }[];
  findings: CompareCount;
  lines: CompareCount;
  /** Of the fault trees. */
  causes: CompareCount | null;
}

export interface ReviewItem {
  item: string;
  title: string;
  /** Fault-tree events (event:E<n>) can also be no data, or not checked. */
  label: EvidenceLabel | EventLabel;
}

// -- Fault trees: RCA + FTA and FTA ----------------------------------------------------------------
export type EventLabel = "open" | "confirmed" | "hypothesis" | "ruled_out" | "no_data";
export const EVENT_LABEL_TEXT: Record<EventLabel, string> = {
  open: "Not checked",
  confirmed: "Confirmed",
  hypothesis: "Hypothesis",
  ruled_out: "Ruled out",
  no_data: "No data",
};
export type Disposition = "no_defect" | "fix_needed" | "more_logs";
export const DISPOSITION_TEXT: Record<Disposition, string> = {
  no_defect: "No defect",
  fix_needed: "Fix needed",
  more_logs: "More logs needed",
};

export interface FtEvent {
  id: string;
  title: string;
  description: string;
  kind: "top" | "intermediate" | "basic" | "undeveloped";
  gate: "or" | "and" | "pand" | null;
  children: string[];
  category: string | null;
  stage: string | null;
  label: EventLabel;
  source: string;
  refs: string[];
  reasoning: string;
  would_decide: string;
  review_prompt: string;
}

export interface FtStage {
  id: string;
  component: string;
  function: string;
  graph_ref: string;
  ipc: string;
  status: "healthy" | "diverged" | "no_data";
  refs: string[];
  note: string;
  /** What the step should print, counted by LUMINA; null: no log to count it in, or too short.
   * Trees from before 0.37 don't have them. */
  lines?: { text: string; statement: string; level: string; found: number | null; when: string; good: number | null }[];
  /** Lines of a good run that show the step. */
  good_refs?: string[];
}

export interface FaultTreeData {
  top: string | null;
  platform: string;
  events: Record<string, FtEvent>;
  stages: FtStage[];
  fence: {
    last_healthy: string | null;
    first_divergent: string | null;
    window_start: string;
    window_end: string;
    summary: string;
  } | null;
  conflicts: { event: string; kept: string; other: string; note: string; open: boolean }[];
  reviews: Record<string, { disposition: Disposition | null; notes: string; by: string; report: number }>;
}

export interface FaultTreeAnalysis {
  cut_sets: { events: string[]; via: string[]; ordered: boolean; status: "confirmed" | "suspect" | "eliminated" }[];
  truncated: boolean;
  suspect_path: string[];
  derived: Record<string, EventLabel>;
  errors: string[];
  warnings: string[];
}

export interface FaultTreeOut {
  agent: AgentType;
  tree: FaultTreeData | null;
  analysis: FaultTreeAnalysis | null;
}

export interface Report extends ReportBrief {
  template_id: string;
  template_version: string;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  content: Record<string, any>;
  items: ReviewItem[];
  /** Set when the code graph it cited was deleted later; the cited code stays in the report. */
  graph_replaced: string;
  /** The uploaded template it was made with; empty for LUMINA's own layout. */
  layout_label: string;
  /** The template has scripts: show the report in a frame that runs them. */
  scripts: boolean;
}

export interface ReportView {
  viewer: string;
  kind: "view" | "download";
  created_at: string;
}

export interface ReviewChange {
  item: string;
  label: EvidenceLabel | "no_data";
  why: string;
  /** Fault-tree events only. */
  disposition?: Disposition | null;
  notes?: string;
}

export interface SearchParams {
  q?: string;
  project?: string;
  agent?: AgentType | "";
  status?: string;
  label?: "confirmed" | "hypothesis" | "none" | "";
  started_by?: string;
  /** Only what this person started. */
  mine?: boolean;
  days?: number | null;
  limit?: number;
  offset?: number;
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

/** A message for the working agent, or Stop. */
export interface Redirect {
  id: string;
  kind: "message" | "stop";
  state: "waiting" | "read" | "taken_back" | "next_turn" | "not_needed";
  text: string;
  sent_by: string;
  dont_wait: boolean;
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

export type ApiStyle = "azure" | "openai" | "anthropic";

/** Where LUMINA reaches models. Each model belongs to one. */
export interface LlmEndpoint {
  id: string;
  name: string;
  api_style: ApiStyle;
  base_url: string;
  api_version: string;
  has_key: boolean;
  cost_field: string;
  cost_header: string;
  verify_tls: boolean;
  ca_bundle: string;
  timeout_seconds: number;
  extra_headers: Record<string, string>;
  updated_by: string;
  updated_at: string;
  models: { id: string; name: string; enabled: boolean }[];
  /** null: nobody tested or used it since it changed. */
  state: {
    ok: boolean;
    at: string;
    since: string;
    /** What the test said, or the model whose call failed and why. */
    message: string;
    model: string;
    problem: string;
  } | null;
}

/** What a form sends: without the key, the stored one stays. */
export type LlmEndpointBody = Partial<
  Pick<
    LlmEndpoint,
    | "name"
    | "api_style"
    | "base_url"
    | "api_version"
    | "cost_field"
    | "cost_header"
    | "verify_tls"
    | "ca_bundle"
    | "timeout_seconds"
    | "extra_headers"
  >
> & { key?: string | null };

export interface HarnessSettings {
  large_output_tokens: number;
  preview_tokens: number;
  /** Model calls the agent gets to save its notes after the soft limit (phase 6). */
  grace_calls: number;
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
  /** The software versions that it names, and the graph of `Project.graphs` that fits. */
  versions?: string[];
  graph_version_id?: string | null;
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

/** A part of a split zip, which goes up as one file. */
export interface UploadPart {
  name: string;
  size: number;
}

export interface Upload {
  id: string;
  filename: string;
  size: number;
  received: number;
  status: "receiving" | "processing" | "ready" | "failed" | "removed";
  uploaded_by: string;
  error: string;
  inventory_status: InventoryStatus | null;
  inventory_error: string;
  kind: "file" | "archive" | null;
  unpacked_size: number;
  chunk_size: number;
}

export interface Limits {
  max_file_bytes: number;
  max_investigation_bytes: number;
  max_upload_bytes: number;
  archive_max_depth: number;
  upload_chunk_bytes: number;
}

/** A Jira or RTC server and its service account, kept once for all projects. */
export interface Tracker {
  id: string;
  name: string;
  tracker_type: TrackerType;
  mode: "live" | "demo";
  base_url: string;
  auth_type: string;
  username: string;
  has_secret: boolean;
  api_version: string;
  verify_tls: boolean;
  ca_bundle: string;
  timeout_seconds: number;
  /** People can post a report's summary to the ticket. */
  post_summaries: boolean;
  /** What only some servers need, such as `version_field`. */
  extra?: Record<string, unknown>;
  updated_by: string;
  updated_at: string;
  projects: { id: string; key: string; name: string }[];
  /** What the last sign-in to the server said. null: not tested or used since the login changed. */
  state: { ok: boolean; message: string; at: string; since: string } | null;
}

/** What can be changed. The secret only goes in; what is left out stays as it is. */
export type TrackerChange = Partial<
  Omit<Tracker, "id" | "tracker_type" | "has_secret" | "updated_by" | "updated_at" | "projects" | "state">
> & { secret?: string | null; clear_secret?: boolean };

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
  /** The agent gets the source code with it. */
  source?: boolean;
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
  /** The number of the version that it was compared with. */
  compared_to?: number | null;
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
  /** Its source code. other: used, although it doesn't fit. waits: it doesn't fit, and nobody has
   * decided yet. Empty: none. */
  source_state?: "yes" | "other" | "waits" | "checking" | "";
  /** People can choose it too, besides the live one, which is the default. */
  offered?: boolean;
}

export interface GraphAccess {
  role: "lumina_admin" | "graph_manager" | "project_admin";
  actor: string;
  project_key: string;
  expires_at: string;
  can_delete: boolean;
  can_override: boolean;
  by_password: boolean;
}

/** A graph that came in by itself, and what LUMINA did with it ("" while it is checked). */
export interface GraphArrival {
  id: number;
  arrived_at: string;
  filename: string;
  size: number;
  /** The version it became, or the one it has the same code as. */
  number: number;
  outcome: "" | "live" | "same" | "waiting" | "stopped" | "kept";
}

export type GraphUpdateState =
  | "locked"
  | "problem"
  | "coming"
  | "hold"
  | "stopped"
  | "waiting"
  | "first"
  | "hand"
  | "quiet"
  | "ok";

/** How a project stands with the graphs that come in by themselves (F-41). */
export interface GraphUpdates {
  state: GraphUpdateState;
  folder: string;
  every_minutes: number;
  looked_at: string | null;
  problem: string;
  /** Files in the folder that LUMINA doesn't take. */
  left: string[];
  coming: { stage: "wait" | "take" | "check"; filename: string; size: number } | null;
  /** The version that waits, was stopped or is being checked. */
  version_id: string | null;
  quiet_days: number;
  quiet_choices: number[];
  hold_by: string;
  hold_at: string | null;
  tested_builds: string[];
  arrivals: GraphArrival[];
}

export interface GraphUpdatesProject {
  key: string;
  name: string;
  folder: string;
  state: GraphUpdateState;
  problem: string;
  live: GraphBrief | null;
  number: number | null;
  last: GraphArrival | null;
}

export interface GraphUpdatesAdmin {
  on: boolean;
  folder: string;
  every_minutes: number;
  tested_builds: string[];
  /** Empty while it is off. */
  projects: GraphUpdatesProject[];
}

/** Several versions of a code graph at the same time: the switch, and where people have a choice. */
export interface GraphChoiceAdmin {
  on: boolean;
  /** Empty while it is off. `default`: the id of the version that is chosen at first. */
  projects: { key: string; name: string; versions: GraphBrief[]; default: string }[];
}

export interface GraphPage {
  project_key: string;
  project_name: string;
  access: GraphAccess | null;
  /** Someone signed in whose roles don't open this page. */
  signed_in_as: string | null;
  versions: GraphVersion[];
  /** Null while the LUMINA Admin hasn't switched it on. */
  updates: GraphUpdates | null;
  /** The agent gets the source code of this project (docs/21). */
  source_on?: boolean;
  /** Several versions can be live, and people choose one. */
  several?: boolean;
}

/** Why a file always stays out of LUMINA's copy. */
export type LeftOut = "not_text" | "key" | "certificate" | "too_big" | "no_right" | "link";

/** What a look at the folder with the source code showed. */
export interface SourceFound {
  files: number;
  lines: number;
  /** Bytes of LUMINA's copy. */
  size: number;
  all_files: number;
  /** Of the graph, and how many of them are on their line in the folder. */
  statements: number;
  on_line: number;
  /** What was compared: "log statements". */
  what: string;
  graph_files: number;
  graph_files_here: number;
  commit: string;
  commit_day: string;
  graph_commit: string;
  same_commit: boolean | null;
  fits: boolean;
  /** A folder that would fit better. */
  hint: string;
  /** Folder -> files, lines and bytes in the copy. "" has the files that are in no folder. */
  tree: Record<string, [number, number, number]>;
  left: Partial<Record<LeftOut, number>>;
  /** Some of them: path, why, size. */
  left_names: [string, LeftOut, number][];
}

/** LUMINA's copy of the source code, or a look at the folder that is not taken over yet. */
export interface SourceCopy {
  id: string;
  status: "checking" | "ready" | "used" | "failed";
  folder: string;
  left_out: string[];
  fits: boolean | null;
  progress: { stage?: "read" | "compare" | "finish"; done?: number };
  error_kind: "missing" | "no_folder" | "rights" | "job" | "";
  error: string;
  /** Why it was turned on although it doesn't fit. */
  reason: string;
  asked_by: string;
  created_at: string;
  copied_at: string | null;
  found: SourceFound | null;
}

export interface SourcePage {
  on: boolean;
  /** Only LUMINA Admins. */
  can_change: boolean;
  folder: string;
  left_out: string[];
  changed_by: string;
  changed_at: string | null;
  /** The live graph. */
  graph: GraphBrief | null;
  /** The copy that belongs to it. */
  used: SourceCopy | null;
  /** The last look at the folder that nobody took over yet. */
  check: SourceCopy | null;
  /** Graph version and bytes of every copy, the newest first. */
  copies: [number, number][];
  /** The user LUMINA runs as on the server. */
  runs_as: string;
}

export const AGENT_LABELS: Record<AgentType, string> = { flow: "One flow", rca: "RCA", rca_fta: "RCA + FTA", fta: "FTA" };
/** Without proof from logs a report names the leading cause of the fault tree. The one flow has reports
 * of both kinds, and the report itself says which it is. */
export const CAUSE_LABELS: Record<AgentType, string> = {
  flow: "Cause",
  rca: "Root cause",
  rca_fta: "Root cause",
  fta: "Leading cause",
};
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
    // An address that someone typed or cut off: no id of anything.
    if (detail.some((d: { loc?: unknown[] }) => d.loc?.[0] === "path")) return "There is nothing at this address.";
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => {
        const field = d.loc?.filter((p) => p !== "body" && p !== "query").join(".");
        return field ? `${field}: ${d.msg}` : (d.msg ?? "");
      })
      .join(" ");
  }
  return "Something went wrong.";
}

/** Whether a request carries the sign-in with an ID and a password. */
function loginToken(auth: boolean): string | undefined {
  const company = getCompany();
  // With that sign-in alone (the company sign-in is down), it has to open every route.
  return auth || (company && !company.name) ? getLogin()?.token : undefined;
}

/** Every request goes through here: it says who is calling, and turns an error into a sentence.
 * When the company sign-in has ended, it waits until the person has signed in again and is then
 * sent (again), so nothing that was typed or uploaded is lost. */
async function send(
  method: string,
  path: string,
  o: { body?: BodyInit; type?: string; accept?: string; auth?: boolean; failed?: string } = {},
): Promise<Response> {
  await signedInAgain();
  const headers: Record<string, string> = { "X-Lumina-Web": "1" };
  if (o.accept) headers.Accept = o.accept;
  if (o.type) headers["Content-Type"] = o.type;
  const name = getUserName();
  if (name) headers["X-Lumina-User"] = encodeURIComponent(name);
  const earlier = getEarlierName();
  if (earlier) headers["X-Lumina-Earlier"] = encodeURIComponent(earlier);
  const token = loginToken(o.auth ?? false);
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(`/api/v1${path}`, { method, headers, body: o.body });
  if (res.ok) return res;
  if (res.status === 401) {
    if (res.headers.get("X-Lumina-Sign-In") && (await signInMissing())) return send(method, path, o);
    if (token) {
      if (getLogin()?.token === token) setLogin(null); // else they logged in again in another tab
    } else if (getCompany()?.admin) void askCompany(); // someone took the role away
  }
  const data = await res.json().catch(() => ({}));
  if (data.no_access) {
    noteNoAccess(data.no_access, path);
    if (!getCompany()?.limited) void askCompany(); // project access was switched on a moment ago
  }
  throw new ApiError(res.status, o.failed ?? detailText(data.detail));
}

// While someone has to sign in again, a page that asks every few seconds waits only once.
const waiting = new Map<string, Promise<unknown>>();

async function request<T>(method: string, path: string, body?: unknown, auth = false): Promise<T> {
  async function ask(): Promise<T> {
    const res = await send(method, path, {
      auth,
      accept: "application/json",
      ...(body === undefined ? {} : { type: "application/json", body: JSON.stringify(body) }),
    });
    if (res.status === 204) return undefined as T;
    return (await res.json().catch(() => ({}))) as T;
  }
  if (method !== "GET") return ask();
  if (!getCompany()?.ended) return waitFor(ask());
  const key = `${JSON.stringify(auth)} ${path}`;
  const same = waiting.get(key) ?? ask().finally(() => waiting.delete(key));
  waiting.set(key, same);
  return same as Promise<T>;
}

/** Send raw bytes (an upload chunk). Network errors throw a TypeError, like fetch. */
async function putBytes<T>(path: string, data: Blob, auth = false): Promise<T> {
  return sendBytes<T>("PUT", path, data, auth);
}

async function sendBytes<T>(method: string, path: string, data: Blob, auth = false): Promise<T> {
  const res = await send(method, path, {
    auth,
    accept: "application/json",
    type: "application/octet-stream",
    body: data,
  });
  return (await res.json().catch(() => ({}))) as T;
}

export const api = {
  health: () => request<{ status: string; database: string; version: string }>("GET", "/health"),
  projects: () => request<Project[]>("GET", "/projects"),
  models: () => request<ModelRef[]>("GET", "/models"),
  /** How many investigations each project has. */
  stats: () => request<{ key: string; total: number }[]>("GET", "/stats"),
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

  createUpload: (projectKey: string, filename: string, size: number, parts?: UploadPart[]) =>
    request<Upload>("POST", "/uploads", { project_key: projectKey, filename, size, parts: parts ?? [] }),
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
    /** Only a project with agent_choice takes it. */
    agent?: AgentType;
    model_id: string | null;
    comment_ids: string[];
    files: FilePick[];
    /** One of `Project.graphs`, when there is a choice. */
    graph_version_id?: string;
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
  runPlan: (id: string) => request<RunPlan>("GET", `/investigations/${id}/runs/plan`),
  runAgain: (id: string, modelId: string | null, withChat: boolean, agent?: AgentType, graphId?: string) =>
    request<Investigation>("POST", `/investigations/${id}/runs`, {
      model_id: modelId,
      with_chat: withChat,
      agent,
      graph_version_id: graphId,
    }),
  /** The lists show this run from now on. */
  pickRun: (id: string) => request<Investigation>("POST", `/investigations/${id}/runs/use`),
  /** Two reports, named by run and version: "2.1". */
  compare: (id: string, left: string | null, right: string | null) => {
    const q = new URLSearchParams();
    if (left) q.set("left", left);
    if (right) q.set("right", right);
    return request<Comparison>("GET", `/investigations/${id}/compare?${q}`);
  },
  startStatus: (id: string) => request<StartStatus>("GET", `/investigations/${id}/start`),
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

  reports: (id: string) => request<ReportBrief[]>("GET", `/investigations/${id}/reports`),
  report: (id: string, version: number) =>
    request<Report>("GET", `/investigations/${id}/reports/${version}`),
  reportViews: (id: string, version: number) =>
    request<ReportView[]>("GET", `/investigations/${id}/reports/${version}/views`),
  review: (id: string, version: number, changes: ReviewChange[], comment: string) =>
    request<Turn>("POST", `/investigations/${id}/reports/${version}/review`, { changes, comment }),
  /** The summary as it would go to the ticket. Nothing is posted yet. */
  ticketComment: (id: string, version: number) =>
    request<TicketComment>("GET", `/investigations/${id}/reports/${version}/ticket-comment`),
  postTicketComment: (id: string, version: number, choice: TicketCommentChoice) =>
    request<TicketPost>("POST", `/investigations/${id}/reports/${version}/ticket-comment`, choice),
  /** Adds the project's tag to the ticket, if it isn't there. */
  addTicketTag: (id: string, version: number) =>
    request<TicketTag>("POST", `/investigations/${id}/reports/${version}/ticket-tag`),
  /** The report's HTML (records a view, or a download, under the reader's name). */
  reportHtml: async (id: string, version: number, download = false): Promise<string> =>
    (
      await send("GET", `/investigations/${id}/reports/${version}/html${download ? "?download=true" : ""}`)
    ).text(),

  /** The same report in LUMINA's own layout, which fits half a window. It has no scripts. */
  reportOwnLayout: async (id: string, version: number): Promise<string> =>
    (await send("GET", `/investigations/${id}/reports/${version}/html?own=true`)).text(),

  events: (id: string, after = 0) =>
    request<{ events: TraceEvent[]; last_id: number }>(
      "GET",
      `/investigations/${id}/events?after=${after}`,
    ),
  sendMessage: (id: string, text: string, modelId: string | null, files: FilePick[] = []) =>
    request<Turn>("POST", `/investigations/${id}/messages`, { text, model_id: modelId, files }),
  // To the working agent, between two of its steps. Like cancel: for who started it, and with the admin
  // token for admins.
  /** What became of the message: it waits for the agent, or the agent had ended and it is a new turn. */
  redirect: (id: string, text: string) =>
    request<{ redirect: Redirect | null; turn: Turn | null }>("POST", `/investigations/${id}/redirects`, { text }, true),
  /** Stop searching and write the report with what is there. */
  stopAndReport: (id: string) => request<Redirect>("POST", `/investigations/${id}/stop`, undefined, true),
  /** The report of an investigation that ended without one because someone asked for none. */
  writeReport: (id: string) => request<Turn>("POST", `/investigations/${id}/write-report`, {}),
  takeBack: (id: string, redirectId: string) =>
    request<Redirect>("POST", `/investigations/${id}/redirects/${redirectId}/take-back`, undefined, true),
  /** The sub-agents at work stop, so that the agent reads it soon. */
  dontWait: (id: string, redirectId: string) =>
    request<Redirect>("POST", `/investigations/${id}/redirects/${redirectId}/dont-wait`, undefined, true),
  /** The new turn, or null: then the files are prepared again first. */
  retry: (id: string, modelId: string | null) =>
    request<Turn | null>("POST", `/investigations/${id}/retry`, { model_id: modelId }),
  answer: (id: string, questionId: string, answers: Answer[], skipped: boolean, files: FilePick[] = []) =>
    request<{ status: string }>("POST", `/investigations/${id}/questions/${questionId}/answer`, {
      answers,
      skipped,
      files,
    }),
  // Sends the admin token too when signed in to LUMINA Admin (admins may cancel any run).
  cancel: (id: string) =>
    request<{ turns: number }>("POST", `/investigations/${id}/cancel`, undefined, true),
  /** `onlyRun`: this run, and not the other runs of the same investigation. */
  deletePlan: (id: string, onlyRun = false) =>
    request<DeletePlan>("GET", `/investigations/${id}/delete-plan${onlyRun ? "?only_run=true" : ""}`),
  // Like Cancel: for who started it, and with the admin token for the LUMINA Admin.
  deleteInvestigation: (id: string, mode: DeleteMode, onlyRun = false) =>
    request<DeleteResult>(
      "DELETE",
      `/investigations/${id}?mode=${mode}${onlyRun ? "&only_run=true" : ""}`,
      undefined,
      true,
    ),
  usage: (id: string) => request<Usage>("GET", `/investigations/${id}/usage`),
  notes: (id: string) => request<WorkspaceFile[]>("GET", `/investigations/${id}/notes`),
  faultTree: (id: string) => request<FaultTreeOut>("GET", `/investigations/${id}/fault-tree`),
  addFta: (id: string, modelId: string | null) =>
    request<Turn>("POST", `/investigations/${id}/add-fta`, { model_id: modelId }),
  /** The report's fault tree in the team's format, as a file download (recorded). */
  faultTreeJson: async (id: string, version: number): Promise<Blob> =>
    (await send("GET", `/investigations/${id}/reports/${version}/fault-tree.json`)).blob(),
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

/** Some lines of a log, and what there is to know about the file. */
export interface LogPart {
  path: string;
  size: number;
  /** Lines in the file. */
  total: number;
  first: number;
  lines: LogLine[];
  /** The time of the first and the last line; empty when LUMINA doesn't know them. */
  starts: string;
  ends: string;
}

export interface LogLine {
  text: string;
  level: string | null;
  /** The line is longer than what is shown. */
  cut: boolean;
}

export interface LogFound {
  lines: number[];
  /** Found before the first of these. */
  skipped: number;
  total: number;
  more: boolean;
}

const logCall = <T>(id: string, what: string, path: string, params: Record<string, string | number>) => {
  const q = new URLSearchParams({ path });
  for (const [key, value] of Object.entries(params)) q.set(key, String(value));
  return request<T>("GET", `/investigations/${id}/log${what}?${q}`);
};

export const logApi = {
  lines: (id: string, path: string, first: number, count: number) =>
    logCall<LogPart>(id, "", path, { first, count }),
  /** The lines with this text that are nearest to line ``near``. */
  find: (id: string, path: string, text: string, near: number) =>
    logCall<LogFound>(id, "/find", path, { text, near }),
  /** The first line at or after a time, on the day line ``near`` is from. */
  time: (id: string, path: string, at: string, near: number) =>
    logCall<{ line: number }>(id, "/time", path, { at, near }),
};

// -- a log compared with a good run (backend: harness/compare.py and good_run.py) ---------------------

/** What kind of difference: another order, only with the problem, only in the good run, sooner or later,
 * or much more often. */
export type DifferenceKind = "order" | "problem" | "good" | "time" | "often";

/** A line of a log; `at`: seconds from the line where both logs are lined up. */
export interface PlacedLine {
  line: number;
  at: number | null;
  ref: string;
  note?: string;
}

/** A difference as the agent sees it. */
export interface FoundDifference {
  title: string;
  /** What each log shows, or why it is set aside. Differences that nobody looked at have none. */
  why?: string;
  kind: DifferenceKind | "";
  good: PlacedLine[];
  problem: PlacedLine[];
}

/** What the agent says about a log and the good run. */
export interface GoodRunFound {
  good: { path: string; line: number };
  problem: { path: string; line: number };
  before: number;
  after: number;
  only: string;
  lined_up_at: string;
  summary: string;
  steps: {
    step: string;
    good: PlacedLine | null;
    problem: PlacedLine | null;
    first: boolean;
    good_note?: string;
    problem_note?: string;
  }[];
  first: FoundDifference | null;
  follows: FoundDifference[];
  set_aside: FoundDifference[];
  /** How many it didn't look at; only some of them are listed. */
  not_looked: number;
  not_looked_at: FoundDifference[];
}

export interface TwoLogsLine {
  line: number;
  at: number | null;
  level: string;
  text: string;
}

export interface TwoLogsSide {
  path: string;
  /** The line where the logs are lined up, and its time as the log has it. */
  line: number;
  starts: string;
  /** Lines of the whole file, and the first and last that were compared. */
  lines: number;
  first: number;
  last: number;
}

export interface TwoLogsRow {
  what: "same" | "good" | "problem" | "gap";
  good: TwoLogsLine | null;
  problem: TwoLogsLine | null;
  /** Where the other log has this line. */
  other: TwoLogsLine | null;
  /** Lines that were left out here: the first and the last. */
  good_gap: [number, number] | null;
  problem_gap: [number, number] | null;
  /** Only lines that come all the time in both logs. */
  often: boolean;
  difference: string;
}

export interface TwoLogs {
  good: TwoLogsSide;
  problem: TwoLogsSide;
  /** Seconds after the lined-up line where the comparison ends; null when a log has no times. */
  until: number | null;
  often: number;
  notes: string[];
  rows: TwoLogsRow[];
  differences: { id: string; kind: DifferenceKind; note: string; good: number[]; problem: number[]; title: string }[];
}

/** How much is compared around the line where the logs are lined up. */
export interface TwoLogsAround {
  before?: number;
  after?: number;
  only?: string;
}

export const goodRunApi = {
  /** Mark files as a good run, or take the mark away. The agent hears of it with its next turn. */
  mark: (id: string, paths: string[], good: boolean) =>
    request<void>("PUT", `/investigations/${id}/good-run`, { paths, good_run: good }),
  /** What the agent said, the latest last. */
  found: (id: string) => request<{ comparisons: GoodRunFound[] }>("GET", `/investigations/${id}/good-run`),
  /** Both logs side by side; `good` and `problem` are the same step in both: /inputs/<file>:<line>. */
  compare: (id: string, good: string, problem: string, around: TwoLogsAround = {}) => {
    const q = new URLSearchParams({ good, problem });
    for (const [key, value] of Object.entries(around)) if (value !== undefined && value !== "") q.set(key, String(value));
    return request<TwoLogs>("GET", `/investigations/${id}/good-run/compare?${q}`);
  },
  /** Lines that the comparison left out, with their times from line `zero`. */
  lines: (id: string, zero: string, first: number, count: number) =>
    request<TwoLogsLine[]>(
      "GET",
      `/investigations/${id}/good-run/lines?${new URLSearchParams({ zero, first: String(first), count: String(count) })}`,
    ),
};

export const trackersApi = {
  list: () => request<Tracker[]>("GET", "/admin/trackers", undefined, true),
  create: (body: TrackerChange & { name: string; tracker_type: TrackerType }) =>
    request<Tracker>("POST", "/admin/trackers", body, true),
  update: (id: string, body: TrackerChange) => request<Tracker>("PATCH", `/admin/trackers/${id}`, body, true),
  remove: (id: string) => request<void>("DELETE", `/admin/trackers/${id}`, undefined, true),
  /** Signs in to the server once. */
  test: (id: string) =>
    request<{ ok: boolean; message: string }>("POST", `/admin/trackers/${id}/test`, undefined, true),
};

/** What the server says to an ID and a password. Without a token, something is still missing. */
export type LoginAnswer = Omit<Login, "token"> & {
  token: string | null;
  /** This is a first password: ask again with one of their own. */
  must_change: boolean;
  /** Several people use this ID, and nobody has typed a name here. */
  name_needed: boolean;
};

/** Logging in with an ID and a password: one login for everything that the person's roles open. */
export const loginApi = {
  /** Keeps the login for this browser once the answer has a token. */
  signIn: async (login_id: string, password: string, new_password?: string): Promise<LoginAnswer> => {
    const said = await request<LoginAnswer>("POST", "/auth/login", { login_id, password, new_password });
    if (said.token) {
      keepLogin(said, said.token);
      void askCompany(); // who the LUMINA Admins are
    }
    return said;
  },
  signOut: async () => {
    await request<void>("POST", "/auth/logout", undefined, true).catch(() => undefined);
    setLogin(null);
  },
  /** This sign-in goes on, every other one with the same login ends. */
  changePassword: (current_password: string, new_password: string) =>
    request<void>("POST", "/auth/password", { current_password, new_password }, true),
};

/** LLM endpoints, for LUMINA Admins. */
export const endpointsApi = {
  list: () => request<LlmEndpoint[]>("GET", "/admin/llm-endpoints", undefined, true),
  create: (body: LlmEndpointBody) => request<LlmEndpoint>("POST", "/admin/llm-endpoints", body, true),
  update: (id: string, body: LlmEndpointBody) =>
    request<LlmEndpoint>("PATCH", `/admin/llm-endpoints/${id}`, body, true),
  remove: (id: string) => request<void>("DELETE", `/admin/llm-endpoints/${id}`, undefined, true),
  /** What is typed and not saved yet; with an id, its stored key is used if none is given. */
  try: (body: LlmEndpointBody & { id?: string; deployment: string }) =>
    request<{ ok: boolean; message: string }>("POST", "/admin/llm-endpoints/test", body, true),
  /** Asks each model that people can pick, or only the deployment. */
  test: (id: string, deployment = "") =>
    request<{ ok: boolean; message: string }>("POST", `/admin/llm-endpoints/${id}/test`, { deployment }, true),
};

export const adminApi = {
  /** Is there an ID that opens LUMINA Admin? */
  status: () => request<{ has_login: boolean }>("GET", "/admin/status"),
  session: () => request<AdminSession>("GET", "/admin/session", undefined, true),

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
    /** A connection, or only its type while there is none yet. */
    tracker_id?: string;
    tracker_type?: TrackerType;
    ticket_prefixes?: string[];
    default_model_id: string | null;
  }) => request<AdminProject>("POST", "/admin/projects", body, true),
  updateProject: (
    id: string,
    body: Partial<{
      name: string;
      description: string;
      tracker_id: string;
      clear_tracker: boolean;
      tracker_type: TrackerType;
      ticket_prefixes: string[];
      ticket_tag: string;
      auto_tag: boolean;
      agent_choice: boolean;
      default_model_id: string | null;
      clear_default_model: boolean;
    }>,
  ) => request<AdminProject>("PATCH", `/admin/projects/${id}`, body, true),
  /** Asks Jira or RTC if the service account may add the project's tag. */
  checkTicketTag: (id: string) =>
    request<{ ok: boolean; message: string }>("POST", `/admin/projects/${id}/ticket-tag/check`, undefined, true),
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
    endpoint_id: string | null;
    context_window: number;
    soft_limit_tokens: number | null;
    hard_limit_tokens: number | null;
    enabled: boolean;
    notes: string;
    effort: ModelEffort;
  }) => request<LlmModel>("POST", "/admin/models", body, true),
  tryModel: (body: {
    deployment: string;
    provider: ModelProvider;
    endpoint_id: string | null;
    effort: ModelEffort;
  }) =>
    request<{ ok: boolean; message: string }>("POST", "/admin/models/test", body, true),
  updateModel: (id: string, body: Partial<Omit<LlmModel, "id" | "created_at" | "updated_at">>) =>
    request<LlmModel>("PATCH", `/admin/models/${id}`, body, true),

  testModel: (id: string) =>
    request<{ ok: boolean; message: string }>("POST", `/admin/models/${id}/test`, undefined, true),
  harness: () => request<HarnessSettings>("GET", "/admin/harness", undefined, true),
  saveHarness: (body: HarnessSettings) =>
    request<HarnessSettings>("PUT", "/admin/harness", body, true),

  home: () => request<AdminHome>("GET", "/admin/home", undefined, true),
  audit: (params: { entity?: string; actor?: string; before_id?: number; project_id?: string; limit?: number }) => {
    const q = new URLSearchParams();
    if (params.project_id) q.set("project_id", params.project_id);
    if (params.limit) q.set("limit", String(params.limit));
    if (params.entity) q.set("entity", params.entity);
    if (params.actor) q.set("actor", params.actor);
    if (params.before_id) q.set("before_id", String(params.before_id));
    return request<AuditPage>("GET", `/admin/audit?${q}`, undefined, true);
  },
};

const g = (key: string) => `/projects/${encodeURIComponent(key)}/graphs`;

/** A project's code graph page (phase 5): its Graph Manager, its Project Admin or a LUMINA Admin. */
export const graphApi = {
  page: (key: string) => request<GraphPage>("GET", g(key), undefined, true),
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
  ) => request<GraphVersion>("POST", g(key), body, true),
  version: (key: string, id: string) =>
    request<GraphVersion>("GET", `${g(key)}/${id}`, undefined, true),
  putChunk: (key: string, id: string, offset: number, data: Blob) =>
    putBytes<GraphVersion>(`${g(key)}/${id}/content?offset=${offset}`, data, true),
  complete: (key: string, id: string) =>
    request<GraphVersion>("POST", `${g(key)}/${id}/complete`, undefined, true),
  graphMd: async (key: string, id: string): Promise<string> =>
    (await send("GET", `${g(key)}/${id}/graph.md`, { auth: true })).text(),
  setNotes: (key: string, id: string, notes: string) =>
    request<GraphVersion>("PUT", `${g(key)}/${id}/notes`, { notes }, true),
  /** `hold`: stay on this version (true) or let the next new graph go live (false). */
  makeLive: (
    key: string,
    id: string,
    confirmWarnings: boolean,
    overrideReason = "",
    hold?: boolean,
    /** What the agent gets when the source code doesn't fit this version. */
    source?: "with" | "without",
    /** When several can be live: chosen at first, or not. */
    first?: boolean,
  ) =>
    request<GraphVersion>(
      "POST",
      `${g(key)}/${id}/live`,
      {
        confirm_warnings: confirmWarnings,
        override_reason: overrideReason,
        hold: hold ?? null,
        source: source ?? null,
        default: first ?? null,
      },
      true,
    ),
  /** People can't choose this version for new investigations any more. */
  takeOut: (key: string, id: string) =>
    request<GraphVersion>("POST", `${g(key)}/${id}/take-out`, undefined, true),
  /** LUMINA Admin: may several versions be live at the same time? */
  choice: () => request<GraphChoiceAdmin>("GET", "/admin/graph-choice", undefined, true),
  switchChoice: (on: boolean) => request<GraphChoiceAdmin>("PUT", "/admin/graph-choice", { on }, true),
  /** The folder has the source code of this version now: read it again. */
  takeSource: (key: string, id: string) =>
    request<GraphVersion>("POST", `${g(key)}/${id}/source`, undefined, true),
  /** The graphs that come in by themselves: change what the project says about them. */
  setUpdates: (key: string, body: { hold?: boolean; quiet_days?: number; settled_number?: number }) =>
    request<GraphUpdates>("PUT", `${g(key)}/updates`, body, true),
  /** Look into the project's folder for a new graph now. */
  look: (key: string) => request<GraphUpdates>("POST", `${g(key)}/look`, undefined, true),
  /** LUMINA Admin: the switch, and how every project stands. */
  updates: () => request<GraphUpdatesAdmin>("GET", "/admin/graph-updates", undefined, true),
  switchUpdates: (on: boolean) =>
    request<GraphUpdatesAdmin>("PUT", "/admin/graph-updates", { on }, true),
  remove: (key: string, id: string) =>
    request<GraphVersion>("DELETE", `${g(key)}/${id}`, undefined, true),
};

const src = (key: string) => `/projects/${encodeURIComponent(key)}/source`;

/** The source code for the agent (docs/21): only LUMINA Admins change it. */
export const sourceApi = {
  page: (key: string) => request<SourcePage>("GET", src(key), undefined, true),
  /** Read the folder and compare it with the live graph. Ask with `page` until it is done. */
  check: (key: string, folder: string) =>
    request<SourcePage>("POST", `${src(key)}/check`, { folder }, true),
  turnOn: (key: string, copyId: string, leftOut: string[], reason = "") =>
    request<SourcePage>("POST", `${src(key)}/on`, { copy_id: copyId, left_out: leftOut, reason }, true),
  setFolders: (key: string, leftOut: string[]) =>
    request<SourcePage>("PUT", `${src(key)}/folders`, { left_out: leftOut }, true),
  turnOff: (key: string, deleteCopies: boolean) =>
    request<SourcePage>("POST", `${src(key)}/off`, { delete_copies: deleteCopies }, true),
};

// --- Phase 6: agent setup, script approvals, the Python sandbox ------------------------------

export type ApprovalStatus = "approved" | "pending" | "rejected";

export interface SetupProblem {
  path: string;
  message: string;
  level: "error" | "warning";
}

export interface SetupFile {
  path: string;
  bytes: number;
  sha256: string;
  /** Against the live version. */
  change: "same" | "added" | "changed";
  approval: ApprovalStatus | null;
}

export interface SetupSkill {
  name: string;
  description: string;
  scope: "global" | "project";
  pinned: boolean;
  overrides_global: boolean;
}

export interface SetupSubagent {
  name: string;
  description: string;
  model: string | null;
  tools: string[] | null;
  skills: string[];
}

export interface SetupScript {
  name: string;
  description: string;
  script: string;
  args: { name: string; type: string; required: boolean; description: string }[];
  approval: ApprovalStatus;
}

export type ItemKind = "instructions" | "skill" | "doc" | "subagent" | "script";
export type SetupArg = SetupScript["args"][number];

/** A skill, document, sub-agent or script of an agent setup, or its instructions. */
export interface SetupItem {
  kind: ItemKind;
  name: string;
  description: string;
  /** What is not "live" goes live with the next version. */
  state: "live" | "new" | "changed" | "removed";
  files: string[];
  pinned: boolean;
  /** How many errors keep it from going live. */
  problems: number;
  approval: ApprovalStatus | null;
  overrides_global: boolean;
  /** A skill that an admin turned off in All skills. */
  off?: boolean;
}

/** What LUMINA found in an uploaded file. "files": several things. */
export interface SetupFound {
  kind: ItemKind | "files";
  sure: boolean;
  name: string;
  description: string;
  text: string;
  files: Record<string, string>;
  args: SetupArg[];
  note: string;
  items: SetupItem[];
}

/** Add or change one of them. What is left out stays as it is. */
export interface SetupItemChange {
  kind: ItemKind | "files";
  name?: string;
  description?: string;
  text?: string;
  files?: Record<string, string>;
  args?: SetupArg[];
  /** Make this one live now, and only this one. */
  live: boolean;
}

export interface SetupContents {
  files: SetupFile[];
  problems: SetupProblem[];
  bytes: number;
  agents_md: boolean;
  skills: SetupSkill[];
  subagents: SetupSubagent[];
  scripts: SetupScript[];
  docs: number;
}

export interface SetupVersion {
  number: number;
  note: string;
  created_by: string;
  created_role: string;
  created_at: string;
  live: boolean;
  files: number;
  bytes: number;
  added: string[];
  removed: string[];
  changed: string[];
}

export interface SetupAccess {
  role: "lumina_admin" | "project_admin";
  actor: string;
  project_key: string | null;
  expires_at: string;
  can_approve: boolean;
  by_password: boolean;
}

export interface SetupTestRun {
  id: string;
  title: string;
  status: InvestigationStatus;
  created_at: string;
  started_by: string;
  source: string;
  of_id: string | null;
  of_title: string | null;
  of_ticket_key: string | null;
  of_root_cause_label: RootLabel | null;
  of_root_cause: string | null;
  report_version: number | null;
  root_cause_label: RootLabel | null;
  root_cause: string | null;
  cost: number;
}

export interface SetupPage {
  scope: "global" | "project";
  project_key: string | null;
  project_name: string | null;
  access: SetupAccess | null;
  /** Someone signed in whose roles don't open this page. */
  signed_in_as: string | null;
  live_number: number | null;
  has_draft: boolean;
  draft_base: number | null;
  draft_by: string;
  draft_at: string | null;
  draft_changed: boolean;
  contents: SetupContents | null;
  /** The same as contents, as skills, documents and so on. */
  items: SetupItem[];
  /** For a project: what every project has. */
  global_items: SetupItem[];
  versions: SetupVersion[];
  test_runs: SetupTestRun[];
  tools: string[];
  models: string[];
  global_skills: string[];
  sandbox_on: boolean;
  max_file_bytes: number;
  max_bundle_bytes: number;
}

export interface SetupFileText {
  path: string;
  content: string;
  sha256: string;
  approval: ApprovalStatus | null;
}

export interface SetupDiff {
  old: string;
  new: string;
  files: { path: string; status: "added" | "removed" | "changed"; diff: string; cut: boolean }[];
}

export interface ScriptApproval {
  id: string;
  path: string;
  sha256: string;
  status: ApprovalStatus;
  requested_by: string;
  requested_at: string;
  decided_by: string;
  decided_at: string | null;
  reason: string;
  bytes: number;
  scope: "global" | "project";
  project_key: string | null;
  project_name: string | null;
  in_live: boolean;
  in_draft: boolean;
  content?: string | null;
}

export interface SandboxSettings {
  engine: string;
  command: string;
  image: string;
  timeout_seconds: number;
  memory_mb: number;
  cpus: number;
  pids_limit: number;
  tmp_mb: number;
  selinux_relabel: boolean;
  engines?: string[];
}

/** "global" (LUMINA Admin) or a project key (its Project Admin, or the LUMINA Admin). */
export type SetupScope = string;

const sp = (scope: SetupScope) =>
  `/agent-setup/${scope === "global" ? "global" : encodeURIComponent(scope)}`;

export const setupApi = {
  page: (scope: SetupScope) => request<SetupPage>("GET", sp(scope), undefined, true),
  file: (scope: SetupScope, path: string, which = "draft") =>
    request<SetupFileText>(
      "GET",
      `${sp(scope)}/file?${new URLSearchParams({ path, which })}`,
      undefined,
      true,
    ),
  saveFile: (scope: SetupScope, path: string, content: string) =>
    request<SetupPage>(
      "PUT",
      `${sp(scope)}/draft/file?${new URLSearchParams({ path })}`,
      { content },
      true,
    ),
  remove: (scope: SetupScope, path: string) =>
    request<SetupPage>(
      "DELETE",
      `${sp(scope)}/draft/file?${new URLSearchParams({ path })}`,
      undefined,
      true,
    ),
  recognize: (scope: SetupScope, file: File, hint = "") =>
    sendBytes<SetupFound>(
      "POST",
      `${sp(scope)}/recognize?${new URLSearchParams({ filename: file.name, hint })}`,
      file,
      true,
    ),
  saveItem: (scope: SetupScope, change: SetupItemChange) =>
    request<SetupPage>("PUT", `${sp(scope)}/item`, change, true),
  removeItem: (scope: SetupScope, kind: ItemKind, name: string, live: boolean) =>
    request<SetupPage>(
      "DELETE",
      `${sp(scope)}/item?${new URLSearchParams({ kind, name, live: String(live) })}`,
      undefined,
      true,
    ),
  /** A zip (into prefix), or one text file at path. */
  upload: (scope: SetupScope, data: Blob, opts: { path?: string; prefix?: string }) => {
    const q = new URLSearchParams();
    if (opts.path) q.set("path", opts.path);
    if (opts.prefix) q.set("prefix", opts.prefix);
    return sendBytes<SetupPage>("POST", `${sp(scope)}/draft/upload?${q}`, data, true);
  },
  discard: (scope: SetupScope) =>
    request<SetupPage>("POST", `${sp(scope)}/draft/discard`, undefined, true),
  draftFrom: (scope: SetupScope, number: number) =>
    request<SetupPage>("POST", `${sp(scope)}/draft/from/${number}`, undefined, true),
  publish: (scope: SetupScope, note: string) =>
    request<SetupPage>("POST", `${sp(scope)}/publish`, { note }, true),
  makeLive: (scope: SetupScope, number: number) =>
    request<SetupPage>("POST", `${sp(scope)}/versions/${number}/live`, undefined, true),
  diff: (scope: SetupScope, old: string, next: string) =>
    request<SetupDiff>(
      "GET",
      `${sp(scope)}/diff?${new URLSearchParams({ old, new: next })}`,
      undefined,
      true,
    ),
  /** The files as a zip, downloaded by the browser. */
  download: async (scope: SetupScope, which: string) => {
    const res = await send("GET", `${sp(scope)}/download?which=${encodeURIComponent(which)}`, {
      auth: true,
      failed: "The download failed.",
    });
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = `lumina-agent-setup-${scope}-${which}.zip`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
  candidates: (scope: SetupScope, q = "") =>
    request<InvestigationBrief[]>(
      "GET",
      `${sp(scope)}/investigations?${new URLSearchParams({ q })}`,
      undefined,
      true,
    ),
  startTestRun: (scope: SetupScope, investigationId: string, source: string) =>
    request<SetupTestRun>(
      "POST",
      `${sp(scope)}/test-runs`,
      { investigation_id: investigationId, source },
      true,
    ),
};

export const scriptsApi = {
  list: (status?: ApprovalStatus) =>
    request<ScriptApproval[]>(
      "GET",
      `/admin/scripts${status ? `?status=${status}` : ""}`,
      undefined,
      true,
    ),
  get: (id: string) => request<ScriptApproval>("GET", `/admin/scripts/${id}`, undefined, true),
  approve: (id: string, reason = "") =>
    request<ScriptApproval>("POST", `/admin/scripts/${id}/approve`, { reason }, true),
  reject: (id: string, reason: string) =>
    request<ScriptApproval>("POST", `/admin/scripts/${id}/reject`, { reason }, true),
};

export const sandboxApi = {
  get: () => request<SandboxSettings>("GET", "/admin/sandbox", undefined, true),
  save: (body: SandboxSettings) =>
    request<SandboxSettings>("PUT", "/admin/sandbox", body, true),
  test: () => request<{ ok: boolean; text: string }>("POST", "/admin/sandbox/test", undefined, true),
};

// --- MCP keys (phase 8) ----------------------------------------------------------------

export interface McpKey {
  id: string;
  user_name: string;
  note: string;
  prefix: string;
  created_by: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
  revoked_by: string;
  /** Whose it is, also through a name they typed before. */
  person_id: string | null;
  /** blocked: its person is. asleep: its person hasn't signed in for too long. */
  state: "active" | "revoked" | "blocked" | "asleep";
  /** With company sign-in on: when it stops, unless its person signs in again. */
  works_until: string | null;
  /** Its person made it, on the page MCP guide. */
  by_themselves: boolean;
  /** Project access is on, and it belongs to nobody. */
  opens_nothing: boolean;
}

export interface McpKeyCreated extends McpKey {
  key: string; // shown once
}

export const mcpKeysApi = {
  list: () => request<McpKey[]>("GET", "/admin/mcp-keys", undefined, true),
  /** For a person or, only while company sign-in is off, for a typed name. */
  create: (body: { user_name: string } | { person_id: string }, note: string) =>
    request<McpKeyCreated>("POST", "/admin/mcp-keys", { ...body, note }, true),
  revoke: (id: string) => request<McpKey>("POST", `/admin/mcp-keys/${id}/revoke`, undefined, true),
  /** Who makes them once company sign-in is on. */
  makers: () => request<{ makers: McpKeyMakers }>("GET", "/admin/mcp-keys/makers", undefined, true),
  setMakers: (makers: McpKeyMakers) =>
    request<{ makers: McpKeyMakers }>("PUT", "/admin/mcp-keys/makers", { makers }, true),
};

export type McpKeyMakers = "everyone" | "admins";

export interface ContactPerson {
  name: string;
  /** What to ask them about. */
  about: string;
  email: string;
  phone: string;
}

/** Whom to ask about LUMINA, as LUMINA Admins entered it. */
export interface Contact {
  people: ContactPerson[];
  text: string;
}

export const contactApi = {
  get: () => request<Contact>("GET", "/contact"),
  save: (contact: Contact) => request<Contact>("PUT", "/admin/contact", contact, true),
};

/** A made-up report in the template that new reports use. */
export interface ReportExample {
  html: string;
  scripts: boolean;
  /** In a template that a LUMINA Admin uploaded. */
  custom: boolean;
}

export const reportExample = () => request<ReportExample>("GET", "/report-example");

/** One of the person's own keys. */
export interface OwnMcpKey {
  id: string;
  /** Its name, such as "my laptop". */
  note: string;
  prefix: string;
  created_at: string;
  last_used_at: string | null;
}

export interface OwnMcpKeyCreated extends OwnMcpKey {
  key: string; // shown once
}

export interface OwnMcpKeys {
  /** Company sign-in is on, and everyone makes their own. Else a LUMINA Admin makes them. */
  can_make: boolean;
  keys: OwnMcpKey[];
}

export const ownMcpKeysApi = {
  list: () => request<OwnMcpKeys>("GET", "/mcp-keys"),
  make: (note: string) => request<OwnMcpKeyCreated>("POST", "/mcp-keys", { note }),
  remove: (id: string) => request<void>("POST", `/mcp-keys/${id}/revoke`),
};

// --- The decision model for tool results -------------------------------------------------

export type DecisionMode = "off" | "watch" | "on";
export type OutputCheckFilter = "wrong" | "nothing" | "unsure" | "failed" | "all";

export interface DecisionSettings {
  model_id: string | null;
  default_mode: "off" | "watch";
  min_tokens: number;
  max_tokens: number;
  timeout_seconds: number;
  tools: string[];
}

export interface DecisionProject {
  id: string;
  key: string;
  name: string;
  /** Its own setting; null follows the default. */
  setting: DecisionMode | null;
  /** What it does now. */
  mode: DecisionMode;
  /** Set to on, but for another model or older instructions: it only watches. */
  paused: boolean;
  checked: number;
  nothing: number;
  unsure: number;
  failed: number;
  measured: number;
  wrong: number;
  hidden: number;
  opened: number;
  saved_tokens: number;
  cost: number;
  cost_missing: boolean;
  /** Why hiding shouldn't be on yet; empty when it may. */
  blocker: string;
}

export interface DecisionState extends DecisionSettings {
  model_name: string | null;
  all_tools: string[];
  needed: number;
  projects: DecisionProject[];
}

export interface OutputCheck {
  id: number;
  investigation_id: string;
  project_key: string;
  ticket_key: string | null;
  title: string;
  call_number: number;
  tool: string;
  args: Record<string, unknown>;
  agent: string;
  model_name: string;
  mode: string;
  answer: "relevant" | "nothing" | "unsure" | "failed";
  reason: string;
  noticed: string;
  hidden: boolean;
  opened: boolean;
  wrong: boolean;
  wrong_refs: string[];
  saved_tokens: number;
  ms: number;
  created_at: string;
}

export const decisionApi = {
  get: () => request<DecisionState>("GET", "/admin/decision-model", undefined, true),
  save: (body: DecisionSettings) => request<DecisionState>("PUT", "/admin/decision-model", body, true),
  setProject: (id: string, mode: DecisionMode | null, reason: string) =>
    request<DecisionProject>("PUT", `/admin/decision-model/projects/${id}`, { mode, reason }, true),
  checks: (show: OutputCheckFilter, project: string | null, before?: number) => {
    const q = new URLSearchParams({ show });
    if (project) q.set("project_id", project);
    if (before) q.set("before_id", String(before));
    return request<{ checks: OutputCheck[]; more: boolean }>(
      "GET",
      `/admin/decision-model/checks?${q}`,
      undefined,
      true,
    );
  },
};

// --- Deleting old investigations and freeing the disk ----------------------------------------

/** "files": the log files go, the report and the conversation stay. "all": everything goes. */
export type DeleteMode = "files" | "all";

export interface DeleteSkipped {
  id: string;
  title: string;
  reason: string;
}

export interface DeletePlan {
  investigations: number;
  /** Other runs of these investigations, which go too. */
  runs?: number;
  test_runs: number;
  reports: number;
  files_bytes: number;
  all_bytes: number;
  skipped: DeleteSkipped[];
}

export interface DeleteResult {
  investigations: number;
  test_runs: number;
  freed_bytes: number;
  skipped: DeleteSkipped[];
}

export interface StorageState {
  disk_total: number;
  disk_free: number;
  stored_files: number;
  stored_bytes: number;
  unused_files: number;
  unused_bytes: number;
  investigations: number;
}

export interface StorageInvestigation {
  id: string;
  project_key: string;
  project_name: string;
  project_deleted: boolean;
  ticket_key: string | null;
  title: string;
  started_by: string;
  created_at: string;
  last_activity: string;
  status: InvestigationStatus;
  report_version: number | null;
  root_cause_label: RootLabel | null;
  /** 1: it was never run again. */
  runs?: number;
  test_runs: number;
  bytes: number;
  files_deleted_at: string | null;
  files_deleted_by: string | null;
}

export interface StorageFilters {
  project_id: string;
  q: string;
  /** No activity for this many days; null for any time. */
  older_than_days: number | null;
  kept: "with_files" | "files_deleted" | "any";
  sort: "oldest" | "largest";
}

/** LUMINA Admin's Storage page. */
export const storageApi = {
  state: () => request<StorageState>("GET", "/admin/storage", undefined, true),
  deleteUnused: () => request<DeleteResult>("DELETE", "/admin/storage/unused", undefined, true),
  investigations: (f: StorageFilters, limit: number, offset: number) => {
    const q = new URLSearchParams({ kept: f.kept, sort: f.sort, limit: String(limit), offset: String(offset) });
    if (f.project_id) q.set("project_id", f.project_id);
    if (f.q.trim()) q.set("q", f.q.trim());
    if (f.older_than_days) q.set("older_than_days", String(f.older_than_days));
    return request<{ items: StorageInvestigation[]; ids: string[] }>(
      "GET",
      `/admin/storage/investigations?${q}`,
      undefined,
      true,
    );
  },
  plan: (ids: string[]) =>
    request<DeletePlan>("POST", "/admin/storage/investigations/plan", { ids }, true),
  remove: (ids: string[], mode: DeleteMode) =>
    request<DeleteResult>("POST", "/admin/storage/investigations/delete", { ids, mode }, true),
};

// --- Health: does LUMINA work, and how long does everything take? ---------------------------------
// Times are in milliseconds. What the values mean: backend/lumina/services/health.py and
// health_numbers.py.

export type HealthState = "fail" | "warn" | "ok" | "off";
export type HealthHour = "" | "idle" | "ok" | "warn" | "fail";
export type HealthDays = "1" | "7" | "30";

/** Something that LUMINA needs in order to work. */
export interface HealthPart {
  id: string;
  kind: string;
  name: string;
  state: HealthState;
  /** When it began to be like this. */
  since: string;
  /** False: nobody needed it lately, so nothing says that it works. */
  used: boolean;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  facts: Record<string, any>;
}

export interface HealthNow {
  checked_at: string | null;
  parts: (HealthPart & { hours: HealthHour[] })[];
  running: {
    id: string;
    title: string;
    ticket_key: string | null;
    project_name: string;
    test_run: boolean;
    seconds: number;
    doing: string;
    name: string;
    step_seconds: number;
  }[];
  waiting: number;
  places: number;
  /** The last 24 hours, and the 24 hours before. */
  days: { done: number; failed: number; p50: number | null; longest_wait: number | null }[];
  /** What failed because of a part that works again. */
  again: { part_id: string; name: string; kind: string; investigations: string[] }[];
}

export type HealthLimits = Record<string, number>;

export interface HealthSpread {
  count: number;
  p50: number | null;
  p95: number | null;
  p99: number | null;
  longest: number | null;
}

export interface HealthNumber {
  key: string;
  group: "work" | "models" | "tools" | "connections" | "lumina";
  name: string;
  /** All, also those that went wrong. The times are only of those that worked. */
  count: number;
  errors: number;
  now: HealthSpread;
  before: HealthSpread;
  trend: (number | null)[];
  tokens_per_second: number | null;
  read_p95: number | null;
  cached_share: number | null;
  limited: number;
}

export interface HealthLevel {
  kind: "cpu" | "memory" | "busy" | "connections";
  full: number;
  now: number | null;
  p95: number | null;
  most: number | null;
  trend: (number | null)[];
}

export interface HealthFailure {
  /** Of the work, for its timeline. */
  id: number;
  investigation_id: string;
  title: string;
  ticket_key: string | null;
  project_name: string;
  model_name: string;
  reason: string;
  error: string;
  by: string;
  at: string;
  kind: string;
  status: string;
  can: boolean;
}

export interface HealthFailures {
  edges: string[];
  parts: { done: number; failed: number }[];
  now: { done: number; failed: number };
  before: { done: number; failed: number };
  failures: HealthFailure[];
  tool_errors: number;
  time_limits: number;
  tags: number;
  downloads: number;
}

export interface HealthTimes {
  done: number;
  steps: { step: string; now: number | null; before: number | null }[];
  /** All projects first, with no name. */
  logs: { name: string; now: number | null; before: number | null }[];
  longest: {
    id: number;
    title: string;
    ticket_key: string | null;
    agent: AgentType;
    model_name: string;
    total_ms: number;
  }[];
  numbers: HealthNumber[];
}

export interface HealthTimeline {
  investigation_id: string;
  title: string;
  ticket_key: string | null;
  project_name: string;
  agent: AgentType;
  model_name: string;
  by: string;
  start: string;
  kind: string;
  reason: string;
  error: string;
  took: Record<string, number>;
  usual: Record<string, { p50: number | null; p95: number | null }>;
  bars: { lane: string; start_ms: number; ms: number; name: string; agent: string; failed: boolean }[];
}

/** Which time and project the numbers are of. A day begins at midnight here. */
export interface HealthFilter {
  days: HealthDays;
  /** Empty: all projects. */
  project: string;
}

function healthQuery(f: HealthFilter, more: Record<string, string> = {}) {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return new URLSearchParams({
    ...more,
    days: f.days,
    ...(zone ? { zone } : {}),
    ...(f.project ? { project_id: f.project } : {}),
  });
}

export const healthApi = {
  now: () => request<HealthNow>("GET", "/admin/health", undefined, true),
  /** Looks at everything now, which can take some seconds. */
  check: () => request<HealthNow>("POST", "/admin/health/check", undefined, true),
  chart: (partId: string) =>
    request<{ at: string; value: number | null }[]>(
      "GET",
      `/admin/health/parts/${encodeURIComponent(partId)}/chart`,
      undefined,
      true,
    ),
  tryAgain: (ids: string[]) =>
    request<{ count: number; problems: string[] }>("POST", "/admin/health/try-again", { investigation_ids: ids }, true),
  limits: () =>
    request<{ limits: HealthLimits; choices: Record<string, number[]> }>("GET", "/admin/health/limits", undefined, true),
  saveLimits: (limits: HealthLimits) => request<unknown>("PUT", "/admin/health/limits", limits, true),
  failures: (f: HealthFilter) =>
    request<HealthFailures>("GET", `/admin/health/failures?${healthQuery(f)}`, undefined, true),
  times: (f: HealthFilter) => request<HealthTimes>("GET", `/admin/health/times?${healthQuery(f)}`, undefined, true),
  numbers: (f: HealthFilter) =>
    request<{ edges: string[]; numbers: HealthNumber[]; server: HealthLevel[] }>(
      "GET",
      `/admin/health/numbers?${healthQuery(f)}`,
      undefined,
      true,
    ),
  numberChart: (f: HealthFilter, key: string) =>
    request<{ edges: string[]; parts: HealthSpread[] }>(
      "GET",
      `/admin/health/numbers/chart?${healthQuery(f, { key })}`,
      undefined,
      true,
    ),
  work: (id: string) => request<HealthTimeline>("GET", `/admin/health/work/${id}`, undefined, true),
};

// --- Root cause feedback: was the root cause right? -----------------------------------------------

export type Verdict = "right" | "partly" | "wrong";

/** What LUMINA asks before a new investigation, about the person's last one. */
export interface FeedbackQuestion {
  investigation_id: string;
  ticket_key: string | null;
  title: string;
  started_at: string;
  version: number;
  agent: AgentType;
  label: EvidenceLabel;
  cause: string;
  root_cause: string;
}

/** What the person who asks answered, for one report version. */
export interface FeedbackAnswer {
  version: number;
  verdict: Verdict;
  comment: string;
  answered_at: string;
}

export interface VerdictCounts {
  right: number;
  partly: number;
  wrong: number;
}

export interface FeedbackGroup extends VerdictCounts {
  value: string;
  name: string;
}

export type FeedbackSplit = "project" | "model" | "label" | "agent";

export interface FeedbackResults extends VerdictCounts {
  /** Investigations with a report. */
  reports: number;
  later: number;
  skipped: number;
  no_reply: number;
  not_asked: number;
  /** By the month of the report ("2026-12"), oldest first. */
  months: FeedbackGroup[];
  /** There are answers for older reports than these months. */
  months_before: boolean;
  by: Record<FeedbackSplit, FeedbackGroup[]>;
}

export interface FeedbackPage {
  /** Empty: all projects. */
  project_key: string | null;
  project_name: string | null;
  access: Pick<GraphAccess, "role" | "actor" | "by_password"> | null;
  signed_in_as: string | null;
  results: FeedbackResults | null;
}

/** An investigation, what its report said, and the answer that counts. */
export interface FeedbackItem {
  investigation_id: string;
  ticket_key: string | null;
  title: string;
  project_key: string;
  project_name: string;
  agent: AgentType;
  model_name: string;
  version: number;
  reported_at: string;
  label: EvidenceLabel;
  root_cause: string;
  verdict: Verdict;
  comment: string;
  answered_by: string;
  answered_at: string;
}

export interface FeedbackDetail extends FeedbackItem {
  /** All of them, the last one first. */
  answers: Pick<FeedbackItem, "verdict" | "comment" | "answered_by" | "answered_at" | "version">[];
  /** Versions of the agent setup it was made with. */
  setup: { global?: number | null; project?: number | null };
  graph_label: string;
}

const ALL_PROJECTS = "all";
const results = (project: string) => `/feedback/results/${encodeURIComponent(project || ALL_PROJECTS)}`;

export const feedbackApi = {
  /** null: nothing to ask. */
  question: () => request<FeedbackQuestion | null>("GET", "/feedback/question"),
  reply: (id: string, reply: "shown" | "later" | "skip") =>
    request<void>("POST", `/investigations/${id}/feedback/question`, { reply }),
  own: (id: string) => request<FeedbackAnswer[]>("GET", `/investigations/${id}/feedback`),
  answer: (id: string, version: number, verdict: Verdict, comment: string, place: "question" | "report") =>
    request<FeedbackAnswer>("PUT", `/investigations/${id}/feedback`, { version, verdict, comment, place }),
  /** For admins. ``project`` is a key, or "" for all projects. */
  results: (project: string, days: number | null) =>
    request<FeedbackPage>("GET", `${results(project)}${days ? `?days=${days}` : ""}`, undefined, true),
  answers: (
    project: string,
    days: number | null,
    verdicts: Verdict[],
    only: { by: FeedbackSplit; value: string } | null,
    limit: number,
    offset: number,
  ) => {
    const q = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    for (const v of verdicts) q.append("verdict", v);
    if (days) q.set("days", String(days));
    if (only) {
      q.set("by", only.by);
      q.set("value", only.value);
    }
    return request<FeedbackItem[]>("GET", `${results(project)}/answers?${q}`, undefined, true);
  },
  one: (project: string, id: string) =>
    request<FeedbackDetail>("GET", `${results(project)}/answers/${id}`, undefined, true),
};

// --- report templates (docs/19) --------------------------------------------------------

export interface ReportLayout {
  number: number;
  filename: string;
  size: number;
  scripts: boolean;
  warnings: string[];
  /** Titles of the report's sections it shows, and of the ones it leaves out. */
  shows: string[];
  leaves_out: string[];
  uploaded_by: string;
  created_at: string;
  live_for: OlderAgent[];
  reports: number;
}

export interface ReportLayouts {
  /** The template new reports use; null is LUMINA's own layout. "rca_fta" is for reports with a log
   * of the failure, "fta" for those without one, "rca" for the older agent RCA. */
  live: Record<OlderAgent, number | null>;
  layouts: ReportLayout[];
}

export interface ReportLayoutPreview {
  html: string;
  scripts: boolean;
  label: string;
}

/** LUMINA Admin's Report template page. */
export const reportLayoutsApi = {
  list: () => request<ReportLayouts>("GET", "/admin/report-layouts", undefined, true),
  /** One with errors isn't saved: ``layout`` is null and ``errors`` says what to fix. */
  upload: (file: File) =>
    sendBytes<{ layout: ReportLayout | null; errors: string[] }>(
      "POST",
      `/admin/report-layouts?name=${encodeURIComponent(file.name.slice(-200))}`,
      file,
      true,
    ),
  setLive: (agent: OlderAgent, number: number | null) =>
    request<ReportLayouts>("PUT", "/admin/report-layouts/live", { agent, number }, true),
  preview: (number: number | null, agent: OlderAgent, small: boolean) => {
    const q = new URLSearchParams({ agent, small: String(small) });
    if (number !== null) q.set("number", String(number));
    return request<ReportLayoutPreview>("GET", `/admin/report-layouts/preview?${q}`, undefined, true);
  },
  file: async (number: number): Promise<Blob> =>
    (
      await send("GET", `/admin/report-layouts/${number}/file`, { auth: true, failed: "The download failed." })
    ).blob(),
  remove: (number: number) =>
    request<ReportLayouts>("DELETE", `/admin/report-layouts/${number}`, undefined, true),
};

export type SignInMode = "off" | "test" | "on";

export interface SignInTest {
  ok: boolean;
  message: string;
  at: string;
  by: string;
  /** Made with the values as they are now. */
  current: boolean;
  name: string;
  name_from: string;
  email: string;
  fields: string[];
  person_id: string | null;
  is_admin: boolean;
}

export interface SignInValues {
  address: string;
  issuer: string;
  client_id: string;
  credential_expires_on: string;
  name_field: string;
  scopes: string;
  hours: number;
  ca_bundle: string;
}

export interface SignInSettings extends SignInValues {
  mode: SignInMode;
  credential_kind: "" | "secret" | "certificate";
  callback_path: string;
  signed_out_path: string;
  expires_in_days: number | null;
  expires_soon: boolean;
  test: SignInTest | null;
  /** What is left to do before each position. */
  missing: Record<SignInMode, string[]>;
  signed_in: number;
}

/** LUMINA Admin's Company sign-in page. */
export const signInApi = {
  get: () => request<SignInSettings>("GET", "/admin/company-sign-in", undefined, true),
  save: (values: Partial<SignInValues> & { credential?: string }) =>
    request<SignInSettings>("PUT", "/admin/company-sign-in", values, true),
  setMode: (mode: SignInMode) =>
    request<SignInSettings>("POST", "/admin/company-sign-in/mode", { mode }, true),
  /** The company's sign-in page; the browser comes back to LUMINA Admin from there. */
  tryIt: () => request<{ url: string }>("POST", "/admin/company-sign-in/try", undefined, true),
};

// --- People: their roles, and their logins or company accounts ------------------------------

/** A "user" opens the project while project access is on (F-56). The others look after it. */
export type ProjectRoleName = "project_admin" | "graph_manager" | "user";
export const ROLE_LABELS: Record<ProjectRoleName, string> = {
  project_admin: "Project Admin",
  graph_manager: "Graph Manager",
  user: "User",
};

export interface ProjectRole {
  project_id: string;
  project_key: string;
  project_name: string;
  role: ProjectRoleName;
  given_by: string;
  given_at: string;
}

/** The ID that someone signs in with; their password is only known to them. */
export interface PersonLogin {
  login_id: string;
  shared: boolean;
  /** They still have the first password that a LUMINA Admin made. */
  must_change: boolean;
  created_by: string;
  created_at: string;
}

/** Someone with a login, or who signed in with their company account. */
export interface Person {
  id: string;
  name: string;
  email: string;
  created_at: string;
  last_sign_in_at: string | null;
  /** Right now, in some browser. */
  signed_in: boolean;
  blocked_at: string | null;
  blocked_by: string;
  /** They signed in with a company account, else a LUMINA Admin added them. */
  company: boolean;
  login: PersonLogin | null;
  admin: boolean;
  roles: ProjectRole[];
  typed_names: string[];
  mcp_keys: number;
}

/** A name that was typed while company sign-in was off, and belongs to nobody yet. */
export interface TypedName {
  name: string;
  investigations: number;
  mcp_keys: number;
  last_at: string | null;
}

/** What someone looked after with their ID, and their company account doesn't have yet. */
export interface EarlierRoles {
  id: string;
  name: string;
  login_id: string;
  admin: boolean;
  roles: ProjectRole[];
  /** Company accounts that look like theirs. None: they haven't signed in yet. */
  accounts: { id: string; name: string; email: string }[];
}

export interface People {
  people: Person[];
  /** How many fit the search; ``people`` holds the first of them. */
  total: number;
  typed_names: TypedName[];
  /** From before company sign-in was on. Empty while it is off. */
  earlier: EarlierRoles[];
  sign_in_on: boolean;
  /** People open only the projects they have a role in. */
  access_on: boolean;
}

const person = (id: string) => `/admin/people/${id}`;

/** LUMINA Admin's page People. */
export const peopleApi = {
  list: (params: { q?: string; project_id?: string; no_role?: boolean; limit?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.q) q.set("q", params.q);
    if (params.project_id) q.set("project_id", params.project_id);
    if (params.no_role) q.set("no_role", "true");
    if (params.limit) q.set("limit", String(params.limit));
    return request<People>("GET", `/admin/people?${q}`, undefined, true);
  },
  /** Someone new, with a first password. They choose their own when they sign in. */
  add: (body: {
    name: string;
    login_id: string;
    password: string;
    admin: boolean;
    roles: { project_id: string; role: ProjectRoleName }[];
  }) => request<Person>("POST", "/admin/people", body, true),
  /** A new first password, for someone who forgot theirs. Their sign-ins end. */
  setPassword: (id: string, password: string) =>
    request<Person>("PUT", `${person(id)}/password`, { password }, true),
  removeLogin: (id: string) => request<void>("DELETE", `${person(id)}/login`, undefined, true),
  /** One role per project, and LUMINA Admin without a project. null takes it away. */
  setAdmin: (id: string, admin: boolean) =>
    request<Person>("PUT", `${person(id)}/role`, { role: admin ? "lumina_admin" : null }, true),
  setRole: (id: string, project_id: string, role: ProjectRoleName | null) =>
    request<Person>("PUT", `${person(id)}/role`, { project_id, role }, true),
  /** Give a company account what someone looked after with their ID. Says what is new. */
  giveEarlier: (id: string, from_id: string) =>
    request<{ project_id: string | null; role: "lumina_admin" | ProjectRoleName }[]>(
      "POST",
      `${person(id)}/earlier-roles`,
      { from_id },
      true,
    ),
  block: (id: string) => request<Person>("POST", `${person(id)}/block`, undefined, true),
  unblock: (id: string) => request<Person>("POST", `${person(id)}/unblock`, undefined, true),
  linkName: (id: string, name: string) =>
    request<Person>("POST", `${person(id)}/typed-names`, { name }, true),
  unlinkName: (id: string, name: string) =>
    request<Person>("DELETE", `${person(id)}/typed-names?name=${encodeURIComponent(name)}`, undefined, true),
};

// --- Project access: asking for a project, and answering (F-56) ------------------------------

/** Someone who answers. Their e-mail address is only there for a project that was asked for. */
export interface AccessAdmin {
  name: string;
  email: string;
}

/** What someone asked for that has no answer yet, or got a no. */
export interface MyAccessRequest {
  id: string;
  status: "waiting" | "declined";
  asked_at: string;
  decided_at: string | null;
  decided_by: string;
  reason: string;
}

export interface AccessProject {
  key: string;
  name: string;
  /** This person may open it. */
  open: boolean;
  /** Its Project Admins, who answer. Nobody: a LUMINA Admin does. */
  admins: AccessAdmin[];
  request: MyAccessRequest | null;
}

/** What someone who signed in may open, and what became of their requests. */
export interface AccessState {
  on: boolean;
  /** They open every project; the lists are empty then. */
  everything: boolean;
  projects: AccessProject[];
  lumina_admins: AccessAdmin[];
  /** A yes whose note they haven't closed yet. */
  news: { id: string; project_key: string; project_name: string; by: string }[];
  /** The projects that they answer for, and how many wait there. */
  decides: { key: string; name: string; waiting: number }[];
}

export interface AccessPerson {
  id: string;
  name: string;
  email: string;
}

/** A request, for whoever answers. */
export interface AccessRequest {
  id: string;
  person: AccessPerson;
  project_key: string;
  project_name: string;
  text: string;
  asked_at: string;
  status: "waiting" | "given" | "declined";
  decided_at: string | null;
  decided_by: string;
  reason: string;
  /** The names of the projects that they may open already. */
  has: string[];
  admins: string[];
  /** It waits for more than 3 days. */
  late: boolean;
}

export interface AccessMember {
  person: AccessPerson;
  role: ProjectRoleName;
  given_by: string;
  given_at: string;
  last_sign_in_at: string | null;
}

/** Who may open a project, and who asks to. */
export interface ProjectPeople {
  on: boolean;
  project_key: string;
  project_name: string;
  access: Pick<GraphAccess, "role" | "actor" | "by_password">;
  waiting: AccessRequest[];
  members: AccessMember[];
}

export interface AccessAdminPage {
  /** The position of the switch. It counts only while company sign-in is on. */
  on: boolean;
  sign_in_on: boolean;
  projects: { key: string; name: string; admins: string[] }[];
  waiting: AccessRequest[];
  decided: AccessRequest[];
  /** People who signed in once and have no project yet. */
  without: number;
}

const people = (key: string) => `/projects/${key}/people`;

export const accessApi = {
  mine: () => request<AccessState>("GET", "/access"),
  ask: (projects: string[], text: string) => request<AccessState>("POST", "/access/requests", { projects, text }),
  takeBack: (id: string) => request<AccessState>("POST", `/access/requests/${id}/take-back`),
  /** The person closed the note about the answer. */
  seen: (id: string) => request<AccessState>("POST", `/access/requests/${id}/seen`),

  people: (key: string) => request<ProjectPeople>("GET", people(key), undefined, true),
  others: (key: string, q: string) =>
    request<AccessPerson[]>("GET", `${people(key)}/others?q=${encodeURIComponent(q)}`, undefined, true),
  give: (key: string, requests: string[]) =>
    request<ProjectPeople>("POST", `${people(key)}/requests/give`, { requests }, true),
  decline: (key: string, id: string, reason: string) =>
    request<ProjectPeople>("POST", `${people(key)}/requests/${id}/decline`, { reason }, true),
  undo: (key: string, id: string) => request<ProjectPeople>("POST", `${people(key)}/requests/${id}/undo`, undefined, true),
  add: (key: string, personId: string) => request<ProjectPeople>("PUT", `${people(key)}/${personId}`, undefined, true),
  remove: (key: string, personId: string) =>
    request<ProjectPeople>("DELETE", `${people(key)}/${personId}`, undefined, true),

  admin: () => request<AccessAdminPage>("GET", "/admin/project-access", undefined, true),
  switch: (on: boolean) => request<AccessAdminPage>("PUT", "/admin/project-access", { on }, true),
};

// --- The skill builder, and the skills of projects (docs/20) --------------------------------

/** "off": approved and turned off. "gone": approved, and an admin took it out of the project. */
export type SkillStatus = "draft" | "waiting" | "rejected" | "approved" | "off" | "gone";

export interface SkillGraph {
  number: number;
  code_date: string;
}

export interface SkillProject {
  key: string;
  name: string;
  /** Why no skill can be built there now, or "". */
  why_not: string;
}

/** What a skill of a project can start from. */
export interface SkillProjectPage extends SkillProject {
  graph: SkillGraph | null;
  components: ProjectComponent[];
  documents: SkillDocument[];
  /** The one that new skills start with. */
  model: ModelRef | null;
}

export interface SkillRow {
  project_key: string;
  project_name: string;
  name: string;
  use_when: string;
  status: SkillStatus;
  /** Of a newer version, while this one is in use. */
  change: "" | "draft" | "waiting" | "rejected";
  in_use: boolean;
  on: boolean;
  /** None: an admin added it without a chat. */
  chat_id: string | null;
  started_by: string;
  sent_by: string;
  sent_at: string | null;
  decided_by: string;
  decided_at: string | null;
  reason: string;
  note: string;
  /** An admin decided, and this person hasn't seen it. */
  news: boolean;
}

export interface SkillBuilderHome {
  on: boolean;
  projects: SkillProject[];
  skills: SkillRow[];
  /** This person's chats that have no skill yet. */
  unfinished: {
    id: string;
    project_key: string;
    project_name: string;
    /** How the first message begins. */
    asked: string;
    working: boolean;
    updated_at: string;
  }[];
}

export interface SkillQuestion {
  title: string;
  detail: string;
  options: string[];
  /** More than one answer can be right. */
  several?: boolean;
}

interface SkillItemOf<K extends string, D> {
  id: number;
  kind: K;
  data: D;
  by: string;
  created_at: string;
}

export type SkillChatItem =
  | SkillItemOf<
      "user",
      {
        text: string;
        files?: { id: string; name: string; size: number }[];
        /** The line of the skill that it is about. */
        about?: string;
        answers?: { question: string; answer: string }[];
        /** What was written besides the answers. */
        said?: string;
      }
    >
  | SkillItemOf<"say" | "error", { text: string }>
  | SkillItemOf<"ask", { questions: SkillQuestion[]; picks?: string[] }>
  | SkillItemOf<"steps", { steps: { text: string; detail: string }[]; done: boolean }>
  | SkillItemOf<"state", { what: string; text: string; version?: number; change?: boolean }>;

/** A part of the software, from the code graph and the documents. */
export interface ProjectComponent {
  name: string;
  also: string[];
  folders: string[];
  tags: string[];
  chapters: { ref: string; label: string }[];
  /** The name of its skill, or "". */
  skill: string;
}

export interface SkillDocument {
  id: string;
  /** D1, as in the ref of a source. */
  name: string;
  label: string;
  filename: string;
  kind: string;
  size: number;
  /** "scanned": it has pages from a scanner, and the model of the next answer reads them. */
  status: "reading" | "scanned" | "ready" | "failed";
  error: string;
  facts: {
    pages: number;
    chapters: number;
    pictures: number;
    lost: number;
    from_pictures: number;
    unread: number;
  } | null;
  added_by: string;
  created_at: string;
  mine: boolean;
}

export interface SkillSource {
  ref: string;
  kind: "code" | "doc" | "picture" | "person";
  label: string;
  text: string;
  place: string;
}

export interface SkillVersion {
  number: number;
  status: "draft" | "waiting" | "rejected" | "approved";
  use_when: string;
  use_when_changed: boolean;
  sections: {
    title: string;
    numbered: boolean;
    lines: { text: string; sources: SkillSource[]; fresh: boolean }[];
  }[];
  /** The whole file, as the agent gets it. */
  text: string;
  /** What people edit. */
  body: string;
  changed_by: string;
  changed_at: string;
  note: string;
  sent_by: string;
  sent_at: string | null;
  decided_by: string;
  decided_at: string | null;
  reason: string;
}

/** What the model used. */
export interface SkillSum {
  calls: number;
  input_tokens: number;
  cached_tokens: number;
  output_tokens: number;
  cost: number;
  /** The proxy didn't report a cost for some calls. */
  cost_missing: boolean;
}

export interface SkillUsage {
  total: SkillSum;
  /** One for each answer of LUMINA. */
  steps: (SkillSum & {
    step: "build" | "answers" | "files" | "message" | "earlier";
    /** How the message begins, for "message". */
    said: string;
    model_name: string;
  })[];
  models: (SkillSum & { model_name: string })[];
}

/** Calls, tokens and cost of the skill builder, for LUMINA Admins. */
export interface SkillNumbers {
  total: SkillSum;
  projects: (SkillSum & {
    key: string;
    name: string;
    skills: number;
    /** What an admin chose for new skills. None: the project's default model. */
    skill_model: ModelRef | null;
    default_model: ModelRef | null;
  })[];
  models: (SkillSum & { model_name: string; skills: number })[];
  skills: (SkillSum & {
    project_key: string;
    project_name: string;
    /** "": it never got one. */
    name: string;
    started_by: string;
    status: SkillStatus | "none" | "thrown_away";
    models: string[];
  })[];
}

export interface SkillChat {
  id: string;
  project_key: string;
  project_name: string;
  why_not: string;
  skill_name: string;
  component: string;
  status: "idle" | "working";
  stopping: boolean;
  started_by: string;
  mine: boolean;
  news: boolean;
  /** The version that the agent gets. */
  in_use: number | null;
  skill_status: SkillStatus | "";
  change: SkillRow["change"];
  items: SkillChatItem[];
  graph: SkillGraph | null;
  documents: SkillDocument[];
  skill: SkillVersion | null;
  /** Of the next answer. */
  model: ModelRef | null;
  usage: SkillUsage;
  created_at: string;
}

export interface SkillsPage {
  /** The skill builder. */
  on: boolean;
  can_switch: boolean;
  projects: { id: string; key: string; name: string }[];
  skills: SkillRow[];
}

export interface SkillCheck {
  row: SkillRow;
  component: string;
  skill: SkillVersion;
  in_use: number | null;
  versions: {
    number: number;
    status: SkillVersion["status"];
    sent_by: string;
    decided_by: string;
    decided_at: string | null;
  }[];
  look: { kind: string; text: string; detail: string; count: number; names: string[] }[];
  /** "code", "person", or the name of a document. */
  sources: string[];
  documents: SkillDocument[];
}

const ofChat = (key: string, id: string) => `/projects/${encodeURIComponent(key)}/skill-chats/${id}`;
const ofSkill = (key: string, name: string) =>
  `/projects/${encodeURIComponent(key)}/skills/${encodeURIComponent(name)}`;
const ofDocuments = (key: string) => `/projects/${encodeURIComponent(key)}/documents`;

/** What goes along with a message. */
export interface SkillMessage {
  answers?: { item: number; picks: (string | null)[] };
  /** Ids of documents of the project. */
  documents?: string[];
  about?: string;
}

const readOf = (v: SkillVersion) => ({ number: v.number, read: v.changed_at });

export const skillsApi = {
  home: () => request<SkillBuilderHome>("GET", "/skill-builder"),
  news: () => request<{ on: boolean; news: number }>("GET", "/skill-builder/news"),
  project: (key: string) => request<SkillProjectPage>("GET", `/projects/${encodeURIComponent(key)}/skill-builder`),
  start: (key: string, body: { text: string; documents: string[]; model_id: string | null; component: string }) =>
    request<{ id: string }>("POST", `/projects/${encodeURIComponent(key)}/skill-chats`, body),
  chat: (key: string, id: string) => request<SkillChat>("GET", ofChat(key, id)),
  write: (key: string, id: string, text: string, more: SkillMessage = {}) =>
    request<SkillChat>("POST", `${ofChat(key, id)}/messages`, { text, ...more }),
  chooseModel: (key: string, id: string, model_id: string) =>
    request<SkillChat>("PUT", `${ofChat(key, id)}/model`, { model_id }),
  stop: (key: string, id: string) => request<void>("POST", `${ofChat(key, id)}/stop`),
  seen: (key: string, id: string) => request<void>("POST", `${ofChat(key, id)}/seen`),
  edit: (key: string, id: string, use_when: string, text: string) =>
    request<SkillChat>("PUT", `${ofChat(key, id)}/skill`, { use_when, text }),
  send: (key: string, id: string, note: string) =>
    request<SkillChat>("POST", `${ofChat(key, id)}/send`, { note }),
  takeBack: (key: string, id: string) => request<SkillChat>("POST", `${ofChat(key, id)}/take-back`),
  /** null: the chat is gone too. */
  throwAway: (key: string, id: string) =>
    request<SkillChat | null>("DELETE", ofChat(key, id), undefined, true),

  documents: (key: string) => request<SkillDocument[]>("GET", ofDocuments(key)),
  /** For all skills of the project. */
  addDocument: (key: string, file: File) =>
    sendBytes<SkillDocument>("POST", `${ofDocuments(key)}?filename=${encodeURIComponent(file.name.slice(-200))}`, file),
  removeDocument: (key: string, id: string) =>
    request<void>("DELETE", `${ofDocuments(key)}/${id}`, undefined, true),
  picture: async (key: string, id: string, picture: string): Promise<Blob> =>
    (
      await send("GET", `${ofDocuments(key)}/${id}/pictures/${picture}`, {
        failed: "LUMINA can't show this picture.",
      })
    ).blob(),

  // For admins. Without a key: the skills of all projects.
  all: (key?: string) =>
    request<SkillsPage>("GET", key ? `/projects/${encodeURIComponent(key)}/skills` : "/admin/skills", undefined, true),
  numbers: (days: string, project: string) =>
    request<SkillNumbers>("GET", `/admin/skills/usage?${new URLSearchParams({ days, project })}`, undefined, true),
  /** null: the project's default model. */
  startModel: (key: string, model_id: string | null) =>
    request<void>("PUT", `/admin/projects/${encodeURIComponent(key)}/skill-model`, { model_id }, true),
  switchBuilder: (on: boolean) => request<SkillsPage>("PUT", "/admin/skill-builder", { on }, true),
  switch: (key: string, name: string, on: boolean) =>
    request<void>("PUT", `${ofSkill(key, name)}/on`, { on }, true),
  check: (key: string, name: string) => request<SkillCheck>("GET", ofSkill(key, name), undefined, true),
  // With the text that the admin read: someone can change it meanwhile.
  approve: (key: string, name: string, v: SkillVersion, on: boolean) =>
    request<SkillCheck>("POST", `${ofSkill(key, name)}/approve`, { ...readOf(v), on }, true),
  reject: (key: string, name: string, v: SkillVersion, reason: string) =>
    request<SkillCheck>("POST", `${ofSkill(key, name)}/reject`, { ...readOf(v), reason }, true),
  editWaiting: (key: string, name: string, v: SkillVersion, use_when: string, text: string) =>
    request<SkillCheck>("PUT", `${ofSkill(key, name)}/text`, { ...readOf(v), use_when, text }, true),
  useVersion: (key: string, name: string, number: number) =>
    request<SkillCheck>("POST", `${ofSkill(key, name)}/use/${number}`, undefined, true),
  tryIt: (key: string, name: string, investigationId: string) =>
    request<{ id: string }>("POST", `${ofSkill(key, name)}/try`, { investigation_id: investigationId }, true),
};
