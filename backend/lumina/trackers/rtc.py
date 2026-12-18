"""RTC (IBM Engineering Workflow Management) adapter, through OSLC CM 2.0.

Not yet tried against a real EWM server: that is spike S2, once Siddhu sets the server
details in LUMINA Admin (F-13). Everything that may differ between servers is a
setting: the address (for example ``https://rtc.example.com/ccm``), the login
(``form`` = Jazz form login with j_security_check, ``basic``, or ``bearer`` for a token)
and, in *extra*, the OSLC property names.
"""

import html
import re
from html.parser import HTMLParser
from typing import IO, Any

import httpx

from lumina.trackers.base import (
    AttachmentData,
    CommentData,
    ConnectionConfig,
    Progress,
    TicketData,
    TicketNotFound,
    TrackerError,
    explain_http,
    http_client,
    parse_time,
    stream_to,
)

OSLC_HEADERS = {"OSLC-Core-Version": "2.0", "Accept": "application/json"}
ATTACHMENT_LINK = "rtc_cm:com.ibm.team.workitem.linktype.attachment.attachment"
DEFAULT_PROPERTIES = {
    "title": "dcterms:title",
    "description": "dcterms:description",
    "created": "dcterms:created",
    "creator": "dcterms:creator",
    "state": "rtc_cm:state",
    "priority": "oslc_cmx:priority",
    "filed_against": "rtc_cm:filedAgainst",
    "comments": "rtc_cm:comments",
    "attachments": ATTACHMENT_LINK,
}
AUTH_REQUIRED = "x-com-ibm-team-repository-web-auth-msg"


class _Text(HTMLParser):
    BLOCKS = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "pre"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br":
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n- ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_text(value: Any) -> str:
    if not value:
        return ""
    parser = _Text()
    parser.feed(str(value))
    text = html.unescape("".join(parser.parts))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _title(value: Any) -> str:
    """An OSLC link, inlined with oslc.properties, or a plain value."""
    if isinstance(value, dict):
        for key in ("dcterms:title", "foaf:name", "rdfs:label", "oslc:label"):
            if value.get(key):
                return str(value[key])
        resource = value.get("rdf:resource") or ""
        return str(resource).rstrip("/").rsplit("/", 1)[-1]
    return str(value or "")


def _list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, dict) and "rdfs:member" in value:
        value = value["rdfs:member"]
    return value if isinstance(value, list) else [value]


class RtcAdapter:
    def __init__(
        self, config: ConnectionConfig, transport: httpx.BaseTransport | None = None
    ) -> None:
        if not config.base_url:
            raise TrackerError("The RTC address is not set. Set it in LUMINA Admin.")
        self.config = config
        self.props = {**DEFAULT_PROPERTIES, **(config.extra.get("properties") or {})}
        self.client = http_client(config, transport)
        if config.auth_type == "bearer":
            self.client.headers["Authorization"] = f"Bearer {config.secret}"
        elif config.auth_type == "basic":
            self.client.auth = httpx.BasicAuth(config.username, config.secret)
        self._logged_in = config.auth_type != "form"

    def close(self) -> None:
        self.client.close()

    # --- Jazz form login -------------------------------------------------------------

    def _login(self) -> None:
        if self._logged_in:
            return
        try:
            self.client.get("/authenticated/identity")
            response = self.client.post(
                "/authenticated/j_security_check",
                data={"j_username": self.config.username, "j_password": self.config.secret},
            )
        except httpx.HTTPError as exc:
            raise explain_http(exc, "the RTC login") from exc
        if response.headers.get(AUTH_REQUIRED) == "authfailed" or response.status_code >= 400:
            raise TrackerError(
                "RTC refused the service account. Check the user name and password in LUMINA Admin."
            )
        self._logged_in = True

    def _get(self, url: str, what: str, params: dict[str, str] | None = None) -> httpx.Response:
        self._login()
        try:
            response = self.client.get(url, params=params, headers=OSLC_HEADERS)
        except httpx.HTTPError as exc:
            raise explain_http(exc, what) from exc
        if response.headers.get(AUTH_REQUIRED) == "authrequired" or response.status_code == 401:
            raise TrackerError(
                "RTC asks for a login. Check the login type, user name and secret in LUMINA Admin."
            )
        if response.status_code == 403:
            raise TrackerError(f"The service account may not see {what}.")
        if response.status_code == 404:
            raise TicketNotFound(f"{what} doesn't exist, or the service account can't see it.")
        if response.status_code >= 400:
            raise TrackerError(f"RTC answered {response.status_code} for {what}.")
        return response

    def _json(self, response: httpx.Response, what: str) -> dict[str, Any]:
        try:
            data = response.json()
        except ValueError as exc:
            raise TrackerError(
                f"RTC answered {what} with something that isn't JSON. Is the address right "
                "(it usually ends in /ccm)?"
            ) from exc
        return data if isinstance(data, dict) else {}

    # --- Work items ---------------------------------------------------------------------

    def _selection(self) -> str:
        p = self.props
        named = "{dcterms:title,foaf:name}"
        return ",".join(
            [
                p["title"],
                p["description"],
                p["created"],
                f"{p['creator']}{named}",
                f"{p['state']}{named}",
                f"{p['priority']}{named}",
                f"{p['filed_against']}{named}",
                f"{p['comments']}{{dcterms:identifier,dcterms:description,dcterms:created,"
                f"dcterms:creator{named}}}",
                f"{p['attachments']}{{dcterms:identifier,dcterms:title,dcterms:created,"
                "rtc_cm:contentLength,rtc_cm:contentType,rtc_cm:content}",
            ]
        )

    def fetch_ticket(self, key: str) -> TicketData:
        what = f"work item {key}"
        response = self._get(
            f"/oslc/workitems/{key}", what, params={"oslc.properties": self._selection()}
        )
        data = self._json(response, what)
        p = self.props
        comments = []
        for i, c in enumerate(_list(data.get(p["comments"]))):
            if not isinstance(c, dict):
                continue
            comments.append(
                CommentData(
                    id=str(c.get("dcterms:identifier") or i),
                    author=_title(c.get("dcterms:creator")),
                    created=parse_time(c.get("dcterms:created")),
                    body=html_to_text(c.get("dcterms:description")),
                )
            )
        attachments = []
        for a in _list(data.get(p["attachments"])):
            if not isinstance(a, dict):
                continue
            resource = str(a.get("rdf:resource") or a.get("rdf:about") or "")
            label = str(a.get("dcterms:title") or a.get("oslc:label") or "")
            # Labels look like "12345: trace.log" when the attachment isn't inlined.
            name = re.sub(r"^\d+:\s*", "", label) or resource.rsplit("/", 1)[-1]
            content = a.get("rtc_cm:content")
            attachments.append(
                AttachmentData(
                    id=str(a.get("dcterms:identifier") or resource.rsplit("/", 1)[-1] or name),
                    filename=name,
                    size=int(a["rtc_cm:contentLength"]) if a.get("rtc_cm:contentLength") else None,
                    mime_type=str(a.get("rtc_cm:contentType") or ""),
                    created=parse_time(a.get("dcterms:created")),
                    content_url=str(
                        (content.get("rdf:resource") if isinstance(content, dict) else content)
                        or resource
                    ),
                )
            )
        base = self.config.base_url.rstrip("/")
        return TicketData(
            key=key,
            url=f"{base}/resource/itemName/com.ibm.team.workitem.WorkItem/{key}",
            summary=html_to_text(data.get(p["title"])),
            description=html_to_text(data.get(p["description"])),
            status=_title(data.get(p["state"])),
            priority=_title(data.get(p["priority"])),
            component=_title(data.get(p["filed_against"])),
            reporter=_title(data.get(p["creator"])),
            created=parse_time(data.get(p["created"])),
            comments=comments,
            attachments=attachments,
        )

    def download(self, attachment: AttachmentData, out: IO[bytes], progress: Progress) -> int:
        self._login()
        try:
            with self.client.stream("GET", attachment.content_url) as response:
                if response.status_code >= 400:
                    raise TrackerError(
                        f"RTC answered {response.status_code} for {attachment.filename}."
                    )
                return stream_to(response, out, progress)
        except httpx.HTTPError as exc:
            raise explain_http(exc, attachment.filename) from exc

    def test_connection(self) -> str:
        try:
            root = self.client.get("/rootservices")
        except httpx.HTTPError as exc:
            raise explain_http(exc, "the RTC root services") from exc
        if root.status_code >= 400:
            raise TrackerError(
                f"RTC answered {root.status_code} for /rootservices. Is the address right "
                "(it usually ends in /ccm)?"
            )
        self._login()
        response = self._get("/authenticated/identity", "the service account")
        who = self._json(response, "the identity check").get("userId") or self.config.username
        return f"Connected to RTC as {who}."
