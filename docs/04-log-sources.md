# 04 – Log sources

All sources implement one interface so the rest of the system does not care
where logs came from.

```python
class LogSource(Protocol):
    def fetch_context(self) -> TicketContext: ...          # title, description, comments, metadata
    def list_attachments(self) -> list[Attachment]: ...     # name, size, mime type, id/url
    def download(self, att: Attachment, dest: Path) -> Path: ...
    def post_comment(self, body_markdown: str) -> None: ... # only used with --post
```

Common rules for remote sources:

- Skip attachments that are obviously not logs (images, videos, office docs)
  unless `--include-all` is set; filter by configurable glob patterns.
- Enforce a maximum total download size (default 1 GB) and per-file size.
- Retry with backoff on 429/5xx; respect `Retry-After`.
- Never print or store credentials; redact auth headers in debug logs.

## Jira

Supports **Jira Cloud** and **Jira Server / Data Center**.

| Item | Detail |
|------|--------|
| Input | Issue key, e.g. `PROJ-1234`, or a browse URL. |
| Context | `GET /rest/api/{2\|3}/issue/{key}?fields=summary,description,comment,attachment,status,priority,components,labels` |
| Attachments | The `attachment` field lists id, filename, size, mimeType and a `content` URL; download from that URL with the same auth. |
| Comment back | `POST /rest/api/{2\|3}/issue/{key}/comment` (Cloud v3 needs the body as Atlassian Document Format; v2 accepts wiki text). |
| Auth (Cloud) | Account email + API token (HTTP basic). |
| Auth (Server/DC) | Personal access token (Bearer). |
| Config | `JIRA_BASE_URL`, `JIRA_EMAIL` (Cloud), `JIRA_API_TOKEN` / `JIRA_PAT`, `JIRA_API_VERSION` (2 or 3). |

Notes:
- Description and comments in v3 are ADF JSON; convert to plain text/Markdown
  before giving them to the agent.
- Linked issues are out of scope for v1 (possible later: "also look at logs on
  linked duplicates").

## RTC (IBM Rational Team Concert / EWM)

| Item | Detail |
|------|--------|
| Input | Work item ID, e.g. `98765`, or a work item URL. |
| Context | OSLC Change Management API, e.g. `GET {base}/ccm/oslc/workitems/{id}` with `Accept: application/json` (or `application/rdf+xml`) and `OSLC-Core-Version: 2.0`. Fields: title, description, comments (`rtc_cm:comments`), state, filed against. |
| Attachments | Listed through the work item's attachment link type (`com.ibm.team.workitem.linktype.attachment.attachment`); each attachment resource has a content URL to download. |
| Comment back | POST a new comment to the work item's comments collection via OSLC. |
| Auth | Jazz form-based authentication (`j_security_check` with username/password, keep the session cookie) or OIDC/Jazz Authorization Server, depending on the server setup. |
| Config | `RTC_BASE_URL` (e.g. `https://host:9443`), `RTC_CCM_CONTEXT` (default `ccm`), `RTC_USERNAME`, `RTC_PASSWORD`, `RTC_VERIFY_TLS`. |

Notes / risks:
- RTC/EWM deployments vary in version, auth method and context root. The
  exact endpoints and auth flow **must be verified against our server**
  before implementation (see open questions in the [roadmap](07-roadmap.md)).
- Self-signed certificates are common on-prem: support a custom CA bundle
  rather than turning TLS verification off.
- Descriptions and comments are HTML; convert to text.

## Local

| Item | Detail |
|------|--------|
| Input | A file, directory or archive path; may be given multiple times. |
| Context | Optional `--question` and optional `--context-file` (e.g. a pasted bug description). |
| Behavior | Copy (or hard-link) files into the workspace so runs are reproducible and the originals are never modified. |
| Comment back | Not applicable. |

## Archive extraction (all sources)

- Formats: `.zip`, `.tar`, `.tar.gz`/`.tgz`, `.gz`, (`.7z` later, optional).
- Recursive, max depth 3.
- Reject paths that escape the target directory (zip-slip) and symlinks.
- Stop at a total extracted size limit (default 2 GB) to avoid zip bombs.
