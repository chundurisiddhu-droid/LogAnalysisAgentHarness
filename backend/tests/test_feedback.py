"""Was the root cause right? When LUMINA asks, what people answer, and who sees the results."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from conftest import USER, add_person
from sqlalchemy import func, select, update
from test_identity import act_as, person  # noqa: F401  (fixtures)

from lumina.models import (
    FeedbackAnswer,
    FeedbackQuestion,
    Investigation,
    Project,
    Report,
    Turn,
)

BEN = {"X-Lumina-User": "Ben"}
ASK = "/api/v1/feedback/question"
RESULTS = "/api/v1/feedback/results"


@pytest.fixture
def made(db, project):
    """Makes investigations with a report, without running the agent."""

    def make(days: float = 5, by: str = "Test User", reports: int = 1, **values) -> str:
        report = {
            "label": "hypothesis",
            "root_cause": "The timer is not restarted.",
            "model_name": "Model A",
            "report_days": days,
            **values,
        }
        now = datetime.now(UTC)
        inv = Investigation(
            project_id=values.get("project_id", uuid.UUID(project["id"])),
            ticket_key=values.get("ticket", "SUZ-1"),
            title="Upload stops",
            description="Upload stops",
            agent=values.get("agent", "rca"),
            model_name=report["model_name"],
            status=values.get("status", "completed"),
            started_by=by,
            started_by_id=values.get("by_id"),
            created_at=now - timedelta(days=days),
            test_run=values.get("test_run", False),
        )
        db.add(inv)
        db.flush()
        for version in range(1, reports + 1):
            turn = Turn(
                investigation_id=inv.id,
                number=version,
                kind="start",
                status="done",
                requested_by=by,
                model_name=report["model_name"],
                config_versions={"global": 3, "project": 5},
            )
            db.add(turn)
            db.flush()
            db.add(
                Report(
                    investigation_id=inv.id,
                    version=version,
                    turn_id=turn.id,
                    turn_number=version,
                    requested_by=by,
                    agent=inv.agent,
                    model_name=report["model_name"],
                    template_id="rca",
                    template_version="1",
                    content={},
                    excerpts={},
                    root_cause_label=report["label"],
                    root_cause=f"{report['root_cause']} (v{version})",
                    summary="",
                    html_path=f"reports/v{version}.html",
                    graph_label="Graph v2",
                    created_at=now - timedelta(days=report["report_days"]),
                )
            )
        if reports:
            inv.report_version = reports
            inv.root_cause_label = report["label"]
        db.commit()
        return str(inv.id)

    return make


def ask(client, headers=USER) -> str | None:
    """The investigation that LUMINA asks about."""
    r = client.get(ASK, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["investigation_id"] if r.json() else None


def reply(client, inv: str, said: str, headers=USER):
    return client.post(
        f"/api/v1/investigations/{inv}/feedback/question", json={"reply": said}, headers=headers
    )


def answer(client, inv: str, verdict: str, comment: str = "", headers=USER, version: int = 1):
    return client.put(
        f"/api/v1/investigations/{inv}/feedback",
        json={"version": version, "verdict": verdict, "comment": comment},
        headers=headers,
    )


def pass_days(db, days: float) -> None:
    """Everything about the questions happened this much longer ago."""
    gone = timedelta(days=days)
    db.execute(
        update(FeedbackQuestion).values(
            asked_at=FeedbackQuestion.asked_at - gone,
            replied_at=FeedbackQuestion.replied_at - gone,
        )
    )
    db.commit()


# --- When LUMINA asks -----------------------------------------------------------------------------


def test_it_asks_about_the_last_investigation_with_a_report_of_three_days(client, made, db):
    made(days=20)
    last = made(days=4, reports=2)
    made(days=2)  # too new
    made(days=3.5, report_days=1)  # its report is
    made(days=3.5, reports=0)  # there is no report
    made(days=3.5, status="running")  # someone is still at it
    made(days=3.5, test_run=True)
    made(days=3.5, by="Ben Someone")
    r = client.get(ASK, headers={"X-Lumina-User": "test%20USER"}).json()
    assert r["investigation_id"] == last and r["version"] == 2
    assert r["root_cause"] == "The timer is not restarted. (v2)" and r["label"] == "hypothesis"
    assert ask(client, BEN) is None
    assert client.get(ASK).status_code == 401
    # Looking doesn't count as asking.
    assert db.scalar(select(func.count()).select_from(FeedbackQuestion)) == 0


def test_it_asks_nobody_about_a_deleted_project(client, made, db):
    made()
    db.execute(update(Project).values(deleted_at=func.now()))
    db.commit()
    assert ask(client) is None


def test_once_a_day_and_never_again_after_skip(client, made, db):
    made(days=30)
    inv = made(days=5)
    assert reply(client, inv, "shown").status_code == 204
    assert ask(client) is None  # shown a moment ago
    assert reply(client, inv, "skip").status_code == 204
    pass_days(db, 400)
    # And not about the ones before either: that would be nagging.
    assert ask(client) is None
    newer = made(days=4)
    assert ask(client) == newer
    # Another tab that still shows the skipped one changes nothing.
    assert reply(client, inv, "shown").status_code == 204
    assert ask(client) == newer


def test_dont_know_yet_asks_again_after_a_week_and_at_most_twice(client, made, db):
    inv = made()
    for _ in range(2):
        reply(client, inv, "shown")
        reply(client, inv, "later")
        pass_days(db, 6)
        assert ask(client) is None
        pass_days(db, 1.1)
        assert ask(client) == inv
    reply(client, inv, "shown")
    reply(client, inv, "later")
    pass_days(db, 100)
    assert ask(client) is None


def test_who_closes_the_page_is_asked_again_the_next_day_three_times_in_all(client, made, db):
    inv = made()
    for _ in range(3):
        assert ask(client) == inv
        reply(client, inv, "shown")
        pass_days(db, 1.1)
    assert ask(client) is None


def test_an_answer_of_anyone_is_enough(client, made):
    inv = made()
    assert answer(client, inv, "right", headers=BEN).status_code == 200
    assert ask(client) is None


def test_only_the_starter_puts_it_off(client, made, db):
    inv = made()
    for said in ("shown", "later", "skip"):
        r = reply(client, inv, said, BEN)
        assert r.status_code == 403 and "Test User" in r.json()["detail"]
    assert ask(client) == inv


def test_with_company_accounts_people_are_asked_and_not_names(client, made, act_as, person):  # noqa: F811
    ana, other = person("Ana", "a"), person("Ana", "b")
    inv = made(by="Ana", by_id=ana.person_id)
    made(days=4, by="Ana")  # typed by nobody knows whom
    act_as(other)
    assert ask(client) is None
    assert answer(client, inv, "wrong", "Not the timer.").status_code == 200
    act_as(ana)
    r = client.get(f"/api/v1/investigations/{inv}/feedback")
    assert r.json() == []  # the answer is the other Ana's
    act_as(None)
    assert client.get(ASK).status_code == 401


# --- Answers --------------------------------------------------------------------------------------


def test_everyone_sees_and_changes_only_their_own_answer(client, made, db):
    inv = made(reports=2)
    url = f"/api/v1/investigations/{inv}/feedback"
    r = answer(client, inv, "wrong", "  It was the server.  ", version=2)
    assert r.json()["comment"] == "It was the server." and r.json()["version"] == 2
    answer(client, inv, "partly", "Half of it.", BEN, version=2)
    assert [a["verdict"] for a in client.get(url, headers=USER).json()] == ["wrong"]
    assert [a["verdict"] for a in client.get(url, headers=BEN).json()] == ["partly"]
    assert client.get(url).status_code == 401
    # Another answer for the same version takes the place of the first. "Right" needs no text.
    answer(client, inv, "right", "It was the server.", version=2)
    answer(client, inv, "wrong", "v1 was wrong", version=1)
    mine = client.get(url, headers=USER).json()
    assert [(a["version"], a["verdict"], a["comment"]) for a in mine] == [
        (1, "wrong", "v1 was wrong"),
        (2, "right", ""),
    ]
    assert db.scalar(select(func.count()).select_from(FeedbackAnswer)) == 3


def test_answers_that_make_no_sense_are_refused(client, made):
    inv, test_run = made(), made(test_run=True)
    assert answer(client, inv, "maybe").status_code == 422
    assert answer(client, inv, "wrong", "x" * 5001).status_code == 422
    assert answer(client, inv, "right", version=2).status_code == 404
    assert answer(client, test_run, "right").status_code == 422
    assert answer(client, inv, "right", headers={}).status_code == 401
    assert reply(client, inv, "never").status_code == 422


def test_deleting_the_investigation_deletes_its_feedback(client, made, db):
    inv = made()
    reply(client, inv, "shown")
    answer(client, inv, "right")
    gone = client.delete(f"/api/v1/investigations/{inv}?mode=all", headers=USER)
    assert gone.status_code == 200, gone.text
    for table in (FeedbackAnswer, FeedbackQuestion):
        assert db.scalar(select(func.count()).select_from(table)) == 0


# --- Results --------------------------------------------------------------------------------------


def numbers(client, headers, scope: str = "all", **params) -> dict:
    r = client.get(f"{RESULTS}/{scope}", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["results"]


def split(results: dict, by: str) -> dict:
    return {g["value"]: (g["right"], g["partly"], g["wrong"]) for g in results["by"][by]}


def test_the_numbers(client, made, admin_headers):
    right = made(days=10, label="confirmed", model_name="Model B")
    wrong = made(days=40, reports=2)
    half = made(days=5, label="confirmed", agent="rca_fta")
    skipped, later, closed = made(), made(), made()
    made()
    made(reports=0)
    answer(client, right, "right")
    answer(client, half, "partly", "And the server.")
    # The last answer counts, whoever gave it.
    answer(client, wrong, "right", version=2)
    answer(client, wrong, "wrong", "The server.", BEN)
    for inv, said in ((skipped, "skip"), (later, "later"), (closed, "shown")):
        reply(client, inv, "shown")
        reply(client, inv, said)

    r = numbers(client, admin_headers)
    assert (r["reports"], r["right"], r["partly"], r["wrong"]) == (7, 1, 1, 1)
    assert (r["skipped"], r["later"], r["no_reply"], r["not_asked"]) == (1, 1, 1, 1)
    assert split(r, "project") == {"SUZ": (1, 1, 1)}
    assert split(r, "model") == {"Model A": (0, 1, 1), "Model B": (1, 0, 0)}
    assert list(split(r, "label").items()) == [("confirmed", (1, 1, 0)), ("hypothesis", (0, 0, 1))]
    assert split(r, "agent") == {"rca": (1, 0, 1), "rca_fta": (0, 1, 0)}
    assert sum(m["right"] + m["partly"] + m["wrong"] for m in r["months"]) == 3

    recent = numbers(client, admin_headers, days=30)
    assert (recent["reports"], recent["wrong"]) == (6, 0)
    assert "percent" not in str(r)


def test_of_several_runs_it_asks_about_the_one_people_use(client, made, admin_headers, db):
    first, second = made(ticket="SUZ-7"), made(ticket="SUZ-7", days=4, model_name="Model B")
    for run, number, stands in ((first, 1, True), (second, 2, False)):
        inv = db.get(Investigation, uuid.UUID(run))
        inv.run_group_id, inv.run_number, inv.run_stands = uuid.UUID(first), number, stands
    db.commit()
    assert client.get(ASK, headers=USER).json()["investigation_id"] == first

    # The other run has the button in its report, and counts once someone has used it.
    numbers = client.get(f"{RESULTS}/all", headers=admin_headers).json()["results"]
    assert (numbers["reports"], numbers["not_asked"]) == (1, 1)
    body = {"version": 1, "verdict": "right", "comment": "", "place": "report"}
    address = f"/api/v1/investigations/{second}/feedback"
    assert client.put(address, json=body, headers=BEN).status_code == 200
    numbers = client.get(f"{RESULTS}/all", headers=admin_headers).json()["results"]
    assert (numbers["reports"], numbers["right"], numbers["not_asked"]) == (2, 1, 1)
    assert [m["name"] for m in numbers["by"]["model"]] == ["Model B"]


def test_the_chart_shows_the_last_six_months_with_the_empty_ones(client, made, admin_headers, db):
    assert numbers(client, admin_headers)["months"] == []
    for made_at in ("2026-01-31", "2026-08-01", "2026-06-15", "2025-12-20"):
        inv = made()
        db.execute(
            update(Report)
            .where(Report.investigation_id == uuid.UUID(inv))
            .values(created_at=datetime.fromisoformat(f"{made_at}T12:00:00+00:00"))
        )
        db.commit()
        answer(client, inv, "right")
    r = numbers(client, admin_headers)
    assert [m["value"][-2:] for m in r["months"]] == ["03", "04", "05", "06", "07", "08"]
    assert [m["right"] for m in r["months"]] == [0, 0, 0, 1, 0, 1]
    assert r["months_before"] is True


def test_the_list_and_one_of_them(client, made, admin_headers):
    first = made(reports=2)
    answer(client, first, "wrong", "The server.", BEN)
    second = made(label="confirmed", model_name="Model B")
    answer(client, second, "partly", "Half.")
    third = made()
    answer(client, third, "right")

    def listed(**params) -> list[str]:
        r = client.get(f"{RESULTS}/all/answers", params=params, headers=admin_headers)
        assert r.status_code == 200, r.text
        return [x["investigation_id"] for x in r.json()]

    assert listed(verdict=["wrong", "partly"]) == [second, first]
    assert listed(verdict=["wrong", "partly", "right"], limit=1, offset=1) == [second]
    assert listed(verdict=["partly", "right"], by="label", value="hypothesis") == [third]
    assert listed(verdict=["partly"], by="model", value="Model B") == [second]
    assert listed(verdict=["partly"], by="project", value="XYZ") == []
    assert client.get(f"{RESULTS}/all/answers", headers=admin_headers).status_code == 422

    answer(client, first, "partly", "Also the client.", version=2)
    one = client.get(f"{RESULTS}/all/answers/{first}", headers=admin_headers).json()
    assert one["verdict"] == "partly" and one["version"] == 2 and one["answered_by"] == "Test User"
    assert one["root_cause"] == "The timer is not restarted. (v2)"
    assert [(a["answered_by"], a["version"], a["verdict"]) for a in one["answers"]] == [
        ("Test User", 2, "partly"),
        ("Ben", 1, "wrong"),
    ]
    assert one["setup"] == {"global": 3, "project": 5} and one["graph_label"] == "Graph v2"
    nobody = client.get(f"{RESULTS}/all/answers/{made()}", headers=admin_headers)
    assert nobody.status_code == 404


def test_admins_see_the_results_and_project_admins_only_their_own(
    client, made, admin_headers, project, db
):
    other = Project(key="GWY", name="Gateway", tracker_type="rtc", created_by="x")
    db.add(other)
    db.commit()
    mine, theirs = made(), made(project_id=other.id)
    answer(client, mine, "right")
    answer(client, theirs, "wrong", "The server.")
    everyone = numbers(client, admin_headers)
    assert (everyone["right"], everyone["wrong"]) == (1, 1)
    assert numbers(client, admin_headers, "GWY")["wrong"] == 1

    pia = add_person(client, admin_headers, "Pia", "pia", (project, "project_admin"))["headers"]
    gus = add_person(client, admin_headers, "Gus", "gus", (project, "graph_manager"))["headers"]
    own = numbers(client, pia, "suz")
    assert (own["right"], own["wrong"]) == (1, 0) and list(split(own, "project")) == ["SUZ"]
    assert client.get(f"{RESULTS}/SUZ/answers/{mine}", headers=pia).status_code == 200
    # Another project's investigation isn't in there, whatever the address says.
    assert client.get(f"{RESULTS}/SUZ/answers/{theirs}", headers=pia).status_code == 404

    for headers, scope in ((pia, "GWY"), (gus, "SUZ"), (USER, "SUZ")):
        page = client.get(f"{RESULTS}/{scope}", headers=headers).json()
        assert page["results"] is None and page["access"] is None
    for headers, scope, status in (
        (pia, "all", 403),
        (gus, "all", 403),
        (USER, "all", 401),
        (pia, "GWY", 403),
        (gus, "SUZ", 403),
        (USER, "SUZ", 401),
    ):
        url = f"{RESULTS}/{scope}/answers"
        for path in (f"{url}?verdict=wrong", f"{url}/{theirs}"):
            assert client.get(path, headers=headers).status_code == status, (path, headers)
    for headers in (pia, gus, USER):
        assert client.get(f"{RESULTS}/all", headers=headers).status_code in (401, 403)
