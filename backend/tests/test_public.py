from lumina.identity import clean_name
from lumina.main import create_app


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["database"] == "ok"


def test_me_echoes_the_typed_name(client):
    assert client.get("/api/v1/me").json() == {"name": None}
    # Names are URL-encoded so that any language works in an HTTP header.
    r = client.get("/api/v1/me", headers={"X-Lumina-User": "J%C3%BCrgen%20M%C3%BCller"})
    assert r.json() == {"name": "Jürgen Müller"}


def test_clean_name():
    assert clean_name("  Siddhu   C ") == "Siddhu C"
    assert clean_name("") is None
    assert clean_name("   ") is None
    assert clean_name("x" * 81) is None
    assert clean_name("bad%00name") is None


def test_web_app_is_served_with_a_fallback(settings, tmp_path):
    from fastapi.testclient import TestClient

    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><title>LUMINA</title>")
    (web / "assets" / "app.js").write_text("console.log(1)")
    (web / "assets" / "picture.webp").write_bytes(b"RIFF")
    (web / "favicon.svg").write_text("<svg/>")
    settings.web_dir = web
    with TestClient(create_app(settings)) as c:
        assert "LUMINA" in c.get("/").text
        assert "LUMINA" in c.get("/admin/projects").text  # client-side route
        assert c.get("/assets/app.js").text == "console.log(1)"
        assert c.get("/assets/picture.webp").headers["content-type"] == "image/webp"
        assert c.get("/favicon.svg").text == "<svg/>"
        assert c.get("/api/v1/nope").status_code == 404
        assert "LUMINA" in c.get("/../../etc/passwd").text  # never leaves the web folder
