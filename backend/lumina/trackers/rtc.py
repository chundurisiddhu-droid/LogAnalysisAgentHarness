"""RTC (IBM Engineering Workflow Management) adapter, through OSLC CM 2.0.

On a real EWM server, reading a work item has worked (22 Dec 2026); the rest of spike S2 is
open. Everything that may differ between servers is a setting: the address (for example
``https://rtc.example.com/ccm``), the login (``form`` = Jazz form login with
j_security_check, ``basic``, or ``bearer`` for a token) and, in *extra*, the OSLC property
names.
"""

import html
import json
import re
from collections.abc import Sequence
from html.parser import HTMLParser
from typing import IO, Any
from xml.etree import ElementTree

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
    comment_failed,
    explain_http,
    http_client,
    names_of,
    parse_time,
    says,
    stream_to,
)
from lumina.trackers.comments import Block, to_html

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
FOUND_IN = "rtc_cm:foundIn"  # "Found In": a release of the project area
AUTH_REQUIRED = "x-com-ibm-team-repository-web-auth-msg"
CONTENT_PATH = "/resource/content/"
REASON_BYTES = 64 * 1024
REASON_CHARS = 300
RDF_XML = "application/rdf+xml"
COMMENT = """<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
    xmlns:dcterms="http://purl.org/dc/terms/">
  <rdf:Description rdf:about="{about}">
    <rdf:type rdf:resource="http://open-services.net/ns/core#Comment"/>
    <dcterms:description rdf:parseType="Literal">{text}</dcterms:description>
  </rdf:Description>
</rdf:RDF>
"""
# RTC keeps the tags of a work item as one text, with commas between them. A server that has an
# element for each tag gets them back the same way.
TAGS = "dcterms:subject"
TAGS_TAG = "{http://purl.org/dc/terms/}subject"
ABOUT = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about"
TAGGED = """<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
    xmlns:dcterms="http://purl.org/dc/terms/">
  <rdf:Description rdf:about="{about}">
    {tags}
  </rdf:Description>
</rdf:RDF>
"""
SUBJECT = (
    '<dcterms:subject rdf:datatype="http://www.w3.org/2001/XMLSchema#string">{}</dcterms:subject>'
)
TAG_TRIES = 3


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


def _named(value: Any) -> bool:
    """An address says nothing to a person: "_kT8x0" is no software version."""
    return bool(value.get("dcterms:title")) if isinstance(value, dict) else True


def _list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, dict) and "rdfs:member" in value:
        value = value["rdfs:member"]
    return value if isinstance(value, list) else [value]


def _address(value: Any) -> str:
    """The address in an OSLC link, or a plain value."""
    if isinstance(value, dict):
        value = value.get("rdf:resource")
    return str(value or "")


def _reason(response: httpx.Response) -> str:
    """What RTC itself says about an error, from its JSON message or its HTML page."""
    body = b""
    for chunk in response.iter_bytes():
        body += chunk
        if len(body) >= REASON_BYTES:
            break
    text = body[:REASON_BYTES].decode(response.encoding or "utf-8", "replace")
    try:
        data = json.loads(text)
    except ValueError:
        said = text
        if re.search("html|xml", response.headers.get("content-type", "")):
            said = html_to_text(re.sub(r"(?is)<(script|style|title)\b.*?</\1>", "", text))
    else:
        fields = data.items() if isinstance(data, dict) else []
        said = next((str(v) for k, v in fields if k.lower().endswith("message") and v), "")
    said = " ".join(said.split())
    return said if len(said) <= REASON_CHARS else said[:REASON_CHARS].rstrip() + "…"


def _has_tag(tags: list[str], tag: str) -> bool:
    """Upper and lower case count as the same: nobody wants the same tag twice."""
    return tag.casefold() in {t.casefold() for t in re.split(r"[,\s]+", " ".join(tags))}


def _rdf(response: httpx.Response, what: str) -> ElementTree.Element:
    try:
        return ElementTree.fromstring(response.content)
    except ElementTree.ParseError as exc:
        raise TrackerError(
            f"RTC answered {what} with something that isn't RDF. Is the address right (it "
            "usually ends in /ccm)?"
        ) from exc


class ChangedMeanwhile(TrackerError):
    """The work item is not as it was when LUMINA read it a moment ago."""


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
            raise LoginRefused(
                "RTC refused the service account. Check the user name and password in LUMINA Admin."
            )
        self._logged_in = True

    def _get(
        self,
        url: str,
        what: str,
        params: dict[str, str] | None = None,
        accept: str = OSLC_HEADERS["Accept"],
    ) -> httpx.Response:
        self._login()
        try:
            headers = {**OSLC_HEADERS, "Accept": accept}
            response = self.client.get(url, params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise explain_http(exc, what) from exc
        self._check(response, what)
        return response

    def _check(self, response: httpx.Response, what: str) -> None:
        if response.headers.get(AUTH_REQUIRED) == "authrequired" or response.status_code == 401:
            raise LoginRefused(
                "RTC asks for a login. Check the login type, user name and secret in LUMINA Admin."
            )
        if response.status_code == 403:
            raise TrackerError(f"The service account may not see {what}.")
        if response.status_code == 404:
            raise TicketNotFound(f"{what} doesn't exist, or the service account can't see it.")
        if response.status_code >= 400:
            said = _reason(response)
            raise TrackerError(
                f"RTC answered {response.status_code} for {what}" + (f": {said}" if said else ".")
            )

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
            attachments.append(
                AttachmentData(
                    id=str(a.get("dcterms:identifier") or resource.rsplit("/", 1)[-1] or name),
                    filename=name,
                    size=int(a["rtc_cm:contentLength"]) if a.get("rtc_cm:contentLength") else None,
                    mime_type=str(a.get("rtc_cm:contentType") or ""),
                    created=parse_time(a.get("dcterms:created")),
                    content_url=_address(a.get("rtc_cm:content")) or resource,
                )
            )
        return TicketData(
            key=key,
            url=self._work_item_url(key),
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

    def fetch_versions(self, key: str) -> list[str]:
        # A server that doesn't know a property may refuse the whole request, so this is one of its
        # own. The link to the release comes with its title, or only as an address.
        field = str(self.config.extra.get(VERSION_FIELD) or "").strip() or FOUND_IN
        what = f"the version of work item {key}"
        response = self._get(
            f"/oslc/workitems/{key}", what, params={"oslc.properties": f"{field}{{dcterms:title}}"}
        )
        found = [v for v in _list(self._json(response, what).get(field)) if v]
        titles = [v["dcterms:title"] if isinstance(v, dict) else v for v in found if _named(v)]
        return names_of([html_to_text(t) for t in titles])

    def _work_item_url(self, key: str) -> str:
        base = self.config.base_url.rstrip("/")
        return f"{base}/resource/itemName/com.ibm.team.workitem.WorkItem/{key}"

    def _file_url(self, url: str) -> str:
        """The address of the file itself. When the work item gave only the address of the
        attachment's record, the record says where the file is."""
        if CONTENT_PATH in url:
            return url
        with self.client.stream("GET", url, headers={**OSLC_HEADERS, "Referer": url}) as record:
            if record.status_code >= 400 or "json" not in record.headers.get("content-type", ""):
                return url
            record.read()
            return _address(self._json(record, "the attachment").get("rtc_cm:content")) or url

    def download(self, attachment: AttachmentData, out: IO[bytes], progress: Progress) -> int:
        self._login()
        try:
            url = self._file_url(attachment.content_url)
            # Jazz refuses a file asked for without a Referer: 400, "You have followed a direct
            # link to content hosted in a Jazz server". The file's own address is accepted.
            headers = {"OSLC-Core-Version": "2.0", "Accept": "*/*", "Referer": url}
            with self.client.stream("GET", url, headers=headers) as response:
                self._check(response, attachment.filename)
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

    # --- Comments -----------------------------------------------------------------------------

    def add_comment(self, key: str, blocks: Sequence[Block]) -> PostedComment:
        """As the Python library rtcclient does it, which is used with real servers: the list of
        comments says how many there are, and the new one is posted next to it."""
        base = self.config.base_url.rstrip("/")
        comments = f"{base}/oslc/workitems/{key}/{self.props['comments']}"
        self._login()
        try:
            listed = self.client.get(comments, headers={"Accept": "text/xml"})
        except httpx.HTTPError as exc:
            raise explain_http(exc, f"the comments of work item {key}") from exc
        self._check(listed, f"work item {key}")
        count = re.search(r"totalCount=\"(\d+)\"", listed.text)
        about = f"{comments}/{count[1] if count else 0}"
        headers = {
            "OSLC-Core-Version": "2.0",
            "Content-Type": RDF_XML,
            "Accept": RDF_XML,
            "Referer": self._work_item_url(key),
        }
        if etag := listed.headers.get("etag"):
            headers["If-Match"] = etag  # somebody else's comment at this moment: 412
        content = COMMENT.format(about=html.escape(about), text=to_html(blocks)).encode()
        # Some servers may know only the list's own address. "Not there" wrote nothing, so a
        # second try is safe.
        for address in (f"{comments}/oslc:comment", comments):
            try:
                response = self.client.post(
                    address, content=content, headers=headers, follow_redirects=False
                )
            except httpx.HTTPError as exc:
                raise comment_failed(exc, "RTC") from exc
            if response.status_code not in (404, 405):
                break
        self._check_written(
            response, "comment", f"The service account may not add comments to {key}."
        )
        if response.status_code not in (200, 201):
            said = _reason(response)
            raise CommentUnsure(
                f"RTC answered {response.status_code}" + (f": {said}" if said else ".")
            )
        if response.status_code == 200 and "html" in response.headers.get("content-type", ""):
            raise CommentUnsure("RTC answered with a web page.")
        place = response.headers.get("location") or (about if count else "")
        return PostedComment(place.rstrip("/").rsplit("/", 1)[-1], self._work_item_url(key))

    def _check_written(self, response: httpx.Response, what: str, may_not: str) -> None:
        """Did RTC refuse a comment or a tag? Then nothing was written."""
        status = response.status_code
        if response.headers.get(AUTH_REQUIRED) or status == 401:
            # Not LoginRefused: it has just let the account read the work item, so tickets still
            # come in.
            raise TrackerError(
                f"RTC asks for a login before it takes the {what}. Check in LUMINA Admin if the "
                "service account may write."
            )
        if status == 412:
            raise ChangedMeanwhile("Someone else changed the work item at this moment. Try again.")
        if 400 <= status < 500:
            raise TrackerError(_reason(response) or may_not)
        if 300 <= status < 400:
            raise TrackerError(
                f"RTC answered with another address ({status}). Is the address in LUMINA Admin "
                "right?"
            )

    def comment_check(self, prefixes: list[str]) -> str:
        return "RTC does not say in advance if it may add comments. The first one shows it."

    # --- Tags -----------------------------------------------------------------------------------

    def add_tag(self, key: str, tag: str) -> bool:
        """The way IBM's article on OSLC CM 2.0 shows it: read the one property, and put it back
        with the tag at its end. With the ETag, RTC refuses that when somebody changed the work
        item in between; LUMINA then looks again, so nobody's tag gets lost."""
        for last in (*[False] * (TAG_TRIES - 1), True):
            tags, etag, about = self._tags(key)
            if _has_tag(tags, tag):
                return False
            try:
                new = [f"{tags[0]}, {tag}"] if len(tags) == 1 else [*tags, tag]
                self._put_tags(key, new, etag, about)
                break
            except ChangedMeanwhile:
                if last:
                    raise
        # Not every server says so when it leaves a change out.
        if not _has_tag(self._tags(key)[0], tag):
            raise TrackerError(f"RTC took the change, but work item {key} doesn't have the tag.")
        return True

    def _tags(self, key: str) -> tuple[list[str], str, str]:
        """The tags of a work item as RTC writes them, its ETag, and what RTC calls it."""
        what, address = f"work item {key}", f"/oslc/workitems/{key}"
        response = self._get(address, what, params={"oslc.properties": TAGS}, accept=RDF_XML)
        root = _rdf(response, what)
        found = root.findall(f".//{TAGS_TAG}")
        if not found:
            # No tags, or this server names them only in the whole work item? A wrong guess here
            # would write over them.
            found = _rdf(self._get(address, what, accept=RDF_XML), what).findall(f".//{TAGS_TAG}")
        about = next((node.get(ABOUT, "") for node in root if node.get(ABOUT)), "")
        texts = [text for tags in found if (text := (tags.text or "").strip().rstrip(","))]
        return texts, response.headers.get("etag", ""), about or self._work_item_url(key)

    def _put_tags(self, key: str, tags: list[str], etag: str, about: str) -> None:
        if not etag:
            raise TrackerError(
                f"RTC didn't say which version of work item {key} this is, so LUMINA left it as "
                "it is: it could write over a change of somebody else."
            )
        body = TAGGED.format(
            about=html.escape(about),
            tags="\n    ".join(SUBJECT.format(html.escape(text)) for text in tags),
        )
        try:
            response = self.client.put(
                f"/oslc/workitems/{key}",
                params={"oslc.properties": TAGS},  # without it, RTC empties all other fields
                content=body.encode(),
                headers={
                    "OSLC-Core-Version": "2.0",
                    "Content-Type": RDF_XML,
                    "Accept": RDF_XML,
                    "Referer": self._work_item_url(key),
                    "If-Match": etag,
                },
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            raise explain_http(exc, f"the tag of work item {key}") from exc
        if response.status_code == 403:
            said = _reason(response)
            raise TrackerError(
                (says("RTC", said) if said else f"The service account may not change {key}.")
                + " The LUMINA Admin can fix that."
            )
        self._check_written(response, "tag", f"RTC answered {response.status_code}.")
        if response.status_code >= 500:
            said = _reason(response)
            raise TrackerError(
                f"RTC answered {response.status_code} for the tag" + (f": {said}" if said else ".")
            )

    def tag_check(self, prefixes: list[str]) -> str:
        return "RTC shows with the first tag whether the service account may add it."
