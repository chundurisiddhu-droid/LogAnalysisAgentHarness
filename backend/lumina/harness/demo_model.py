"""The demo model: scripted steps that use the real tools, without an LLM.

Like the demo tracker, it lets anyone try the whole investigation page before the LLM
proxy is set up: it writes a plan, looks at the inputs, groups the errors, reads around
the first one, asks one question (in the UI), keeps notes and replies. It reports made-up
token counts and a made-up cost, so the cost panel moves. It finds nothing a person
couldn't, and every reply says it is the demo.
"""

import json
import re
import time
from decimal import Decimal
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from lumina.harness import demo_fta, demo_fta_only, demo_good_run, good_run, prompt
from lumina.harness.agent_setup import CODE_TOOLS, GRAPH_TOOLS, LOG_TOOLS
from lumina.harness.demo_fta import result_text
from lumina.harness.llm import PROVIDER
from lumina.harness.middleware import HURRY
from lumina.reports import template

PRICE_PER_1K_IN = Decimal("0.0025")
PRICE_PER_1K_OUT = Decimal("0.01")
SLOW_SECONDS = 4.0  # for each model call of a demo model with the deployment name "demo-slow"
# The plan, and the tool that does each step of it.
PLAN = {
    "List the inputs and their time ranges": "log_inventory",
    "Group the warnings and errors": "error_groups",
    "Read around the first error": "log_lines",
    "Look for other traces of it in the same file": "log_search",
    "Write notes": "write_file",
    "Reply with what was found": "",
}
_LOC = re.compile(r"\((/inputs/[^()\s]+):(\d+)\)")


def _call(name: str, args: dict[str, Any], n: int) -> dict[str, Any]:
    return {"name": name, "args": args, "id": f"demo-{n}-{name}", "type": "tool_call"}


class DemoModel(BaseChatModel):
    model_name: str = "Demo model"
    tool_names: list[str] = []
    seconds: float = 0  # how long each call takes

    @property
    def _llm_type(self) -> str:
        return "lumina-demo"

    def _get_ls_params(self, stop: list[str] | None = None, **kwargs: Any) -> Any:
        params = super()._get_ls_params(stop=stop, **kwargs)
        params["ls_provider"] = PROVIDER
        return params

    def bind_tools(self, tools: Any, **kwargs: Any) -> "DemoModel":  # type: ignore[override]
        names = []
        for t in tools:
            name = getattr(t, "name", None) or (t.get("name") if isinstance(t, dict) else None)
            if name is None and isinstance(t, dict):
                name = (t.get("function") or {}).get("name")
            if name:
                names.append(name)
        return self.model_copy(update={"tool_names": names})

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        time.sleep(self.seconds)
        reply = self._with_input(messages)._next(messages)
        text_in = sum(len(str(m.content)) for m in messages)
        text_out = len(str(reply.content)) + len(json.dumps([c["args"] for c in reply.tool_calls]))
        tokens_in, tokens_out = max(1, text_in // 4), max(1, text_out // 4)
        reply.usage_metadata = {
            "input_tokens": tokens_in,
            "output_tokens": tokens_out,
            "total_tokens": tokens_in + tokens_out,
        }
        cost = (PRICE_PER_1K_IN * tokens_in + PRICE_PER_1K_OUT * tokens_out) / 1000
        reply.response_metadata = {"lumina_cost": str(cost.quantize(Decimal("0.000001")))}
        return ChatResult(generations=[ChatGeneration(message=reply)])

    def _with_input(self, messages: list[BaseMessage]) -> "DemoModel":
        """This model without the tools that have nothing to read, as a real one leaves them
        alone: the instructions say what the investigation doesn't have."""
        instructions = str(messages[0].content)
        idle: list[str] = []
        if "# There are no logs" in instructions:
            idle += LOG_TOOLS
        if "# No code graph" in instructions:
            idle += GRAPH_TOOLS
        if "# The source code" not in instructions:
            idle += CODE_TOOLS
        if "# The good run" not in instructions:
            idle += ("compare_runs", *good_run.MAIN_ONLY)
        return self.model_copy(
            update={"tool_names": [name for name in self.tool_names if name not in idle]}
        )

    def _next(self, messages: list[BaseMessage]) -> AIMessage:
        """The next step, and with a request its answer and no report if it wants none."""
        after_all = _report_after_all(messages)
        messages = after_all or messages
        reply = self._step(messages)
        if "skip_report" not in self.tool_names or (request := _request(messages)) is None:
            return reply
        request, turn = request
        none = None if after_all else _NO_REPORT.search(request)
        names = {c["name"] for c in reply.tool_calls}
        if not any(isinstance(m, AIMessage) for m in turn) and names:
            reply.content = (
                f"**Demo model, no LLM.** You ask: “{request[:300].rstrip('.')}”. A real "
                "model works that way; I always do the same steps"
                + (", but I give no report." if none else ".")
            )
        elif none and names & {"report_fill_section", "submit_report"}:
            skipped = any(m.name == "skip_report" for m in turn if isinstance(m, ToolMessage))
            if not skipped:
                call = _call("skip_report", {"words": none.group(0)}, len(turn))
                return AIMessage(content="", tool_calls=[call])
            return AIMessage(
                content="**Demo model, no LLM.** No report, as you asked. I listed the inputs, "
                "grouped the errors and built a small fault tree; my notes are in "
                "/notes/findings.md.\n\nLabel: **Hypothesis**. A real model would give its whole "
                "analysis here: the cause with its evidence, what speaks against it and what stays "
                "open."
            )
        return reply

    def _step(self, messages: list[BaseMessage]) -> AIMessage:
        # Only this turn's part of the conversation decides the next step.
        last_human = max(
            (i for i, m in enumerate(messages) if isinstance(m, HumanMessage) and not _between(m)),
            default=0,
        )
        # More than one message in a row when an earlier turn ended before the agent began.
        first_human = last_human
        while first_human > 0 and str(messages[first_human - 1].id or "").endswith(_FIRST):
            first_human -= 1
        human = "\n\n".join(str(m.content) for m in messages[first_human : last_human + 1])
        turn = messages[last_human + 1 :]
        done = {c["name"] for m in turn if isinstance(m, AIMessage) for c in m.tool_calls}
        results = {m.name: result_text(m) for m in turn if isinstance(m, ToolMessage) and m.name}
        n = len(turn)
        fta = "fault_tree_add_event" in self.tool_names
        # Add FTA (phase 7): run the whole method again, now with the fault tree.
        add_fta = fta and "added a fault tree (FTA)" in human
        first_turn = "## Bug description" in human or "Start the investigation" in human or add_fta
        # The ticket, for titles: this turn's message, or the first one after Add FTA.
        ticket = next(
            (
                str(m.content)
                for m in messages
                if isinstance(m, HumanMessage) and "Start the investigation" in str(m.content)
            ),
            human,
        )
        role = (
            "branch-checker"
            if "branch_result" in self.tool_names
            else "reviewer"
            if "review_result" in self.tool_names
            else None
        )
        if role and not fta:  # LUMINA's own sub-agents of a fault tree
            return demo_fta.subagent_step(role, human, turn, n)
        said = [m for m in turn if isinstance(m, HumanMessage) and _between(m)]
        stopped = next((m for m in said if _STOPPED.match(str(m.content))), None)
        if turn and turn[-1] in said:
            return self._new_direction(said, stopped, turn, n)
        if stopped is not None:
            # No more searches: on to the report, with the ticket if there were none so far.
            done |= {"error_groups", "log_lines", "log_search", "graph_locate", "ask_user"}
            done |= {"write_todos", "write_file"}
            if not _GROUP.search(results.get("error_groups", "")):
                results["error_groups"] = (
                    f"1 × [T] {_title(ticket)}\n  first the ticket ({TICKET_LINE})"
                )

        if not first_turn:
            return self._follow_up(human, done, results, n, messages[: last_human + 1], turn)
        instructions = str(messages[0].content)
        no_failure = f"Template {template.FLOW_NO_LOGS.id} " in instructions  # maybe a good run
        if fta and (no_failure or "log_inventory" not in self.tool_names):
            return demo_fta_only.step(self.tool_names, _title(ticket), turn, n)
        if "write_todos" not in done:
            plan = [
                {"content": text, "status": "pending" if i else "in_progress"}
                for i, text in enumerate(PLAN)
            ]
            return AIMessage(
                content="Demo model: starting with a plan and the list of inputs.",
                tool_calls=[
                    _call("write_todos", {"todos": plan}, n),
                    _call("log_inventory", {}, n),
                ],
            )
        if "error_groups" not in done:
            return AIMessage(
                content="",
                tool_calls=[_call("error_groups", {"min_level": "E", "top": 10}, n)],
            )
        if "log_lines" not in done:
            m = _LOC.search(results.get("error_groups", ""))
            if m:
                line = int(m.group(2))
                return AIMessage(
                    content="",
                    tool_calls=[
                        _call(
                            "log_lines",
                            {
                                "file": m.group(1),
                                "first_line": max(1, line - 5),
                                "last_line": line + 5,
                            },
                            n,
                        )
                    ],
                )
            done.add("log_lines")
        # A broad search that finds only routine lines: with a demo decision model set, the
        # trace shows what checking tool results looks like.
        first = _LOC.search(results.get("error_groups", ""))
        if "log_search" in self.tool_names and "log_search" not in done and first:
            return AIMessage(
                content="Demo model: looking for other traces of the problem in the same file.",
                tool_calls=[
                    _call(
                        "log_search",
                        {
                            "pattern": r"queue depth|state \d+ -> \d+",
                            "files": [first.group(1)],
                            "looking_for": "Whether something piled up or changed state just "
                            "before the first error.",
                        },
                        n,
                    )
                ],
            )
        if first and stopped is None and (compared := self._compare(results, first, turn, n)):
            return compared
        if "graph_locate" in self.tool_names and "graph_locate" not in done:
            first = _LOC.search(results.get("error_groups", ""))
            text = _line_text(results.get("log_lines", ""), first) if first else ""
            if text:
                return AIMessage(
                    content="Demo model: looking up the first error in the code graph.",
                    tool_calls=[_call("graph_locate", {"text": text}, n)],
                )
            done.add("graph_locate")
        if stopped is None and (reading := _read_code(self.tool_names, done, results, n)):
            return reading
        if "ask_user" in self.tool_names and "ask_user" not in done and not add_fta:
            q = {
                "text": "Does the problem happen every time, or only sometimes?",
                "why": "A problem that happens every time points to a fixed condition; "
                "one that happens sometimes points to timing or state.",
                "options": ["Every time", "Sometimes", "Don't know"],
                "multi_select": False,
                "allow_text": True,
                "assumption": "Sometimes",
            }
            return AIMessage(content="", tool_calls=[_call("ask_user", {"questions": [q]}, n)])
        listed = sum(m.name == "log_inventory" for m in turn if isinstance(m, ToolMessage))
        if _NEW_FILE.search(results.get("ask_user", "")) and listed < 2:
            return AIMessage(
                content="Demo model: looking at the files that came with the answer.",
                tool_calls=[_call("log_inventory", {}, n)],
            )
        if "write_file" not in done:
            groups = results.get("error_groups", "No error groups.")
            lines = results.get("log_lines", "")
            answer = results.get("ask_user", "No question was asked (not a UI turn).")
            findings = (
                "# Findings (demo model)\n\n"
                "The demo model only collects material; it doesn't reason about it.\n\n"
                "## Most frequent errors\n\n```\n" + groups[:3000] + "\n```\n\n"
                "## Around the first one\n\n```\n" + lines[:3000] + "\n```\n\n"
                "## Answers\n\n" + answer + "\n"
            )
            return AIMessage(
                content="",
                tool_calls=[
                    _call(
                        "write_file", {"file_path": "/notes/findings.md", "content": findings}, n
                    ),
                    _call(
                        "write_todos",
                        {"todos": [{**t, "status": "completed"} for t in _plan(turn)]},
                        n,
                    ),
                ],
            )
        rc_event = None
        if fta:
            tools = self.tool_names
            if stopped is not None and not demo_fta.checked(turn):
                tools = [t for t in tools if t != "task"]  # branch-checker doesn't work any more
            step, rc_event = demo_fta.tree_step(
                tools, _title(ticket), results.get("error_groups", ""), turn, n
            )
            if step is not None:
                return step
        if "submit_report" in self.tool_names and "report_fill_section" not in done:
            sections = _demo_report(
                results.get("error_groups", ""), ticket, results.get("log_inventory", "")
            )
            code = _code_involved(results.get("graph_locate", ""), results.get("code_read", ""))
            if sections and code:
                sections["code_involved"] = code
            if sections and fta:
                sections.pop("expected_path")  # the fault tree has it
                if rc_event:
                    sections["root_cause"]["event"] = rc_event
                if f"Template {template.FTA.id} " in instructions:  # FTA on its own
                    known = template.FTA.by_id
                    sections = {k: v for k, v in sections.items() if k in known}
            if sections and "compare_findings" in done:  # there is a good run
                sections["gaps"] = [demo_fta.CODE_GAP] if fta else []
            if sections and stopped is not None:
                sections["gaps"] = [*sections["gaps"], *_not_checked(turn, stopped)]
            if sections:
                return AIMessage(
                    content="Demo model: filling the report template.",
                    tool_calls=[
                        _call("report_fill_section", {"section": k, "content": v}, n)
                        for k, v in sections.items()
                    ],
                )
        if "report_fill_section" in done and "submit_report" not in done:
            if fta and (review := demo_fta.review_step(self.tool_names, turn, n)):
                return review
            return AIMessage(content="", tool_calls=[_call("submit_report", {}, n)])
        first = _LOC.search(results.get("error_groups", ""))
        where = (
            f" The most frequent error first appears at {first.group(1)}:{first.group(2)}."
            if first
            else ""
        )
        made = results.get("submit_report", "")
        report = f" {made.split('.')[0]}." if made.startswith("Report v") else ""
        report = demo_good_run.said(turn) + report
        tree = (
            " I built a small fault tree from the error groups (each one a Hypothesis, causes "
            "outside the logs No data), had branch-checker label the first branch and the "
            "reviewer look at it before the report."
            if fta
            else ""
        )
        return AIMessage(
            content=(
                "**Demo model, no LLM.** I listed the inputs, grouped the errors and read around "
                f"the first one.{where}{tree} My notes are in /notes/findings.md.{report}\n\n"
                "Label: **Hypothesis**. A real model would now build the expected path, place "
                "the failure fence and try to disprove its own explanation. Choose a model behind "
                "an LLM endpoint for a real investigation."
            )
        )

    def _compare(
        self, results: dict[str, str], first: re.Match[str], turn: list[BaseMessage], n: int
    ) -> AIMessage | None:
        """The next step of the comparison with a good run, if there is one."""
        step = demo_good_run.step(
            self.tool_names,
            results.get("log_inventory", ""),
            results.get("log_lines", ""),
            (first.group(1), int(first.group(2))),
            turn,
        )
        if step is None:
            return None
        return AIMessage(content=step[0], tool_calls=[_call(*c, n) for c in step[1]])

    def _new_direction(
        self,
        said: list[HumanMessage],
        stopped: HumanMessage | None,
        turn: list[BaseMessage],
        n: int,
    ) -> AIMessage:
        """Someone wrote while it worked, or stopped the search: change the plan first."""
        if "write_todos" not in self.tool_names:
            return AIMessage(content="Demo model: I take it into account.")
        plan = [t for t in _plan(turn) if t["status"] == "completed"]
        if stopped is not None:
            plan.append({"content": "Write the report with what is there", "status": "in_progress"})
            return AIMessage(
                content="Demo model: I stop searching and write the report with what I have.",
                tool_calls=[_call("write_todos", {"todos": plan}, n)],
            )
        text = _said(said[-1])
        plan += [
            {"content": f"Look for: {text[:80]}", "status": "in_progress"},
            {"content": "Write notes", "status": "pending"},
            {"content": "Reply with what was found", "status": "pending"},
        ]
        calls = [_call("write_todos", {"todos": plan}, n)]
        words = [re.escape(w) for w in re.findall(r"[A-Za-z]{4,}", text)][:6]
        if "log_search" in self.tool_names and words:
            calls.append(_call("log_search", {"pattern": "|".join(words)}, n))
        return AIMessage(
            content="**Demo model, no LLM.** I change direction and look for the words of your "
            "message first. What I found so far stays in my notes.",
            tool_calls=calls,
        )

    def _follow_up(
        self,
        human: str,
        done: set[str],
        results: dict[str, str],
        n: int,
        history: list[BaseMessage] | None = None,
        turn: list[BaseMessage] | None = None,
    ) -> AIMessage:
        fta = "fault_tree_add_event" in self.tool_names
        if "Review of report v" in human and "submit_report" in self.tool_names:
            last = _last_sections(history or [])
            who = human.split(" wrote:", 1)[0].strip() or "an engineer"
            version = re.search(r"Review of report (v\d+)", human)
            cite = f"engineer: {who}, review of report {version.group(1) if version else ''}"
            rc_event = (last.get("root_cause") or {}).get("event")
            changes = demo_fta.event_changes(human, rc_event) if fta else []
            if fta and changes and "fault_tree_set_status" not in done:
                return AIMessage(
                    content="Demo model: taking the engineer's labels of the events over.",
                    tool_calls=demo_fta.review_events(human, who, cite.strip(), n, rc_event),
                )
            rc_new = next((new for eid, new, _ in changes if eid == rc_event), None)
            if rc_new in ("ruled_out", "no_data"):
                return AIMessage(
                    content=(
                        "**Demo model, no LLM.** You relabelled the root-cause event "
                        f"{rc_event}; the demo model can't pick another root cause. Choose a "
                        "model behind an LLM endpoint to go on."
                    )
                )
            if "report_fill_section" not in done:
                sections = _apply_review(human, last)
                if fta and rc_new and "root_cause" in last:
                    rc = json.loads(json.dumps(sections.get("root_cause", last["root_cause"])))
                    rc["label"] = rc_new
                    if not any(cite.strip() in e["refs"] for e in rc["evidence_for"]):
                        rc["evidence_for"].append(
                            {
                                "text": f"{who} reviewed event {rc_event} in the fault tree.",
                                "refs": [cite.strip()],
                            }
                        )
                    sections["root_cause"] = rc
                if sections:
                    return AIMessage(
                        content="Demo model: applying the review to the report.",
                        tool_calls=[
                            _call("report_fill_section", {"section": k, "content": v}, n)
                            for k, v in sections.items()
                        ],
                    )
            elif "submit_report" not in done:
                if fta and (review := demo_fta.review_step(self.tool_names, turn or [], n)):
                    return review
                return AIMessage(content="", tool_calls=[_call("submit_report", {}, n)])
            made = results.get("submit_report", "No report was made.")
            return AIMessage(
                content=(
                    "**Demo model, no LLM.** I took your review over as it is and cited it as an "
                    f"engineer's statement. {made.split(' The engineers')[0]} A real model would "
                    "check each change against the evidence first."
                )
            )
        if demo_good_run.NEW.search(human) and "compare_runs" in self.tool_names:
            return self._new_good_run(human, done, results, n, history or [], turn or [])
        if _NEW_FILE.search(human) and "log_inventory" in self.tool_names:
            return self._new_files(human, done, results, n, history or [], turn or [])
        if "read_file" not in done:
            return AIMessage(
                content="",
                tool_calls=[_call("read_file", {"file_path": "/notes/findings.md"}, n)],
            )
        asked = human.split("wrote:", 1)[-1].strip()[:200].rstrip(".")
        return AIMessage(
            content=(
                f"**Demo model, no LLM.** You wrote: “{asked}”. I re-read my notes "
                "(/notes/findings.md); a real model would now follow your message with new "
                "searches and update the notes."
            )
        )

    def _new_good_run(
        self,
        human: str,
        done: set[str],
        results: dict[str, str],
        n: int,
        history: list[BaseMessage],
        turn: list[BaseMessage],
    ) -> AIMessage:
        """A good run was added or marked: compare, and make the next version of the report."""
        if "error_groups" not in done:
            return AIMessage(
                content="Demo model: there is a good run now, so I compare the logs.",
                tool_calls=[
                    _call("log_inventory", {}, n),
                    _call("error_groups", {"min_level": "E", "top": 5}, n),
                ],
            )
        first = _LOC.search(results.get("error_groups", ""))
        if first and "log_lines" not in done:
            path, line = first.group(1), int(first.group(2))
            args = {"file": path, "first_line": max(1, line - 5), "last_line": line + 5}
            return AIMessage(content="", tool_calls=[_call("log_lines", args, n)])
        if first and (compared := self._compare(results, first, turn, n)):
            return compared
        sections = _last_sections(history)
        if "submit_report" in self.tool_names and "submit_report" not in done and sections:
            if "report_fill_section" not in done:
                filled = set(_FOR_GAP.findall(human))
                gaps = sections.get("gaps") or []
                left = [g for g in gaps if not g.get("good_run") and g["missing"] not in filled]
                if "compare_findings" not in done:
                    left.append(demo_good_run.GAP)
                elif "fault_tree_add_event" in self.tool_names and not left:
                    left = [demo_fta.CODE_GAP]
                fill = {"section": "gaps", "content": left}
                return AIMessage(
                    content="Demo model: updating the report.",
                    tool_calls=[_call("report_fill_section", fill, n)],
                )
            fta = "fault_tree_add_event" in self.tool_names
            if fta and (review := demo_fta.review_step(self.tool_names, turn, n)):
                return review
            return AIMessage(content="", tool_calls=[_call("submit_report", {}, n)])
        made = results.get("submit_report", "")
        report = f" {made.split('.')[0]}." if made.startswith("Report v") else ""
        return AIMessage(
            content=f"**Demo model, no LLM.**{demo_good_run.said(turn)}{report} A real model would "
            "now read the lines and the code behind each difference."
        )

    def _new_files(
        self,
        human: str,
        done: set[str],
        results: dict[str, str],
        n: int,
        history: list[BaseMessage],
        turn: list[BaseMessage],
    ) -> AIMessage:
        """Files were added: group their errors, and take the gaps they fill out of the report."""
        files = _NEW_FILE.findall(human)
        if "error_groups" not in done:
            return AIMessage(
                content="Demo model: looking at the new files.",
                tool_calls=[
                    _call("log_inventory", {}, n),
                    _call("error_groups", {"files": files, "min_level": "W", "top": 5}, n),
                ],
            )
        gaps = _last_sections(history).get("gaps") or []
        filled = set(_FOR_GAP.findall(human))
        left = [g for g in gaps if g["missing"] not in filled]
        if len(left) < len(gaps) and "submit_report" in self.tool_names:
            fta = "fault_tree_add_event" in self.tool_names
            if "report_fill_section" not in done:
                if fta and not left:  # its report has to say what would decide the open causes
                    left = [demo_good_run.GAP]
                return AIMessage(
                    content="Demo model: taking what was missing out of the report.",
                    tool_calls=[
                        _call("report_fill_section", {"section": "gaps", "content": left}, n)
                    ],
                )
            if "submit_report" not in done:
                if fta and (review := demo_fta.review_step(self.tool_names, turn, n)):
                    return review
                return AIMessage(content="", tool_calls=[_call("submit_report", {}, n)])
        first = _LOC.search(results.get("error_groups", ""))
        found = (
            f"The first warning or error in them is at {first.group(1)}:{first.group(2)}."
            if first
            else "They have no warnings or errors."
        )
        made = results.get("submit_report", "")
        report = f" {made.split('.')[0]}." if made.startswith("Report v") else ""
        return AIMessage(
            content=(
                f"**Demo model, no LLM.** I listed the new files ({len(files)}) and grouped their "
                f"warnings and errors. {found}{report} A real model would now hold its findings "
                "against them."
            )
        )


class DemoDecisionModel(BaseChatModel):
    """The demo's decision model (harness/decision.py): it looks for a few words that speak
    of a problem and calls a result without any of them "nothing relevant"."""

    model_name: str = "Demo model"

    @property
    def _llm_type(self) -> str:
        return "lumina-demo-decision"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        prompt = str(messages[-1].content)
        found = _RESULT.search(prompt)
        lines = found.group(2).splitlines() if found else []
        hits = [ln for ln in lines if _TROUBLE.search(ln)]
        answer = {
            "answer": "relevant" if hits or not found else "nothing",
            "reason": f"Demo: {len(hits)} of {len(lines)} lines have a word that speaks of a "
            "problem."
            if hits
            else f"Demo: none of the {len(lines)} lines has a word that speaks of a problem.",
            "noticed": "",
        }
        text = json.dumps(answer)
        tokens_in, tokens_out = max(1, len(prompt) // 4), max(1, len(text) // 4)
        cost = (PRICE_PER_1K_IN * tokens_in + PRICE_PER_1K_OUT * tokens_out) / 10_000
        message = AIMessage(
            content=text,
            usage_metadata={
                "input_tokens": tokens_in,
                "output_tokens": tokens_out,
                "total_tokens": tokens_in + tokens_out,
            },
            response_metadata={"lumina_cost": str(cost.quantize(Decimal("0.000001")))},
        )
        return ChatResult(generations=[ChatGeneration(message=message)])


TICKET_LINE = "/inputs/ticket.md:1"
_STOPPED = re.compile(r"\[LUMINA\] .+ stopped the search:")


def _between(m: BaseMessage) -> bool:
    """Did it come while the agent worked (harness/redirects.py)? Then it starts no turn."""
    return bool(re.match(r"turn-\d+-r-", m.id or "")) or m.id == HURRY


_FIRST = ("-start", "-request")  # the ids of the first messages, when more follow (runner.py)
_ASKS = " asks, with the start of this investigation:"  # prompt.request_message
_NO_REPORT = re.compile(r"\b(?:no|without|don['’]?t|do not|skip)\b[^.\n]{0,40}\breport\b", re.I)


def _request(messages: list[BaseMessage]) -> tuple[str, list[BaseMessage]] | None:
    """What the user asked for at the start, and the turn so far; nothing in a later turn."""
    at = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage) and not _between(m)))
    text = str(messages[at].content)
    if _ASKS not in text.split("\n", 1)[0]:
        return None
    return text.split(_ASKS, 1)[1].split("[LUMINA]", 1)[0].strip(), messages[at + 1 :]


def _report_after_all(messages: list[BaseMessage]) -> list[BaseMessage] | None:
    """Someone wants the report that nobody wanted before: the conversation as one turn, so that it
    goes on after what it has found."""
    last = next((m for m in reversed(messages) if isinstance(m, HumanMessage)), None)
    if last is None or prompt.WRITE_NOW not in str(last.content):
        return None
    out: list[BaseMessage] = []
    begun = False
    for m in messages:
        begun = begun or isinstance(m, AIMessage)
        if not begun or not isinstance(m, HumanMessage) or _between(m):
            out.append(m)
    return out


def _said(m: HumanMessage) -> str:
    """What the person wrote, without LUMINA's words around it."""
    return str(m.content).split("wrote:", 1)[-1].split("[LUMINA]", 1)[0].strip()


def _plan(turn: list[BaseMessage]) -> list[dict[str, str]]:
    """The plan as it is now, with what is done."""
    calls = demo_fta.pairs(turn)
    done = {name for name, _, _ in calls}
    plans = [a["todos"] for name, a, _ in calls if name == "write_todos"]
    plan = plans[-1] if plans else [{"content": text, "status": "pending"} for text in PLAN]
    return [{**t, "status": "completed"} if PLAN.get(t["content"]) in done else t for t in plan]


def _not_checked(turn: list[BaseMessage], stopped: HumanMessage) -> list[dict[str, Any]]:
    """The gaps that the stop left: what was still open in the plan."""
    left = [t["content"] for t in _plan(turn[: turn.index(stopped)]) if t["status"] != "completed"]
    return [
        {
            "missing": f"{text.rstrip('.')}.",
            "would_decide": "The demo model can't tell; a real one says what this could show.",
            "not_checked": True,
        }
        for text in left
        if not text.startswith(("Write", "Reply"))
    ]


# LUMINA's note on files that were added (prompt.new_files).
_NEW_FILE = re.compile(r"^- (/inputs/.+?) · [\d,]+ (?:lines|bytes)\b", re.M)
_FOR_GAP = re.compile(r'^Added by .* for this gap of the report: "(.*)":$', re.M)
_RESULT = re.compile(r"<(result-\w+)>\n(.*)\n</\1>", re.S)
_TROUBLE = re.compile(
    r"error|fail|exception|expired|crash|denied|time-?out|skipped|refused|ignition|wake|\bE/",
    re.I,
)


def _title(ticket: str) -> str:
    """The ticket's title, from the first message."""
    return next(
        (ln.lstrip("# ").strip() for ln in ticket.splitlines() if ln.startswith("# ")),
        "The reported problem",
    )


def _line_text(lines: str, loc: re.Match[str]) -> str:
    """The text of the cited line in a log_lines result (its lines are "  <line>: <text>")."""
    m = re.search(rf"^\s*{loc.group(2)}: (.*)$", lines, re.M)
    return m.group(1).strip() if m else ""


_LOCATED = re.compile(r"^1\. (graph:\S+) · (\S+) (\S+) in (.+?) · (\S+)$", re.M)


_CODE_LINES = re.compile(r"^code:(\S+):\n((?:  \d+: ?.*\n?)+)", re.M)


def _read_code(
    tools: list[str], done: set[str], results: dict[str, str], n: int
) -> AIMessage | None:
    """With the source code: what is around the function in the graph, the function itself, and
    who else uses its name in the same folder."""
    m = _LOCATED.search(results.get("graph_locate", ""))
    if m is None or "code_read" not in tools:
        return None
    ref = re.sub(r":L\d+$", "", m.group(1))
    if "code_read" not in done:
        return AIMessage(
            content="Demo model: reading the function that prints this line.",
            tool_calls=[
                _call("graph_neighbors", {"ref": ref, "direction": "both"}, n),
                _call("code_read", {"where": ref}, n),
            ],
        )
    lines = _CODE_LINES.search(results["code_read"])
    if lines and "code_search" in tools and "code_search" not in done:
        name = m.group(4).removesuffix("()").rsplit(".", 1)[-1]
        folder = lines.group(1).rpartition("/")[0]
        args = {"pattern": rf"\b{re.escape(name)}\s*\(", "folder": f"{folder}/" if folder else ""}
        return AIMessage(content="", tool_calls=[_call("code_search", args, n)])
    return None


def _code_involved(located: str, code: str = "") -> dict[str, Any] | None:
    m = _LOCATED.search(located)
    if not m:
        return None
    lines = _CODE_LINES.search(code)
    if lines:
        numbers = re.findall(r"^  (\d+):", lines.group(2), re.M)
        at = re.search(r":L(\d+)$", m.group(1))
        here = at.group(1) if at and at.group(1) in numbers else numbers[0]
        return {
            "items": [
                {
                    "ref": f"code:{lines.group(1)}:{here}",
                    "role": "can print the first error line",
                    "why": f"The code graph led from the line to {m.group(4)}. The demo model "
                    "shows the code; it doesn't judge it.",
                }
            ]
        }
    return {
        "items": [
            {
                "ref": m.group(1),
                "role": "can print the first error line",
                "why": f"graph_locate matched the line's fixed text to {m.group(3)} in "
                f"{m.group(4)} ({m.group(5)}). The demo model doesn't check which caller ran it.",
            }
        ]
    }


_GROUP = re.compile(
    r"(\d[\d,]*) × \[(\w)\] ([^\n]+)\n\s+first ([^(\n]+?) \((/inputs/[^()\s]+):(\d+)\)"
)


def _demo_report(groups: str, ticket: str, inventory: str = "") -> dict[str, Any]:
    """A report from the error groups alone: honest about being the demo."""
    found = _GROUP.findall(groups)[:4]
    if not found:
        return {}
    count, level, sig, when, path, line = found[0]
    ref = f"{path}:{line}"
    first_line = int(line)
    m = re.search(rf"^{re.escape(path)} · ([\d,]+) lines", inventory, re.M)
    last_line = min(first_line + 3, int(m.group(1).replace(",", ""))) if m else first_line
    title = ticket.split("\n", 1)[0].lstrip("# ").strip() or "the reported problem"
    if title.startswith("Start the investigation"):
        title = next(
            (ln.lstrip("# ").strip() for ln in ticket.splitlines() if ln.startswith("# ")),
            "the reported problem",
        )
    findings = [
        {
            "id": f"F{i}",
            "title": f"{c} × [{lv}] {sg.strip()[:120]}",
            "detail": f"This error group starts at {w.strip()} ({p}:{ln}). The demo model only "
            "counts it; it doesn't know whether it causes the problem.",
            "label": "hypothesis",
            "refs": [f"{p}:{ln}"],
        }
        for i, (c, lv, sg, w, p, ln) in enumerate(found, start=1)
    ]
    group = sig.strip()[:80]
    component = sig.split(":", 1)[0].strip()[:80] or "unknown"
    return {
        "summary": f"Demo report, made without an LLM, for: {title[:200].rstrip('.')}. The most "
        "frequent "
        f"error group ({group}) is a **Hypothesis** for the cause; nothing here "
        "is confirmed.",
        "use_case": {
            "problem": title[:2_000],
            "result": f"{count} lines of the error group '{group}'",
            "scope": f"The input logs (see /notes/findings.md); the first error line is {ref}.",
            "missing": "A log of a good run of the same scenario.",
            "steps": [],
        },
        "expected_actual": {
            "expected": "As described in the ticket (/inputs/ticket.md). The demo model doesn't "
            "read it.",
            "actual": f"The logs show {count} lines of the error group '{group}', the "
            f"first at {when.strip()}.",
            "refs": [ref],
        },
        "failure_point": {
            "component": component,
            "time": when.strip(),
            "description": "The first line of the most frequent error group. A real model would "
            "place the failure fence from the expected sequence of events.",
            "refs": [ref],
        },
        "root_cause": {
            "statement": f"The condition behind '{sig.strip()[:100]}' may cause the problem.",
            "label": "hypothesis",
            "evidence_for": [
                {"text": f"It is the most frequent error group ({count} lines).", "refs": [ref]}
            ],
            "evidence_against": [],
            "how_to_confirm": "Run the investigation with a model behind an LLM endpoint, or check "
            "whether this error also appears in a good run.",
        },
        "findings": findings,
        "timeline": [
            {
                "time": w.strip(),
                "component": sg.split(":", 1)[0].strip()[:80] or "-",
                "event": f"First '{sg.strip()[:100]}'",
                "refs": [f"{p}:{ln}"],
                "kind": "failure" if (p, ln) == (path, line) else "deviation",
            }
            for (c, lv, sg, w, p, ln) in sorted(found, key=lambda g: g[3])
        ],
        "sequences": [
            {
                "title": "The first error, without the steps before it",
                "participants": [component],
                "expected": [
                    {"from": component, "to": component, "text": "works as the ticket describes"}
                ],
                "observed": [
                    {
                        "from": component,
                        "to": component,
                        "text": group,
                        "failed": True,
                        "refs": [ref],
                    }
                ],
            }
        ],
        "expected_path": {
            "stages": [
                {
                    "id": "S1",
                    "component": component,
                    "function": "(not known: the demo model doesn't read the code)",
                    "status": "diverged",
                    "refs": [ref],
                    "note": "Demo model: the first line of the most frequent error group.",
                }
            ],
            "fence": {
                "first_divergent": "S1",
                "window_start": when.strip(),
                "summary": "Demo model: placed at the first line of the most frequent error group.",
            },
        },
        "component_map": [
            {
                "name": component,
                "role": "Writes the most frequent error group. The demo model doesn't know what "
                "the component does.",
                "refs": [ref],
            }
        ],
        "log_evidence": [
            {
                "ref": f"{path}:{max(1, first_line - 3)}-{last_line}",
                "why": "The lines around the first error of the most frequent group.",
            }
        ],
        "alternatives": [
            {
                "id": f"A{i}",
                "hypothesis": f"The condition behind '{sg.strip()[:100]}' causes the problem.",
                "label": "hypothesis",
                "evidence_for": [
                    {"text": f"The logs have {c} lines of this group.", "refs": [f"{p}:{ln}"]}
                ],
                "would_decide": "A log of a good run: does the group appear there too?",
            }
            for i, (c, lv, sg, w, p, ln) in enumerate(found[1:3], start=1)
        ],
        "next_steps": [
            {
                "action": "Run this investigation with a real model.",
                "owner": "LUMINA Admin",
                "priority": "P1",
                "validation": "The next report version names a model other than the demo.",
            }
        ],
        "verification": {
            "steps": [
                {
                    "step": f"Look for '{group}' in a log of a good run.",
                    "expected": "The group isn't there. If it is, it isn't the cause.",
                }
            ],
            "notes": "The demo model only counts error groups; it doesn't analyse anything.",
        },
        "gaps": [
            {
                "missing": "A good-run log of the same scenario.",
                "would_decide": "Whether these errors also occur when everything works.",
                "good_run": True,
            }
        ],
        "assumptions": ["Demo model: the most frequent error group is taken as the suspect."],
    }


def _last_sections(history: list[BaseMessage]) -> dict[str, Any]:
    """The latest content the demo gave each section, from its earlier tool calls."""
    sections: dict[str, Any] = {}
    for m in history:
        if isinstance(m, AIMessage):
            for c in m.tool_calls:
                if c["name"] == "report_fill_section":
                    sections[c["args"]["section"]] = c["args"]["content"]
    return sections


_CHANGE = re.compile(
    r"^- (Root cause|Leading cause|Finding (F\d+)[^\n]*?|Alternative (A\d+)[^\n]*?): (\w[\w ]*) -> "
    r"(\w[\w ]*?)(?: \(|$)",
    re.M,
)
_LABELS = {"Confirmed": "confirmed", "Hypothesis": "hypothesis", "Ruled out": "ruled_out"}


def _apply_review(human: str, sections: dict[str, Any]) -> dict[str, Any]:
    if "root_cause" not in sections:
        return {}
    who = human.split(" wrote:", 1)[0].strip() or "an engineer"
    version = re.search(r"Review of report (v\d+)", human)
    cite = f"engineer: {who}, review of report {version.group(1) if version else ''}".strip()
    out: dict[str, Any] = {}
    for m in _CHANGE.finditer(human):
        new = _LABELS.get(m.group(5).strip())
        if new is None:
            continue
        if m.group(1) in ("Root cause", "Leading cause"):
            rc = json.loads(json.dumps(sections["root_cause"]))
            rc["label"] = "confirmed" if new == "confirmed" else "hypothesis"
            rc["evidence_for" if new == "confirmed" else "evidence_against"].append(
                {"text": f"{who} reviewed it as {m.group(5).strip()}.", "refs": [cite]}
            )
            out["root_cause"] = rc
        elif m.group(2):
            items = json.loads(json.dumps(out.get("findings", sections.get("findings", []))))
            for f in items:
                if f["id"] == m.group(2):
                    f["label"] = new
                    f["detail"] += f" {who} reviewed it as {m.group(5).strip()}."
                    f["refs"].append(cite)
            out["findings"] = items
        elif m.group(3) and new != "confirmed":  # a confirmed one would be the root cause
            items = json.loads(json.dumps(out.get("alternatives", sections["alternatives"])))
            for alt in items:
                if alt["id"] == m.group(3):
                    alt["label"] = new
                    side = "evidence_against" if new == "ruled_out" else "evidence_for"
                    alt.setdefault(side, []).append(
                        {"text": f"{who} reviewed it as {m.group(5).strip()}.", "refs": [cite]}
                    )
            out["alternatives"] = items
    note = human.split("Review of report", 1)[-1].strip()[:500]
    assumptions = list(sections.get("assumptions", []))
    assumptions.append(f"Engineer review taken over as given: {note}")
    out["assumptions"] = assumptions
    return out
