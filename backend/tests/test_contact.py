"""Whom people ask about LUMINA (F-60): LUMINA Admins enter it, everyone reads it."""

import pytest
from conftest import USER, add_person
from sqlalchemy import select

from lumina.models import AuditEvent
from lumina.services import contact

READ, WRITE = "/api/v1/contact", "/api/v1/admin/contact"
KIM = {"name": "Kim Tanaka", "about": "Access", "email": "kim@example.com", "phone": "1234"}


def test_what_an_admin_enters_is_what_everyone_reads(client, admin_headers, db):
    assert client.get(READ, headers=USER).json() == {"people": [], "text": ""}

    body = {
        "people": [{**KIM, "name": "  Kim   Tanaka "}, {"name": "Robin"}, {"name": " "}],
        "text": "\nRoom 12\nMondays\n",
    }
    r = client.put(WRITE, json=body, headers=admin_headers)
    assert r.status_code == 200, r.text
    said = client.get(READ, headers=USER).json()
    assert said == r.json()
    # An empty row is left out, spaces around a name too; the lines of the text stay.
    assert said["people"] == [KIM, {"name": "Robin", "about": "", "email": "", "phone": ""}]
    assert said["text"] == "Room 12\nMondays"

    # Saving the same again is no change.
    client.put(WRITE, json=said, headers=admin_headers)
    rows = db.scalars(select(AuditEvent).where(AuditEvent.action == "contact.update")).all()
    assert len(rows) == 1
    assert rows[0].before == {"people": [], "text": ""}
    assert rows[0].after["people"][0] == KIM

    client.put(WRITE, json={"people": [], "text": ""}, headers=admin_headers)
    assert client.get(READ, headers=USER).json() == {"people": [], "text": ""}


@pytest.mark.parametrize(
    ("people", "why"),
    [
        ([{"about": "Access"}], "needs a name"),
        ([{**KIM, "email": "kim"}], "doesn't look right"),
        ([{**KIM, "email": "kim@example.com, a@example.com"}], "doesn't look right"),
        ([KIM] * (contact.MAX_PEOPLE + 1), "At most"),
    ],
)
def test_what_cannot_be_right_is_refused(client, admin_headers, people, why):
    r = client.put(WRITE, json={"people": people}, headers=admin_headers)
    assert r.status_code == 422 and why in r.json()["detail"], r.text
    assert client.get(READ, headers=USER).json()["people"] == []


def test_only_lumina_admins_change_it(client, admin_headers):
    assert client.put(WRITE, json={"people": [KIM]}, headers=USER).status_code == 401
    project = client.post(
        "/api/v1/admin/projects",
        json={"key": "TOY", "name": "Toy", "tracker_type": "jira"},
        headers=admin_headers,
    ).json()
    robin = add_person(client, admin_headers, "Robin", "robin", (project, "project_admin"))
    r = client.put(WRITE, json={"people": [KIM]}, headers=robin["headers"])
    assert r.status_code in (401, 403), r.text
    assert client.get(READ, headers=robin["headers"]).json()["people"] == []
