# 06 – Ticket sources: Jira, RTC, local

> **As built in phase 2 (18 Dec 2026).** The sections below are the first
> design; the code follows them with these answers and changes:
>
> - **Adapters:** `backend/lumina/trackers/` has `jira.py` (Cloud REST v3 with
>   e-mail + API token, or v2 with a bearer token), `rtc.py` (OSLC 2.0 JSON;
>   form login, basic or bearer; OSLC property names can be changed in
>   the connection's `extra.properties`) and `demo.py` (made-up
>   tickets with generated logs). They fetch, download, test, since 0.27.0 add a comment
>   ([below](#comments-that-lumina-writes)) and since 0.32.0 a tag ([below](#the-tag-on-analysed-tickets)). Ticket IDs and links are both accepted.
> - **Credentials (T-5, F-39):** one service account per connection. The LUMINA Admin
>   enters it once, on the page *Jira and RTC*, and each project chooses a connection
>   (since 0.20.0; before, each project had its own login). The secret
>   is encrypted with `config/secret.key` in the central folder and never shown
>   again. Back up that key together with the database.
> - **Comments:** none are ticked by default; the engineer ticks all, none or
>   some, and only those go to the agent (in `ticket.md`).
> - **Archives:** zip, tar, tar.gz/tgz, tar.bz2, tar.xz, gz, bz2, xz and **7z**;
>   nested up to **5 levels**; RAR shows "not supported yet" (added only if
>   needed). Encrypted archives are reported, not opened.
> - **Limits:** 2 GB per file and 5 GB per investigation, counted after
>   unpacking; at most 100,000 files per archive.
> - **Which files are ticked:** per-project file rules (include, exclude, extra
>   log-line patterns, "looks like a log" from the first lines). Images, video
>   and PDFs are listed but locked until inputs of those kinds arrive (v2). The
>   default rules are a first guess until F-16 is answered.
> - **Storage:** every file once by SHA-256 in `data/files/`; the archive
>   listing and unpacked inner archives are cached next to it. Picked files are
>   copied (hard-linked where possible) into the investigation's `inputs/`.
> - **Text in UTF-16** (since 0.48.3): a log that Windows PowerShell wrote with
>   `>` has two bytes per character. The investigation gets it as UTF-8, with
>   the same lines, because the agent's tools read UTF-8. The file as it came
>   stays in `data/files/`.
> - **RTC downloads** send a `Referer` header. Without it Jazz answers 400 with "You have
>   followed a direct link to content hosted in a Jazz server" (fixed in 0.11.4). When RTC
>   refuses something, LUMINA shows what RTC says.
> - **Real servers:** Jira is untested (S1). From a real RTC, reading a ticket has worked,
>   downloading attachments is still to be confirmed (S2).

All sources implement one adapter interface:

```python
class TrackerAdapter(Protocol):
    def parse_ref(self, text: str) -> str                      # "SUZ-4821" or URL → id
    def fetch_ticket(self, ticket_id: str) -> TicketSnapshot   # fields, attachments list, comments
    def download_attachment(self, att: AttachmentRef, dest) -> Path
    def add_comment(self, ticket_id: str, blocks) -> PostedComment   # since 0.27.0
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
| Software version, [when people can choose the graph](#the-software-version) | `versions`, or another field | `rtc_cm:foundIn`, or another one |
| Custom fields (e.g. *Steps to reproduce*, *Expected result*) | configurable per project (Q T-3) | configurable per project |

### The software version

*Since 0.41.0, and only while [several versions of the code graph](08-graphify.md#several-versions-at-the-same-time) can be live.* LUMINA then also reads which
software a ticket is about, to choose the code graph that fits. It is one more request per ticket (`fetch_versions` of the adapter). When it fails, the ticket comes in as
always, `lumina.log` says why, and the person chooses.

| | Jira | RTC |
|---|---|---|
| Field, if nothing else is set | *Affects versions* (`versions`) | *Found In* (`rtc_cm:foundIn`): the title of the release |
| Another field | LUMINA Admin, *Jira and RTC*, *Edit*, *Field with the software version*: its ID, such as `customfield_10042` | the same, with the property's name, such as `rtc_cm:com.example.version` |

A field may have several versions or be plain text. `1.2.3` in the ticket fits the graph of `v1.2.3` or `IVI_1.2.3`, as long as only one graph has that number. LUMINA doesn't look for
versions in the description or in the logs. **[Not tried]** with a real Jira or RTC, and it isn't known which field the team uses.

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

## Adding files later

*As built in release 0.23.0.* An investigation can get more files at any time after it started. Nobody has to start again
because a log was missing.

**In the web app**, on the investigation's page:

- **"+" in the message box**, or drop the files on the conversation. They wait above the message until someone sends it. The
  message may be empty, but it is the place to say what the files are ("from bench 3, second try").
- **Attachments of the ticket**, from the same "+". LUMINA asks Jira or RTC again, ticks the logs that were attached since the
  investigation started, and shows which files the investigation has already.
- **What's missing:** the latest report names the information that would decide an open point. Its card shows them with a button
  for each, so the agent hears which file is for which item. With "N missing" under the message box the list opens again.
- **The agent's question** can be answered with files, with or without words.
- Archives open in the same file picker as at the start, with the same rules for what is ticked.

**What happens then:**

1. The message is queued like any other. If the agent is working, it gets the files after that turn; its inputs never change
   under it.
2. The first step of the turn puts the files into `inputs/`, next to the ones that are there. No file moves or changes its name,
   because notes and reports cite them by path and line. A second `main.log` becomes `main (2).log`.
3. Only the new files are read into the log index. What was indexed stays.
4. The agent gets the message with a list of the new files: path, size, time range, and the missing item they are for. It holds
   its findings against them and writes the next version of the report.

**Rules:**

- Everyone may add files, as everyone may send a message. The message shows the files and who added them.
- The limits of the start hold for all files together: 2 GB per file and 5 GB per investigation, unpacked.
- Not in a locked project, and not after the investigation's log files were deleted. Images and PDFs can't be added, as at the start.
- The same file can't be added twice, and there is no taking out: the agent may have used it.
- If a file turns out to be damaged when it is unpacked, or is more than the limit allows, it is taken out again. The turn stops and
  says why, and *Try again* goes on without it. The other files of the message stay.
- If the turn is cancelled or fails before the agent read the files, the next turn takes them.
- An investigation that started without logs gets the stages that need a log of the failure with the first one
  ([16](16-analysis-types.md#the-five-stages)).

Over MCP: `send_message` with `uploads` or `attachments` ([11](11-mcp-server.md#adding-files-to-an-investigation)). Where it is:
`services/added_files.py`, `harness/logindex.py` (`grow`), `frontend/src/useAddFiles.tsx`, `components/AddedFiles.tsx`.

## Split zips

*As built in release 0.47.0.* Siddhu, 1 Jan 2027: "if there are zip files with extension .001, 0.002, ...0.00N, its because a zip file is split in to 20MB sizes, all the zip files have to be
downloaded and only file with .zip extension needs to be extracted". People split a big zip because the tracker takes only small files.

**What people see:** one attachment, `logs.zip`, with *Split zip, all 6 parts are downloaded together* and the size of all parts. One tick downloads them all. From the PC, all parts are chosen or dropped
at once and are one file in the list. After that it is a zip like any other.

**Which files belong together** (`files/split_zip.py`, `groups`; the web app has the same rule in `splitZip.ts`):

| Names | Which one is the last part |
|-------|----------------------------|
| `logs.001`, `logs.002`, `logs.zip` | `logs.zip` |
| `logs.z01`, `logs.z02`, `logs.zip` | `logs.zip` |
| `logs.zip.001`, `logs.zip.002`; also `.7z.001`, `.tar.gz.001` | the highest number |

`trace.001` without a `trace.zip` is not a part: old logs are numbered like this. Of two files with the same name the newer one counts.

**How they are put together:** the names don't say how the zip was split, so LUMINA looks at the end of the `.zip`. A zip program that makes parts writes there how many there are, and for each file the part it
begins in. LUMINA copies the parts into one file and writes this list anew, with places that count from the start of the whole zip. A zip that was only cut needs just the copying. Nothing is unpacked for it, and
what comes out is an ordinary zip: looking inside, ticking, unpacking and deleting work as before.

**Rules:**

- **The `.zip` is downloaded first.** If it says that a part is missing on the ticket, the download stops there and names the part (`logs.003 is missing`), before anyone waits for the others.
- A part whose download breaks off is tried up to three times.
- The parts are not kept, only the whole zip. During the download the disk needs room for the zip and one part; for parts from a PC, twice for the zip.
- **A complete `.zip` next to numbered files:** LUMINA downloads only the `.zip`, sees that nothing is missing in it, and from then on shows the numbered files as attachments of their own.
- **When the ticket gets other parts,** also the one that was missing, the zip is downloaded again. The same happens once to a `.zip` that a release before 0.47.0 took for the whole file.
- One part that somebody uploads alone says what it is, and can't be used.
- **Not covered:** a split zip inside another archive, and split RAR files.

Which parts a download was made from is in `ticket_attachments.parts`, and the parts of an upload in `uploads.parts`. Over MCP: `split_into` in `fetch_ticket`, and `parts` of `create_upload`
([11](11-mcp-server.md#tools)). Without a real ticket: in the *Demo* tracker, tickets whose number ends with 9 have one. **Not tried** with parts from a real Jira or RTC, nor with the zip program that the
team uses; tried with parts made by Info-ZIP, also of 4.4 GB.

## Good runs

*As built in release 0.29.0.* A **good run** is a log of the same steps from a run that worked. People mark it, and the agent looks for
the first place where the log with the problem differs ([09](09-analysis-engine.md#comparing-with-a-good-run)). This helps most with
bugs that happen only sometimes. Without a good run nothing is different from before.

**Marking one in the web app:**

- **New investigation:** every ticked file has a button *Good run*, and *Add good run* takes a file from your PC and marks it at once.
- **Later:** *A good run* under "+" in the message box, the *Files* panel (also to take a mark away), or *Add good run* next to an item in
  the list of what is missing, when the agent says that a good run would decide it.

**Rules:**

- The mark is on the file. The file keeps its place and its name, so notes and reports still open their lines.
- Everyone may set it and take it away, as everyone may add files. The conversation says who did.
- At least one log must be left that shows the problem. Several good runs are fine: the agent uses the one that fits best.
- The agent hears of a change with its next turn. A turn that is at work goes on with the marks it started with.
- Not in a locked project, and not after the investigation's log files were deleted.

Over MCP: `good_runs` ([11](11-mcp-server.md#a-good-run)). Where it is: `services/good_runs.py`, `frontend/src/components/GoodRun.tsx`.

## Comments that LUMINA writes

*Built in release 0.27.0 (F-43), switched off at first.* A person can post the summary of a report to its ticket, so that people who don't
use LUMINA read the root cause where they look. How it looks: [10](10-reports-and-sharing.md#posting-the-summary-to-the-ticket).
The LUMINA Admin switches it on for each connection ([07](07-lumina-admin.md#jira-and-rtc)).

**Rules:**

- **Only a person posts**, after they have seen the comment. The agent has no tool for it, and nothing in a ticket or a log can
  start it. It isn't in MCP.
- Anyone who can open the investigation can post. The ticket shows LUMINA's service account as the author, so the comment
  names the person. The audit log has a line for each comment, without its text; the text is kept with the report.
- **Once per report version.** Who opens the dialog again sees who posted it, and can still post it again. Only the latest
  version can be posted. If the summary of an earlier one is in the ticket, the new comment says that it replaces it. That counts for each
  [run](09-analysis-engine.md#run-again) of an investigation; the comment of a second run names the run and its model, and mentions the other one. LUMINA never
  changes or deletes a comment.
- **Not** for an investigation without a ticket, a test run of an agent setup, a locked or deleted project, while the agent still
  works on that report, and when the ticket came from another server than the one the project uses now: there the same key
  can be another ticket.
- **Every comment names the files that the analysis is based on** (Siddhu, 27 Dec, since 0.34.1), so that people see in the ticket which logs LUMINA had, and which
  it didn't. They are the files of that report's turn: one that was added later isn't in the list. One line for each attachment or upload, 12 at most, and up to 5 names out of an
  archive; the report has all of them.
- **LUMINA knows its own comments** by their last sentence. A later investigation of the ticket shows them as *Summary from LUMINA*, and
  if someone ticks one, `ticket.md` says that it is an earlier conclusion and not a new observation.

**How it is written:**

| | Jira Cloud (v3) | Jira Data Center (v2) | RTC |
|--|------|------|-----|
| Request | `POST /rest/api/3/issue/{key}/comment` | `POST /rest/api/2/issue/{key}/comment` | `GET {base}/oslc/workitems/{id}/rtc_cm:comments` for the count and the `ETag`, then `POST …/rtc_cm:comments/oslc:comment` in RDF/XML with `If-Match`; if that address isn't there, `POST` to the list itself. The way of the Python library `rtcclient` |
| Text | Atlassian Document Format | wiki text, in which everything that Jira would read as markup is escaped | XHTML with line breaks, bold and links only |
| Right to comment | asked by *Test* (`mypermissions`, `ADD_COMMENTS`) for the ticket prefixes of the projects | the same | RTC doesn't say; the first comment shows it |

The text comes from an AI agent that read logs, and from a person's note. So nothing in it may act as markup: no mention that sends
someone an e-mail, no macro, no picture from elsewhere.

**When it fails:** if the server refuses, nothing was posted, and the page shows what the server said. If no clear answer comes (a timeout, a
broken connection, an error 500), nobody can know whether the comment arrived. LUMINA says so and doesn't try again by itself:
look in the ticket first. A redirect counts as a refusal, because following it would turn the request into one that only reads.

Where it is: `services/ticket_posts.py` (rules and text), `trackers/comments.py` (the three forms), `add_comment` in each adapter, table
`ticket_posts`; `frontend/src/components/PostToTicket.tsx`. **Not tried** on a real Jira or RTC yet.

## The tag on analysed tickets

*Built in release 0.32.0 (F-47); a project has no tag until the LUMINA Admin [gives it one](07-lumina-admin.md#the-tag-on-analysed-tickets).* When an
analysis is done, its ticket gets a tag, so that everyone sees it there, also without LUMINA. In Jira a tag is a *label*. How it looks:
[10](10-reports-and-sharing.md#the-tag-on-the-ticket).

**Rules:**

- **Each project has its own tag,** and its own switch: LUMINA adds it by itself as soon as a report is ready, or people press *Add tag*.
  There is no tag for all projects.
- **LUMINA looks at the ticket first,** both times. When the tag is there already, for example from report v1, nothing is written. The ticket's
  other tags stay, and LUMINA never takes a tag away. If someone removes it in Jira or RTC, the next report puts it there again.
- **Only when the analysis was done to its end.** A turn that failed or was cancelled gives no tag; if *Try again* brings it to its end, it does.
  When someone pressed *Stop*, there is no tag and no button, also if the agent still wrote a report. The next report that nobody stopped gives one.
- **One report, one try by itself.** If the server refuses or is away, the report's card says why, and people can press *Try again*. An answer in
  the conversation without a new report changes nothing.
- **Not** for an investigation without a ticket, a test run of an agent setup, a locked or deleted project, and when the ticket came from
  another server than the one the project uses now.
- The agent has no tool for it, and it isn't in MCP. The audit log has a line for each tag that was added, with the person, or *LUMINA*.
- A tag is one word: no spaces, no comma. Jira takes no label with a space, and RTC puts commas between tags.

**How it is written:**

| | Jira (Cloud v3 and Data Center v2) | RTC |
|--|------|-----|
| Look | `GET /rest/api/{2 or 3}/issue/{key}?fields=labels` | `GET {base}/oslc/workitems/{id}?oslc.properties=dcterms:subject` in RDF/XML: the tags as one text with commas, and the `ETag`. If the tags aren't in it, the whole work item is read, so that LUMINA doesn't take *not said* for *none* |
| Add | `PUT /rest/api/{2 or 3}/issue/{key}` with `{"update": {"labels": [{"add": "…"}]}}`, which touches no other label | `PUT` to the same address with `If-Match`: only this property, with the new tag at its end. If somebody changed the work item in between (412), LUMINA looks again, up to three times. Afterwards it reads the tags once more, to be sure. Without an `ETag` it writes nothing |
| The right to do it | *Edit issues*; asked with `mypermissions` (`EDIT_ISSUES`) when the admin saves the tag. The field *Labels* must be on the project's edit screen | RTC doesn't say it in advance; the first tag shows it |

The way for RTC is the one of IBM's article [Consuming Rational Team Concert's OSLC Change Management V2 Services](https://jazz.net/library/article/1001):
`oslc.properties` says which properties change, and RTC leaves the others alone. Upper and lower case count as the same in RTC. Jira and RTC may
send an e-mail to those who follow the ticket, as for each change.

Where it is: `services/ticket_tags.py` (rules, and the job `ticket_tag` that adds it by itself), `turn_done` called where a turn ends
(`harness/runner.py`), `add_tag` in each adapter, table `ticket_tags`; `frontend/src/components/TicketTag.tsx` and the card in
`pages/admin/project/Tickets.tsx`. **Not tried** on a real Jira or RTC yet: do the first one on a ticket made for trying things out, and look
that its other tags are still there.


## Safe extraction (all sources)

`zip`, `tar`, `tar.gz/tgz`, `gz` and `7z` (Q T-6). Recursive up to
depth 5, zip-slip and symlink protection, total size and file count limits
(zip-bomb protection). Encrypted archives are reported, not opened (Q T-7).

## Caching

Ticket snapshots are cached for a short time (e.g. 5 min) so "Fetch" and
"Start" don't hit the tracker twice. Attachments are downloaded once per
(attachment ID, hash) and reused across runs.
