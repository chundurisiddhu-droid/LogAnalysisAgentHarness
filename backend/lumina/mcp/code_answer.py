"""An answer about the code, as an assistant reads it (ask_code, get_code_answer)."""

from typing import Any

from lumina.config import Settings
from lumina.errors import NotFound
from lumina.models import AskStatus, CodeQuestion
from lumina.services import code_questions

MAX_LINES = 100  # log lines in one answer; the page has them all
MAX_CODE = 40


def waiting(q: CodeQuestion) -> bool:
    """Is there more to come?"""
    if q.status in code_questions.OPEN:
        return True
    return (q.logs or {}).get("status") in code_questions.OPEN


def of(settings: Settings, base: str, q: CodeQuestion) -> dict[str, Any]:
    out: dict[str, Any] = {
        "question_id": str(q.id),
        "question": q.question,
        "status": q.status,
        "link": f"{base}/projects/{q.project.key}/ask/{q.id}",
        "graph": q.graph_label,
    }
    if q.status in code_questions.OPEN:
        out["progress"] = q.progress
    if q.status == AskStatus.failed:
        out["error"] = q.error
    if q.answer is not None:
        out |= _answer(q.answer)
    if q.logs:
        out["logs"] = _logs(settings, q)
    if waiting(q):
        out["next"] = "Call get_code_answer with this question_id and wait_seconds=60."
    return out


def _answer(answer: dict[str, Any]) -> dict[str, Any]:
    names = {c["n"]: c["name"] for c in answer["code"]}
    shown = answer["code"][:MAX_CODE]
    there = {c["n"] for c in shown}
    code = []
    for c in shown:
        item = {
            "n": c["n"],
            "name": c["name"],
            "kind": c["kind"],
            "where": f"{c['file']}:{c['line']}" if c["line"] else c["file"],
        }
        if c["prints"]:
            item["logs"] = [p["text"][:300] for p in c["prints"][:10]]
        if c["comments"]:
            item["comments"] = [x["text"][:300] for x in c["comments"]]
        code.append(item)
    links = [
        f"[{x['from']}] {x['relation']} [{x['to']}]"
        + (f" at line {x['line']}" if x["line"] else "")
        + (" (inferred)" if x["inferred"] else "")
        for x in answer["links"]
        if x["from"] in there and x["to"] in there
    ]
    out = {"outcome": answer["outcome"], "answer": answer["answer"], "code": code, "links": links}
    if answer["no_link"]:
        out["no_way"] = [
            f"[{x['from']}] {names[x['from']]} to [{x['to']}] {names[x['to']]}"
            for x in answer["no_link"]
        ]
    if answer["choices"]:
        out["ask_instead"] = [c["question"] for c in answer["choices"]]
    if answer["notes"]:
        out["notes"] = answer["notes"]
    out["functions_found"] = answer["found"]
    if len(answer["code"]) > len(shown):
        out["left_out"] = f"{len(answer['code']) - len(shown)} more functions are on the page."
    return out


def _logs(settings: Settings, q: CodeQuestion) -> dict[str, Any]:
    logs = q.logs or {}
    out: dict[str, Any] = {"status": logs["status"]}
    if logs.get("error"):
        out["error"] = logs["error"]
    if logs["status"] != AskStatus.done or q.answer is None:
        return out
    out["searched"] = f"{logs['searched_lines']:,} lines in {len(logs['files'])} files"
    if logs["not_searched"]:
        out["not_searched"] = logs["not_searched"]
    out["found_lines"] = logs["found_lines"]
    try:
        lines, total = code_questions.log_lines(
            settings, q, code_questions.cited_texts(q.answer), 0, MAX_LINES
        )
    except NotFound:
        out["lines"] = "The log files were deleted."
        return out
    out["lines"] = [f"{x.path.removeprefix('/inputs/')}:{x.line_no}: {x.text[:600]}" for x in lines]
    out["note"] = (
        f"The first {len(lines)} of {total:,} lines that the code named in the answer can have "
        "printed, in time order. A log text that isn't there doesn't show that the code didn't "
        "run."
    )
    return out
