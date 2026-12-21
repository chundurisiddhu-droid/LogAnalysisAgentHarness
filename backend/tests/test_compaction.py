"""Phase 6: context compaction (docs/09). The scripted model reports 1,000 input tokens on
every call, so a soft limit of 1,060 is reached as soon as a tool result comes back."""

import re

from agent_helpers import call, events, run_turns, start
from conftest import USER
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from sqlalchemy import update

from lumina.models import LlmModel

FINDING = "- Confirmed: HTTP 401 at /inputs/uploads/tcu_main.log:303, then a crash.\n"


def low_limits(db, soft: int = 1060, hard: int = 100_000) -> None:
    db.execute(update(LlmModel).values(soft_limit_tokens=soft, hard_limit_tokens=hard))
    db.commit()


def test_soft_limit_notes_then_compact(client, run_jobs, project, model, settings, db):
    low_limits(db)
    inv = start(client, run_jobs)

    def save_notes(messages):
        assert "will be compacted" in str(messages[-1].content)
        return AIMessage(
            content="",
            tool_calls=[
                call("write_file", {"file_path": "/notes/findings.md", "content": FINDING}),
                call("log_search", {"pattern": "401"}, 1),
            ],
        )

    def after(messages):
        assert isinstance(messages[0], SystemMessage) and len(messages) == 2
        context = str(messages[1].content)
        assert context.startswith("[LUMINA] Your context was compacted (#1, agent)")
        assert "Upload stops after the token expires." in context  # the ticket
        assert "#1 log_inventory()" in context  # the ledger
        # write_file and log_search run in parallel, so either may take #2.
        assert re.search(r'#[23] log_search\(pattern="401"\) → Error: compaction is due', context)
        assert "HTTP 401 token expired 0xdeadbeef" in context  # pinned, from the file
        assert "Next: check the token refresh." in context  # the hand-off
        assert "/history/compaction-1.md" in context
        return AIMessage(content="Done, turn 1.")

    model.script = [
        AIMessage(content="", tool_calls=[call("log_inventory")]),
        save_notes,
        AIMessage(
            content="",
            tool_calls=[call("compact_context", {"handoff": "Next: check the token refresh."}, 2)],
        ),
        after,
    ]
    run_turns(settings)
    evts = events(client, inv["id"])
    kinds = [e["kind"] for e in evts]
    assert kinds.count("compaction_due") == 1 and kinds.count("compaction") == 1
    done = next(e["data"] for e in evts if e["kind"] == "compaction")
    assert done["kind"] == "agent" and done["after"] > 0  # (the scripted usage is made up)
    assert done["calls_used"] == 2 and done["grace"] == 5
    root = settings.data_dir / "investigations" / inv["id"]
    assert "log_inventory" in (root / "history/compaction-1.md").read_text()

    # A new turn that starts over the soft limit compacts first, keeping the new message.
    text = "Please check the token refresh after the wake once more and update the report."

    def turn2(messages):
        assert len(messages) == 3, [type(m).__name__ for m in messages]
        context = str(messages[1].content)
        assert context.startswith("[LUMINA] Your context was compacted (#2, turn start)")
        assert "Done, turn 1." in context  # the last reply is the hand-off
        assert isinstance(messages[2], HumanMessage) and text in str(messages[2].content)
        assert text not in context
        return AIMessage(content="Done, turn 2.")

    model.script = [turn2]
    r = client.post(
        f"/api/v1/investigations/{inv['id']}/messages", json={"text": text}, headers=USER
    )
    assert r.status_code == 201, r.text
    run_turns(settings)
    got = client.get(f"/api/v1/investigations/{inv['id']}").json()
    assert [t["status"] for t in got["turns"]] == ["done", "done"]
    second = [e["data"] for e in events(client, inv["id"]) if e["kind"] == "compaction"][-1]
    assert second["number"] == 2 and second["kind"] == "turn start"


def test_hard_compaction_saves_notes_first(
    client, run_jobs, admin_headers, project, model, settings, db
):
    low_limits(db)
    r = client.put(
        "/api/v1/admin/harness",
        json={"large_output_tokens": 5000, "preview_tokens": 3000, "grace_calls": 1},
        headers=admin_headers,
    )
    assert r.status_code == 200
    inv = start(client, run_jobs)

    def notes_call(messages):
        assert "keep the notes" in str(messages[0].content)
        assert "log_inventory" in str(messages[1].content)
        return AIMessage(content=f"=== /notes/findings.md ===\n{FINDING}")

    def after(messages):
        context = str(messages[1].content)
        assert context.startswith("[LUMINA] Your context was compacted (#1, hard)")
        assert "Added by LUMINA before compaction #1" in context
        assert "HTTP 401 token expired 0xdeadbeef" in context
        return AIMessage(content="Done.")

    model.script = [
        AIMessage(content="", tool_calls=[call("log_inventory")]),
        AIMessage(content="", tool_calls=[call("log_search", {"pattern": "401"}, 1)]),
        notes_call,
        after,
    ]
    run_turns(settings)
    evts = events(client, inv["id"])
    done = next(e["data"] for e in evts if e["kind"] == "compaction")
    assert done["kind"] == "hard" and done["notes_added"] == ["/notes/findings.md"]
    agents = [e["data"]["agent"] for e in evts if e["kind"] == "model_call"]
    assert "compaction" in agents
    root = settings.data_dir / "investigations" / inv["id"]
    assert FINDING.strip() in (root / "notes/findings.md").read_text()


def test_no_compaction_under_the_limit(client, run_jobs, project, model, settings):
    inv = start(client, run_jobs)
    model.script = [
        AIMessage(content="", tool_calls=[call("log_inventory")]),
        AIMessage(content="Done."),
    ]
    run_turns(settings)
    kinds = [e["kind"] for e in events(client, inv["id"])]
    assert "compaction" not in kinds and "compaction_due" not in kinds
    assert "compact_context" in model.tool_names
