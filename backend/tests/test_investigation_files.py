"""Where the picked files go in the workspace, without a database."""

from types import SimpleNamespace
from uuid import uuid4

from lumina.services.investigations import input_files


def places(*members: str, name: str = "logs.zip", have=None) -> list[str]:
    source = uuid4()
    picked = [
        SimpleNamespace(
            source="upload",
            source_id=source,
            source_name=name,
            stored=SimpleNamespace(sha256="0" * 64),
            member=m,
            size=1,
            why="",
            good_run=False,
        )
        for m in members
    ]
    return [f.input_path for f in input_files(picked, have)]


def test_a_file_and_a_folder_with_one_name_both_get_a_place():
    top = "uploads/logs.zip"
    assert places("a.log", "a.log/b.log", "a.log/c.log", "d/e.log") == [
        f"{top}/a.log",
        f"{top}/a (2).log/b.log",
        f"{top}/a (2).log/c.log",
        f"{top}/d/e.log",
    ]
    assert places("a.log/b.log", "a.log") == [f"{top}/a.log/b.log", f"{top}/a (2).log"]
    # An archive in the archive, and a folder that has its name.
    assert places("in.zip!/x", "in.zip/x") == [f"{top}/in.zip/x", f"{top}/in.zip/x (2)"]


def test_a_name_that_is_too_long_for_the_disk_is_shortened():
    long = "x" * 300
    paths = places(f"{long}1.log", f"{long}2.log", "ログ" * 60 + ".log")
    assert len(set(paths)) == 3
    for path in paths:
        assert all(len(part.encode()) <= 255 for part in path.split("/"))
        assert path.endswith(".log")
    (path,) = places("", name="y" * 400 + ".log")
    assert len(path.split("/")[-1].encode()) == 255 and path.endswith("y.log")
