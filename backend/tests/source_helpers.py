"""A folder with made-up source code that belongs to the sample graph, for the tests."""

import shutil
from pathlib import Path

import pytest

SAMPLE = Path(__file__).parent / "data" / "graph-sample-src"
PAGE = "/api/v1/projects/SUZ/source"
JAVA = "app/src/main/java/com/example/tcu/"
SCHEDULER = JAVA + "uplink/UplinkScheduler.java"
TOKENS = JAVA + "uplink/TokenManager.java"


class Code:
    """The folder on the server, and what a LUMINA Admin does with it."""

    def __init__(self, client, headers, folder: Path, run_jobs) -> None:
        self.client, self.headers, self.folder, self.run_jobs = client, headers, folder, run_jobs
        shutil.copytree(SAMPLE, folder)

    def page(self, headers=None) -> dict:
        r = self.client.get(PAGE, headers=headers or self.headers)
        assert r.status_code == 200, r.text
        return r.json()

    def post(self, what: str, body: dict, headers=None):
        return self.client.post(f"{PAGE}/{what}", json=body, headers=headers or self.headers)

    def check(self, folder: Path | str | None = None) -> dict:
        r = self.post("check", {"folder": str(folder or self.folder)})
        assert r.status_code == 200, r.text
        assert r.json()["check"]["status"] == "checking"
        self.run_jobs()
        return self.page()

    def on(self, left_out: list[str] | None = None, reason: str = "") -> dict:
        page = self.check()
        body = {"copy_id": page["check"]["id"], "left_out": left_out or [], "reason": reason}
        r = self.post("on", body)
        assert r.status_code == 200, r.text
        self.run_jobs()
        return self.page()

    def edit(self, path: str, old: str, new: str) -> None:
        file = self.folder / path
        text = file.read_text()
        assert old in text
        file.write_text(text.replace(old, new))


@pytest.fixture
def code(client, admin_headers, project, run_jobs, tmp_path) -> Code:
    return Code(client, admin_headers, tmp_path / "src" / "suzuki", run_jobs)
