"""The report tools (phase 4): fill the template section by section, then submit. Or say that
nobody wants a report (``skip_report``).

The draft is ``/notes/report-draft.json``: part of the notes, so it carries over to the
next turn (the agent updates only what changed) and the engineers see it fill up. Only
these tools write it. ``submit_report`` runs every check and either returns the problems
or makes the turn's report version.
"""

import contextlib
import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from langchain_core.tools import BaseTool, InjectedToolCallId, tool

from lumina.reports import checks, template

DRAFT = "notes/report-draft.json"


def draft_path(root: Path) -> Path:
    return root / DRAFT


def load_draft(root: Path) -> dict[str, Any]:
    path = draft_path(root)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _save(root: Path, draft: dict[str, Any]) -> None:
    path = draft_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(draft, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _status(draft: dict[str, Any], tpl: template.Template = template.RCA) -> str:
    missing = [s.id for s in tpl.sections if s.required and not draft.get(s.id)]
    filled = [s.id for s in tpl.sections if draft.get(s.id)]
    return f"Filled: {', '.join(filled) or 'none'}. " + (
        f"Still required: {', '.join(missing)}." if missing else "All required sections are filled."
    )


def make_report_tools(
    root: Path,
    submit: Callable[[checks.Checked], int],
    reader: checks.EvidenceReader | None = None,
    tpl: template.Template = template.RCA,
    attach: Callable[[checks.Checked], list[str]] | None = None,
    stopped: Callable[[], str] = lambda: "",
) -> list[BaseTool]:
    """``submit`` makes the report version from a checked draft and returns its number.
    ``attach`` adds what the agent doesn't fill (RCA + FTA: the fault tree) to a checked
    draft, or returns what blocks the report. ``stopped`` says who stopped the search in this
    turn, if someone did."""
    reader = reader or checks.EvidenceReader(root)
    # The agent may fill several sections in parallel (tool calls run in threads).
    lock = threading.Lock()
    reminded = False

    @tool
    def report_fill_section(
        section: str,
        content: Any,
        tool_call_id: Annotated[str, InjectedToolCallId] = "",
    ) -> str:
        """Fill or replace one section of the report draft (/notes/report-draft.json).

        Args:
            section: The section id from the report template, for example root_cause.
            content: The section's content in the shape the template gives for it (text,
                an object or a list). Cite lines as /inputs/<file>:<line> or
                /inputs/<file>:<first>-<last>, tool results as #<n>, an engineer's
                statement as 'engineer: <who said what>'.
        """
        if isinstance(content, str) and section != "summary":
            with contextlib.suppress(ValueError):
                content = json.loads(content)
        value, problems = checks.check_section(section, content, reader, tpl)
        if problems:
            return "Error: the section was not saved.\n- " + "\n- ".join(problems)
        with lock:
            draft = load_draft(root)
            draft[section] = value
            _save(root, draft)
        cited = reader.cited_calls(checks.walk_refs(value))
        return f"Saved {section}. {_status(draft, tpl)}{cited}"

    @tool
    def report_clear_section(
        section: str, tool_call_id: Annotated[str, InjectedToolCallId] = ""
    ) -> str:
        """Remove an optional section from the report draft.

        Args:
            section: The section id to remove.
        """
        with lock:
            draft = load_draft(root)
            if section not in draft:
                return f"{section} is not in the draft. {_status(draft, tpl)}"
            del draft[section]
            _save(root, draft)
        return f"Removed {section}. {_status(draft, tpl)}"

    @tool
    def submit_report(tool_call_id: Annotated[str, InjectedToolCallId] = "") -> str:
        """Check the whole draft and, if it passes, make it the next report version.

        Checks: required sections, shapes, every cited line and tool result exists, labels
        and evidence rules, no confidence ratings. Problems come back as a list to fix.
        Submitting again in the same turn replaces this turn's version.
        """
        nonlocal reminded
        with lock:
            draft = load_draft(root)
        checked = checks.check_draft(draft, reader, tpl)
        if checked.ok and attach is not None:
            checked.problems.extend(attach(checked))
        by = stopped()
        left = any(g.get("not_checked") for g in checked.content.get("gaps") or [])
        if checked.ok and by and not left and not reminded:
            reminded = True  # once: perhaps there was nothing left to look at
            return (
                f"Error: the report was not submitted. {by} stopped the search, and gaps doesn't "
                'say what was not checked because of it. Add one item each, with "not_checked": '
                "true, and submit again. If nothing was left to check, just submit again."
            )
        if not checked.ok:
            return "Error: the report was not submitted. Fix these and submit again:\n- " + (
                "\n- ".join(checked.problems)
            )
        version = submit(checked)
        rc = checked.content["root_cause"]
        cause = tpl.by_id["root_cause"].title.lower()
        return (
            f"Report v{version} is made ({cause}: {template.LABEL_TEXT[rc['label']]}). "
            "The engineers can open it now. Give your reply."
        )

    return [report_fill_section, report_clear_section, submit_report]


SKIPPED = """No report, as {by} asked. Your reply is the result now. Give the whole analysis in it:
- what should have happened, and where it went wrong;
- the cause with its label (Confirmed or Hypothesis) and the evidence, as /inputs/<file>:<line>;
- what speaks against it, and the other causes that stay open;
- what you did not check, and what would decide the open causes.
The engineers can ask for the report later."""


def make_skip_report(
    who_asked: Callable[[str], str],
    skipped: Callable[[str, str], None],
    has_report: Callable[[], bool],
) -> BaseTool:
    """``who_asked`` says which person wrote the words, or nothing. ``skipped`` records it."""

    @tool
    def skip_report(words: str, tool_call_id: Annotated[str, InjectedToolCallId] = "") -> str:
        """End without a report, because an engineer asked for none. Not for thin evidence: that
        is a report with a Hypothesis and gaps.

        Args:
            words: The words of the engineer's request or message that ask for no report, copied
                word for word.
        """
        if has_report():
            return "There is a report already, and nothing asks for another version. Just reply."
        by = who_asked(words)
        if not by:
            return (
                "Error: no engineer wrote these words to you. Copy them word for word from the "
                "request or a message. If nobody asked for no report, write it: "
                "report_fill_section, then submit_report."
            )
        skipped(words, by)
        return SKIPPED.replace("{by}", by)

    return skip_report
