# 06 – Ticket sources: Jira, RTC, local

All sources implement one adapter interface:

```python
class TrackerAdapter(Protocol):
    def parse_ref(self, text: str) -> str                      # "SUZ-4821" or URL → id
    def fetch_ticket(self, ticket_id: str) -> TicketSnapshot   # fields, attachments list, comments
    def download_attachment(self, att: AttachmentRef, dest) -> Path
    def post_comment(self, ticket_id: str, markdown: str) -> None   # optional
    def test_connection(self) -> HealthResult                   # used in Admin
```

## What we fetch

| Field | Jira | RTC |
|-------|------|-----|
| Summary / title | `summary` | `dcterms:title` |
| Description | `description` (ADF in Cloud v3, wiki text in v2) → Markdown | HTML → Markdown |
| Status, priority, component | `status`, `priority`, `components` | state, priority, filedAgainst |
| Reporter, assignee, dates | yes | yes |
| Attachments | `attachment` field (id, filename, size, mimeType, content URL) | attachment links on the work item |
| Comments | `comment` field (paged) | `rtc_cm:comments` |
| Custom fields (e.g. *Steps to reproduce*, *Expected result*, *SW version*) | configurable per project (Q T-3) | configurable per project |

## Jira

- **Endpoints:** `GET /rest/api/{2|3}/issue/{key}?fields=…`, attachment content
  URL, `POST /rest/api/{2|3}/issue/{key}/comment`.
- **Auth:** Cloud uses email + API token. Server/Data Center uses a personal access token (Bearer).
- **Variant** (Cloud vs Data Center) and API version: Q T-2.

## RTC (IBM Engineering Workflow Management)

- **Endpoints:** OSLC CM, e.g. `GET {base}/ccm/oslc/workitems/{id}` with
  `OSLC-Core-Version: 2.0`; attachments via the work item's attachment links.
- **Auth:** Jazz form login (`j_security_check`) or Jazz Authorization Server
  (OIDC), depending on the server. Must be verified on our server (spike S2, Q T-2).
- On-prem certificates: support a custom CA bundle, never disable TLS checks.

## Whose credentials? (important, Q T-5)

| Option | Pros | Cons |
|--------|------|------|
| **A. One service account per project** (proposal) | Simple; works for MCP and background jobs | Users may see ticket data they normally can't. Mitigate by checking the user's own access first, or by limiting LUMINA projects to teams with the same tracker access. |
| **B. Each user's own token** | Respects tracker permissions exactly | Every user must connect Jira/RTC; tokens to manage; shared reports still expose content to others |

## Local uploads

- Drag and drop in the UI, or upload URL via MCP.
- Max size per file and per analysis (Q NF-3). Resumable upload for large files.
- Stored with SHA-256. The same file is stored once.
- Allowed types: logs, text, JSON, archives, and optionally images/PDF.

## Safe extraction (all sources)

`zip`, `tar`, `tar.gz/tgz`, `gz` (+ `7z` if needed, Q T-6). Recursive up to
depth 3, zip-slip and symlink protection, total size and file count limits
(zip-bomb protection). Encrypted archives are reported, not opened (Q T-7).

## Caching

Ticket snapshots are cached for a short time (e.g. 5 min) so "Fetch" and
"Start" don't hit the tracker twice. Attachments are downloaded once per
(attachment ID, hash) and reused across runs.
