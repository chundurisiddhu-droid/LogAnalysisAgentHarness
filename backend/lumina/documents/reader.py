"""Reads one document, in a process of its own.

The files come from people, and a damaged or hostile one can make a parser hang, take all the
memory or crash. So LUMINA starts this for each file, with a limit on time and memory, and only
the text and the pictures come back:

    python -m lumina.documents.reader read <kind> <file> <folder>    → <folder>/document.json
    python -m lumina.documents.reader pages <file.pdf> <folder> 12 13  → <folder>/p12.png ...
"""

import json
import os
import resource
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from lumina.documents.chapters import CantRead, Chapter, Document, picture

KINDS = {
    ".docx": "word",
    ".docm": "word",
    ".pdf": "pdf",
    ".html": "html",
    ".htm": "html",
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
    ".png": "picture",
    ".jpg": "picture",
    ".jpeg": "picture",
}
MEMORY = 4 * 1024**3
SECONDS = 600
REFUSED = 3  # the exit code when the message is for the person


def kind_of(filename: str) -> str:
    """Or :class:`CantRead`, with what to do about it."""
    ending = Path(filename).suffix.lower()
    if ending in KINDS:
        return KINDS[ending]
    if ending == ".doc":
        raise CantRead("This is the old Word format. Save it in Word as .docx and add that.")
    raise CantRead(
        "LUMINA reads Word (.docx), PDF, HTML, Markdown and text files, and pictures (PNG, JPG)."
    )


# -- in LUMINA -----------------------------------------------------------------------------
def _run(*args: str) -> None:
    # Nothing else of LUMINA's environment: it can hold the address of the database.
    env = {k: v for k in ("PATH", "PYTHONPATH", "HOME", "LANG") if (v := os.environ.get(k))}
    try:
        done = subprocess.run(
            [sys.executable, "-m", "lumina.documents.reader", *args],
            capture_output=True,
            text=True,
            timeout=SECONDS,
            check=False,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise CantRead(
            f"Reading took longer than {SECONDS // 60} minutes, so LUMINA stopped."
        ) from exc
    if done.returncode == REFUSED:
        raise CantRead(done.stderr.strip())
    if done.returncode:
        said = done.stderr.strip().splitlines()[-1:] or [f"exit code {done.returncode}"]
        raise CantRead(f"LUMINA can't read this file ({said[0][:200]}).")


def read(kind: str, path: Path, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    _run("read", kind, str(path), str(folder))


def draw_pages(path: Path, folder: Path, numbers: list[int]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    _run("pages", str(path), str(folder), *map(str, numbers))


# -- in the process of its own -------------------------------------------------------------
def _read(kind: str, path: Path, folder: Path) -> dict:
    from lumina.documents import pdf, pictures, plain, word  # noqa: PLC0415

    if kind == "pdf":
        return {"pages": asdict(pdf.extract(path))}
    if kind == "word":
        found = word.read(path, folder)
    elif kind == "picture":
        try:
            if not pictures.save(path.read_bytes(), folder / "p1.png"):
                raise CantRead("This picture is too small to show anything.")
        except pictures.CantOpen as exc:
            raise CantRead(f"LUMINA can't open this picture: {exc}.") from exc
        chapter = Chapter("c1", "The picture", text=picture("p1"))
        found = Document("picture", [chapter], pictures=1)
    else:
        found = {"html": plain.read_html, "markdown": plain.read_markdown, "text": plain.read_text}[
            kind
        ](path)
    if not any(c.text.strip() for c in found.chapters):
        raise CantRead("There is no text in this file.")
    return {"document": found.to_json()}


def main(args: list[str]) -> int:
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    try:
        if args[0] == "read":
            kind, path, folder = args[1], Path(args[2]), Path(args[3])
            text = json.dumps(_read(kind, path, folder), ensure_ascii=False)
            tmp = folder / "document.tmp"
            tmp.write_text(text, encoding="utf-8")
            tmp.rename(folder / "document.json")  # there only when it is whole
        else:
            from lumina.documents import pictures  # noqa: PLC0415

            pictures.draw_pages(Path(args[1]), [int(n) for n in args[3:]], Path(args[2]))
    except CantRead as exc:
        print(exc, file=sys.stderr)
        return REFUSED
    except MemoryError:
        print("The file needs more memory than LUMINA gives to one document.", file=sys.stderr)
        return REFUSED
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
