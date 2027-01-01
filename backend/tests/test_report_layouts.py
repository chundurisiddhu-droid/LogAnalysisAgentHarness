"""Report templates (docs/19): the check on upload, escaping, the admin page's routes, and
which layout a new report gets. The template in tests/data is made up."""

import copy
from pathlib import Path

import pytest
from agent_helpers import events, run_turns, start
from conftest import USER
from sqlalchemy import update
from test_reports import fill_and_submit, sections

from lumina.models import ReportLayout
from lumina.reports import checks, layout, render, sample, source, template

GOOD = (Path(__file__).parent / "data" / "report-template.html").read_text()
API = "/api/v1/admin/report-layouts"
SMALL = "<html><head></head><body>{{ root_cause.statement | inline }}</body></html>"


def in_body(text: str) -> str:
    return SMALL.replace("</body>", f"{text}</body>")


def upload(client, headers, html: str = GOOD, name: str = "house.html"):
    return client.post(API, params={"name": name}, content=html.encode(), headers=headers)


# -- the made-up reports -------------------------------------------------------------------
@pytest.mark.parametrize("agent", ["rca", "rca_fta", "fta"])
@pytest.mark.parametrize("small", [False, True])
def test_the_made_up_reports_follow_the_rules_of_real_ones(agent, small):
    content, excerpts, meta = sample.report(agent, small)
    tpl = template.for_agent(meta.agent, failure=agent != "fta")
    assert meta.agent == ("rca" if agent == "rca" else "flow") and meta.template_id == tpl.id
    for s in tpl.sections:
        if s.id not in content:
            assert not s.required, s.id
            continue
        given = content[s.id]
        if s.id == source.GAP:  # LUMINA adds the label
            given = [{k: v for k, v in g.items() if k != "label"} for g in given]
        value, problems = s.validate(given)
        assert not problems and value == given
        assert not checks.language_problems(s.id, value)
    assert set(checks.walk_refs(content)) <= set(excerpts)
    assert ("fault_tree" in content) == (agent != "rca")
    assert bool(meta.inputs) == (agent != "fta")
    own = render.render(content, excerpts, meta)
    assert "<script" not in own and "http://" not in own.replace("http://www.w3.org", "")


# -- the check ---------------------------------------------------------------------------------
def test_a_good_template_passes():
    found = layout.check(GOOD)
    assert found.ok and not found.warnings, (found.errors, found.warnings)
    assert found.scripts and not found.leaves_out
    small = layout.check(SMALL)
    assert small.ok and not small.scripts
    assert small.shows == ["Root cause"] and "Timeline" in small.leaves_out


@pytest.mark.parametrize(
    ("html", "problem"),
    [
        (in_body("{{ nope }}"), "Unknown names: nope"),
        (in_body("{% for t in timeline %}"), "line 1:"),
        (in_body("{{ root_cause.nope }}"), "nope"),
        (in_body("{{ summary | safe }}"), "safe"),
        (in_body("{% autoescape false %}{{ summary }}{% endautoescape %}"), "autoescape"),
        (in_body("<script>var a = '{{ summary }}';</script>"), "| tojson }}, without quotes"),
        (in_body("{{ report.__class__.__mro__ }}"), "unsafe"),
        ("<html><head></head><body>No fields</body></html>", "has no LUMINA fields"),
        ("<p>{{ summary }}</p>", "whole HTML page"),
        (in_body('<script src="https://cdn.example/m.js"></script>'), "from the internet"),
        (in_body('<img src="logo.png">'), "isn't part of the file"),
        (in_body("<style>@import '//cdn.example/a.css';</style>"), "from the internet"),
        (
            in_body('<script type="module">import m from "https://cdn.example/m.mjs"</script>'),
            "from the internet",
        ),
    ],
)
def test_the_check_says_what_is_wrong(html, problem):
    found = layout.check(html)
    assert not found.ok
    assert any(problem in e for e in found.errors), found.errors


def test_the_check_warns_about_what_was_left_in_the_file():
    found = layout.check(in_body('<p>[Component name]</p><a href="#gone">x</a>'))
    assert found.ok
    assert any("[Component name]" in w for w in found.warnings)
    assert any("#gone" in w for w in found.warnings)


def test_text_from_a_log_never_becomes_html():
    evil = "</script><script>alert(1)</script><img src=x onerror=alert(2)>"
    content, excerpts, meta = sample.report("rca_fta")
    content = copy.deepcopy(content)
    content["summary"] = content["root_cause"]["statement"] = f"{evil} and more text"
    content["use_case"]["result"] = content["timeline"][0]["event"] = evil
    content["sequences"][0]["title"] = content["sequences"][0]["steps"][0]["text"] = evil
    content["fault_tree"]["tree"]["events"]["E3"]["title"] = evil
    excerpts = {
        k: {**v, "lines": [evil]} if v["kind"] == "lines" else v for k, v in excerpts.items()
    }
    meta.title = evil
    page = layout.make(GOOD, True, content, excerpts, meta)
    assert "<script>alert" not in page and "<img" not in page
    assert page.count("<script") == GOOD.count("<script")
    # Every place it is shown has it as text, or as a string with escapes inside a script.
    assert "&lt;script&gt;alert(1)" in page and "\\u003cscript\\u003ealert(1)" in page


def test_the_page_itself_says_that_it_loads_nothing():
    report = sample.report("rca")
    page = layout.make(SMALL, False, *report)
    assert "default-src 'none'" in page and "script-src" not in page
    assert "script-src 'unsafe-inline'" in layout.make(GOOD, True, *report)


# -- LUMINA Admin -------------------------------------------------------------------------------
def test_upload_preview_make_live_and_go_back(client, admin_headers):
    assert client.get(API, headers=USER).status_code == 401
    assert upload(client, USER).status_code == 401
    assert client.get(API, headers=admin_headers).json() == {
        "live": {"rca": None, "rca_fta": None, "fta": None},
        "layouts": [],
    }
    r = upload(client, admin_headers, in_body("{{ nope }}")).json()
    assert r["layout"] is None and "nope" in r["errors"][0]
    r = upload(client, admin_headers, name="C:\\files\\house\n.html").json()
    assert r["errors"] == [] and r["layout"]["number"] == 1
    assert r["layout"]["filename"] == "house .html"
    assert r["layout"]["scripts"] and r["layout"]["live_for"] == []
    assert upload(client, admin_headers).status_code == 409  # the same file
    assert upload(client, admin_headers, "").status_code == 422
    assert client.post(
        API, params={"name": "x"}, content=b"\xff\xfe\x00", headers=admin_headers
    ).status_code in (409, 422)

    def preview(**params):
        got = client.get(f"{API}/preview", params=params, headers=admin_headers)
        assert got.status_code == 200, got.text
        return got.json()

    assert "House style" in preview(number=1, agent="rca", small=True)["html"]
    own = preview(agent="rca_fta")
    assert "House style" not in own["html"] and not own["scripts"]

    def live(agent, number):
        return client.put(
            f"{API}/live", json={"agent": agent, "number": number}, headers=admin_headers
        )

    assert live("rca", 7).status_code == 404
    page = live("rca", 1).json()
    assert page["live"] == {"rca": 1, "rca_fta": None, "fta": None}
    assert page["layouts"][0]["live_for"] == ["rca"]
    r = client.delete(f"{API}/1", headers=admin_headers)
    assert r.status_code == 409
    assert "is live for reports of the older agent RCA" in r.json()["detail"]
    file = client.get(f"{API}/1/file", headers=admin_headers)
    assert file.text == GOOD and "attachment" in file.headers["content-disposition"]
    assert live("rca", None).json()["live"]["rca"] is None
    assert client.delete(f"{API}/1", headers=admin_headers).json()["layouts"] == []

    log = client.get("/api/v1/admin/audit", headers=admin_headers).json()["events"]
    mine = [e for e in log if e["action"].startswith("report_layout.")]
    assert [e["action"].split(".")[1] for e in reversed(mine)] == [
        "upload",
        "live",
        "live",
        "delete",
    ]
    assert "House style" not in str(mine)  # the file itself isn't in the audit log


def test_the_guide_shows_a_made_up_report_in_the_live_template(client, admin_headers, db):
    def example():
        r = client.get("/api/v1/report-example", headers=USER)
        assert r.status_code == 200, r.text
        return r.json()

    own = example()
    assert not own["custom"] and not own["scripts"] and "DEMO-482" in own["html"]
    marked = GOOD.replace("<h1", '<h1 data-guide="The ticket."', 1)
    assert upload(client, admin_headers, marked).json()["errors"] == []
    assert example() == own  # not before it is live
    live = {"agent": "rca_fta", "number": 1}
    assert client.put(f"{API}/live", json=live, headers=admin_headers).status_code == 200
    page = example()
    assert page["custom"] and page["scripts"]
    assert "House style" in page["html"] and 'data-guide="The ticket."' in page["html"]
    # One that LUMINA can't fill any more never costs the guide.
    db.execute(update(ReportLayout).values(html=in_body("{{ nope.nope }}")))
    db.commit()
    assert example() == own


def test_a_template_from_before_fta_still_works_for_the_others(client, admin_headers):
    """It may use the failure point without asking whether there is one: FTA has none."""
    old = in_body("{{ failure_point.component }}")
    found = layout.check(old)
    assert found.ok and list(found.fails) == ["fta"]
    assert any("can't show reports without logs" in w for w in found.warnings)
    r = upload(client, admin_headers, old).json()
    assert r["errors"] == [] and "can't show reports without" in r["layout"]["warnings"][0]

    def live(agent):
        return client.put(f"{API}/live", json={"agent": agent, "number": 1}, headers=admin_headers)

    assert live("rca").status_code == 200 and live("rca_fta").status_code == 200
    r = live("fta")
    assert r.status_code == 409 and "can't show reports without logs" in r.json()["detail"]
    r = client.get(f"{API}/preview", params={"number": 1, "agent": "fta"}, headers=admin_headers)
    assert r.status_code == 409 and "can't show reports without logs" in r.json()["detail"]
    r = client.get(f"{API}/preview", params={"agent": "fta"}, headers=admin_headers).json()
    assert "Leading cause" in r["html"] and "No log files were given" in r["html"]


# -- reports --------------------------------------------------------------------------------------
def test_new_reports_get_the_live_template(
    client, admin_headers, project, model, run_jobs, settings
):
    upload(client, admin_headers)
    client.put(f"{API}/live", json={"agent": "rca", "number": 1}, headers=admin_headers)
    inv = start(client, run_jobs)
    model.script = fill_and_submit(sections())
    run_turns(settings)
    base = f"/api/v1/investigations/{inv['id']}/reports"
    report = client.get(f"{base}/1").json()
    assert report["layout_label"] == "template 1 (house.html)" and report["scripts"] is True
    page = client.get(f"{base}/1/html", headers=USER)
    assert "House style" in page.text and "UPLINK" in page.text
    policy = page.headers["content-security-policy"]
    assert "sandbox allow-scripts" in policy and "allow-same-origin" not in policy
    assert client.get(API, headers=admin_headers).json()["layouts"][0]["reports"] == 1

    # Back to LUMINA's own layout: the next version has it, v1 stays as it was made.
    client.put(f"{API}/live", json={"agent": "rca", "number": None}, headers=admin_headers)
    client.delete(f"{API}/1", headers=admin_headers)
    model.script = fill_and_submit({"summary": "The upload stops: the token is never renewed."})
    r = client.post(
        f"/api/v1/investigations/{inv['id']}/messages", json={"text": "Again"}, headers=USER
    )
    assert r.status_code == 201, r.text
    run_turns(settings)
    second = client.get(f"{base}/2").json()
    assert second["layout_label"] == "" and second["scripts"] is False
    own = client.get(f"{base}/2/html", headers=USER)
    assert "House style" not in own.text
    assert "allow-scripts" not in own.headers["content-security-policy"]
    assert "script-src" not in own.headers["content-security-policy"]
    assert client.get(f"{base}/1").json()["layout_label"] == "template 1 (house.html)"
    assert "House style" in client.get(f"{base}/1/html", headers=USER).text


def test_a_template_that_fails_never_costs_the_report(
    client, admin_headers, project, model, run_jobs, settings, db
):
    upload(client, admin_headers)
    client.put(f"{API}/live", json={"agent": "rca", "number": 1}, headers=admin_headers)
    # As after an upgrade that no longer has a name the template uses.
    db.execute(update(ReportLayout).values(html=in_body("{{ gone_in_this_release }}")))
    db.commit()
    inv = start(client, run_jobs)
    model.script = fill_and_submit(sections())
    run_turns(settings)
    base = f"/api/v1/investigations/{inv['id']}/reports"
    report = client.get(f"{base}/1").json()
    assert report["layout_label"] == "" and report["scripts"] is False
    assert "Token.check throws" in client.get(f"{base}/1/html", headers=USER).text
    said = [e["data"]["text"] for e in events(client, inv["id"]) if e["kind"] == "status"]
    assert any("template 1 (house.html) failed" in s for s in said)
    # It can't be made live again by mistake.
    client.put(f"{API}/live", json={"agent": "rca", "number": None}, headers=admin_headers)
    r = client.put(f"{API}/live", json={"agent": "rca", "number": 1}, headers=admin_headers)
    assert r.status_code == 409 and "doesn't work with this release" in r.json()["detail"]
