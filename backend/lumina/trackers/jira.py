"""Jira adapter (Cloud and Data Center).

Cloud: user name = the service account's e-mail, secret = its API token (``basic``),
REST API version 3. Data Center: secret = a personal access token (``bearer``), REST API
version 2. Both are set per project in LUMINA Admin (F-13).
"""

from collections.abc import Sequence
from typing import IO, Any

import httpx

from lumina.trackers.base import (
    VERSION_FIELD,
    AttachmentData,
    CommentData,
    CommentUnsure,
    ConnectionConfig,
    LoginRefused,
    PostedComment,
    Progress,
    TicketData,
    TicketNotFound,
    TrackerError,
    and_list,
    comment_failed,
    explain_http,
    http_client,
    names_of,
    parse_time,
    says,
    stream_to,
)
from lumina.trackers.comments import Block, to_adf, to_wiki

FIELDS = "summary,description,status,priority,components,reporter,created,attachment,comment"


def adf_to_text(node: Any) -> str:
    """Atlassian Document Format (Jira Cloud v3) to plain text with light Markdown."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(adf_to_text(n) for n in node)
    kind = node.get("type")
    attrs = node.get("attrs") or {}
    content = node.get("content") or []
    inner = "".join(adf_to_text(n) for n in content)
    if kind == "text":
        text = node.get("text", "")
        marks = {m.get("type") for m in node.get("marks") or []}
        return f"`{text}`" if "code" in marks else text
    if kind == "hardBreak":
        return "\n"
    if kind == "paragraph":
        return inner + "\n\n"
    if kind == "heading":
        return "#" * int(attrs.get("level", 1)) + " " + inner + "\n\n"
    if kind in ("bulletList", "orderedList"):
        lines = []
        for i, item in enumerate(content, start=1):
            mark = f"{i}." if kind == "orderedList" else "-"
            text = adf_to_text(item).strip().replace("\n", "\n  ")
            lines.append(f"{mark} {text}")
        return "\n".join(lines) + "\n\n"
    if kind == "codeBlock":
        return f"```{attrs.get('language') or ''}\n{inner}\n```\n\n"
    if kind == "blockquote":
        return "\n".join("> " + line for line in inner.strip().splitlines()) + "\n\n"
    if kind == "rule":
        return "---\n\n"
    if kind in ("mention", "emoji", "status"):
        return str(attrs.get("text") or attrs.get("shortName") or "")
    if kind in ("inlineCard", "blockCard", "embedCard"):
        return str(attrs.get("url") or "")
    if kind in ("mediaSingle", "mediaGroup", "media"):
        return "[attachment]\n" if kind != "media" else ""
    if kind == "tableRow":
        return "| " + " | ".join(adf_to_text(c).strip() for c in content) + " |\n"
    if kind == "table":
        return inner + "\n"
    if kind == "date":
        return str(attrs.get("timestamp") or "")
    return inner


def _text(value: Any) -> str:
    if isinstance(value, dict):
        return adf_to_text(value).strip()
    return (value or "").strip()


def _name(person: Any) -> str:
    if not isinstance(person, dict):
        return ""
    return str(person.get("displayName") or person.get("name") or "")


def _said(response: httpx.Response) -> str:
    """What Jira itself says about a refusal."""
    try:
        data = response.json()
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    errors = data.get("errors")
    said = [
        *(data.get("errorMessages") or []),
        *(errors.values() if isinstance(errors, dict) else []),
    ]
    text = " ".join(" ".join(str(s) for s in said).split())
    return text if len(text) <= 300 else text[:300].rstrip() + "…"


class JiraAdapter:
    def __init__(
        self, config: ConnectionConfig, transport: httpx.BaseTransport | None = None
    ) -> None:
        if not config.base_url:
            raise TrackerError("The Jira address is not set. Set it in LUMINA Admin.")
        self.config = config
        self.version = config.api_version or ("2" if config.auth_type == "bearer" else "3")
        self.client = http_client(config, transport)
        if config.auth_type == "bearer":
            self.client.headers["Authorization"] = f"Bearer {config.secret}"
        else:
            self.client.auth = httpx.BasicAuth(config.username, config.secret)
        self.client.headers["Accept"] = "application/json"

    def close(self) -> None:
        self.client.close()

    def _get(self, path: str, what: str, **params: Any) -> Any:
        try:
            response = self.client.get(f"/rest/api/{self.version}{path}", params=params or None)
        except httpx.HTTPError as exc:
            raise explain_http(exc, what) from exc
        self._check(response, what)
        try:
            return response.json()
        except ValueError as exc:
            raise TrackerError(
                f"Jira answered {what} with something that isn't JSON. Is the address right?"
            ) from exc

    def _check(self, response: httpx.Response, what: str) -> None:
        if response.status_code == 401:
            raise LoginRefused(
                "Jira refused the service account. Check the user name and token in LUMINA Admin."
            )
        if response.status_code == 403:
            raise TrackerError(f"The service account may not see {what}.")
        if response.status_code == 404:
            raise TicketNotFound(f"{what} doesn't exist, or the service account can't see it.")
        if response.status_code >= 400:
            raise TrackerError(f"Jira answered {response.status_code} for {what}.")

    def fetch_ticket(self, key: str) -> TicketData:
        data = self._get(f"/issue/{key}", key, fields=FIELDS)
        fields = data.get("fields") or {}
        comments = self._comments(key, fields.get("comment") or {})
        attachments = [
            AttachmentData(
                id=str(a.get("id")),
                filename=str(a.get("filename") or f"attachment-{a.get('id')}"),
                size=a.get("size"),
                mime_type=str(a.get("mimeType") or ""),
                author=_name(a.get("author")),
                created=parse_time(a.get("created")),
                content_url=str(a.get("content") or ""),
            )
            for a in fields.get("attachment") or []
        ]
        components = ", ".join(c.get("name", "") for c in fields.get("components") or [])
        return TicketData(
            key=str(data.get("key") or key),
            url=f"{self.config.base_url.rstrip('/')}/browse/{data.get('key') or key}",
            summary=str(fields.get("summary") or ""),
            description=_text(fields.get("description")),
            status=str((fields.get("status") or {}).get("name") or ""),
            priority=str((fields.get("priority") or {}).get("name") or ""),
            component=components,
            reporter=_name(fields.get("reporter")),
            created=parse_time(fields.get("created")),
            comments=comments,
            attachments=attachments,
        )

    def fetch_versions(self, key: str) -> list[str]:
        field = str(self.config.extra.get(VERSION_FIELD) or "").strip() or "versions"
        data = self._get(f"/issue/{key}", key, fields=field)
        return names_of((data.get("fields") or {}).get(field))

    def _comments(self, key: str, block: dict[str, Any]) -> list[CommentData]:
        raw = list(block.get("comments") or [])
        total = int(block.get("total") or len(raw))
        while len(raw) < total:
            page = self._get(
                f"/issue/{key}/comment", f"the comments of {key}", startAt=len(raw), maxResults=100
            )
            more = page.get("comments") or []
            if not more:
                break
            raw.extend(more)
        return [
            CommentData(
                id=str(c.get("id")),
                author=_name(c.get("author")),
                created=parse_time(c.get("created")),
                body=_text(c.get("body")),
            )
            for c in raw
        ]

    def download(self, attachment: AttachmentData, out: IO[bytes], progress: Progress) -> int:
        url = attachment.content_url or (
            f"/rest/api/{self.version}/attachment/content/{attachment.id}"
        )
        try:
            with self.client.stream("GET", url, headers={"Accept": "*/*"}) as response:
                self._check(response, attachment.filename)
                return stream_to(response, out, progress)
        except httpx.HTTPError as exc:
            raise explain_http(exc, attachment.filename) from exc

    def test_connection(self) -> str:
        me = self._get("/myself", "the service account")
        name = me.get("displayName") or me.get("emailAddress") or me.get("name") or "?"
        return f"Connected to Jira as {name} (REST API v{self.version})."

    # --- Comments -------------------------------------------------------------------------

    def add_comment(self, key: str, blocks: Sequence[Block]) -> PostedComment:
        body = to_adf(blocks) if self.version == "3" else to_wiki(blocks)
        try:
            # A redirect would turn this into a harmless GET, which then looks like a success.
            response = self.client.post(
                f"/rest/api/{self.version}/issue/{key}/comment",
                json={"body": body},
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            raise comment_failed(exc, "Jira") from exc
        said = _said(response)
        if response.status_code in (400, 403, 404, 413):
            raise TrackerError(
                said or f"The service account may not add comments to {key}, or can't see it."
            )
        if 300 <= response.status_code < 500:
            self._check(response, "the comment")
            raise TrackerError(
                f"Jira answered with another address ({response.status_code}). Is the address in "
                "LUMINA Admin right?"
            )
        if response.status_code != 201:
            raise CommentUnsure(
                f"Jira answered {response.status_code}" + (f": {said}" if said else ".")
            )
        try:
            comment_id = str(response.json().get("id") or "")
        except (ValueError, AttributeError):
            comment_id = ""
        url = f"{self.config.base_url.rstrip('/')}/browse/{key}"
        return PostedComment(
            comment_id, f"{url}?focusedCommentId={comment_id}" if comment_id else url
        )

    def comment_check(self, prefixes: list[str]) -> str:
        if not prefixes:
            return (
                "No project with ticket prefixes uses this connection, so LUMINA can't ask if it "
                "may add comments."
            )
        if may_not := self._without("ADD_COMMENTS", prefixes):
            raise TrackerError(
                f"It may not add comments in {and_list(may_not)}. Give the service account the "
                "permission “Add comments” there."
            )
        return f"It may add comments in {and_list(prefixes)}."

    def _without(self, right: str, prefixes: list[str]) -> list[str]:
        """The Jira projects in which the service account doesn't have this right."""
        missing = []
        for prefix in prefixes:
            data = self._get(
                "/mypermissions", f"the project {prefix}", projectKey=prefix, permissions=right
            )
            if not ((data.get("permissions") or {}).get(right) or {}).get("havePermission"):
                missing.append(prefix)
        return missing

    # --- Tags: labels in Jira ---------------------------------------------------------------

    def add_tag(self, key: str, tag: str) -> bool:
        issue = self._get(f"/issue/{key}", key, fields="labels")
        if tag in ((issue.get("fields") or {}).get("labels") or []):
            return False
        try:
            # "add" leaves the other labels alone, also one that somebody adds at this moment.
            response = self.client.put(
                f"/rest/api/{self.version}/issue/{key}",
                json={"update": {"labels": [{"add": tag}]}},
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            raise explain_http(exc, f"the tag of {key}") from exc
        status, said = response.status_code, _said(response)
        if status in (200, 204):
            return True
        if status in (400, 403):
            # 400: the field "Labels" is not on the project's edit screen, for example.
            raise TrackerError(
                (says("Jira", said) if said else f"The service account may not edit {key}.")
                + " The LUMINA Admin can fix that."
            )
        if 300 <= status < 400:
            raise TrackerError(
                f"Jira answered with another address ({status}). Is the address in LUMINA Admin "
                "right?"
            )
        self._check(response, key)
        raise TrackerError(f"Jira answered {status} for {key}.")

    def tag_check(self, prefixes: list[str]) -> str:
        if not prefixes:
            return "Jira shows with the first tag whether the service account may add it."
        if may_not := self._without("EDIT_ISSUES", prefixes):
            raise TrackerError(
                f"The service account may not edit tickets in {and_list(may_not)}. Give it the "
                "permission “Edit issues” there."
            )
        return f"The service account may edit tickets in {and_list(prefixes)}."
