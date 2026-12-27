"""Reading documents: chapters, tables, pages and pictures of Word, PDF, HTML and Markdown."""

import io
from pathlib import Path

import pytest
import skill_data
from pypdf import PdfReader, PdfWriter

from lumina.documents import pdf, plain, reader, word
from lumina.documents.chapters import CantRead
from lumina.documents.library import Library, Text


def pdf_bytes(pages: list[list[str]], marks: list[tuple[str, int]] | None = None) -> bytes:
    """A PDF with these lines of text on each page. ``marks``: bookmarks, with the page from 0."""
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b""]
    objects.append(b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>")
    kids = []
    for lines in pages:
        text = " ".join(
            f"1 0 0 1 60 {760 - 20 * i} Tm ({line}) Tj" for i, line in enumerate(lines) if line
        )
        stream = f"BT /F1 12 Tf {text} ET".encode()
        objects.append(b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream))
        objects.append(
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents %d 0 R"
            b"/Resources<</Font<</F1 3 0 R>>>>>>" % len(objects)
        )
        kids.append(b"%d 0 R" % len(objects))
    objects[1] = b"<</Type/Pages/Kids[%s]/Count %d>>" % (b" ".join(kids), len(kids))
    out, starts = bytearray(b"%PDF-1.4\n"), []
    for n, body in enumerate(objects, 1):
        starts.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (n, body)
    table = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % s for s in starts)
    out += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, table)
    if not marks:
        return bytes(out)
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(bytes(out))))
    for title, page in marks:
        writer.add_outline_item(title=title, page_number=page)
    done = io.BytesIO()
    writer.write(done)
    return done.getvalue()


def save(folder: Path, name: str, data: bytes) -> Path:
    path = folder / name
    path.write_bytes(data)
    return path


def read_pdf(folder: Path, *args) -> dict[str, tuple[str, str, int | None]]:
    found = pdf.build(pdf.extract(save(folder, "a.pdf", pdf_bytes(*args))), {})
    return {c.key: (c.title, c.text, c.page) for c in found.chapters}


PAGES = [
    ["1 Overview", "The camera finds objects around the car."],
    ["2 Components", "2.1 Detection", "Detection finds cars.", "One image takes 33 ms."],
    ["2.2 Tracking", "Tracking joins the objects."],
]


def test_word_numbers_tables_and_pictures(tmp_path):
    found = word.read(save(tmp_path, "a.docx", skill_data.swad_bytes()), tmp_path)
    chapters = {c.key: c for c in found.chapters}
    assert chapters["3.4"].title == "Detection"  # Word numbers the headings, the text has none
    assert chapters["3.4.1"].level == 3
    assert found.pictures == 1 and (tmp_path / "p1.png").exists()
    table = [[" ", "Limit"], ["Detection", "33 ms"]]
    found = word.read(
        save(tmp_path, "b.docx", skill_data.swad_bytes([(1, "Limits"), table])), tmp_path
    )
    assert "Detection | 33 ms" in found.chapters[0].text


def test_pdf_chapters_come_from_its_bookmarks(tmp_path):
    marks = [("Overview", 0), ("Components", 1), ("Detection", 1), ("Tracking", 2)]
    found = read_pdf(tmp_path, PAGES, marks)
    assert [t for t, _, _ in found.values()] == ["Overview", "Components", "Detection", "Tracking"]
    title, text, page = list(found.values())[2]
    # The heading itself is not part of the text.
    assert text.splitlines() == ["Detection finds cars.", "One image takes 33 ms."]
    assert (title, page) == ("Detection", 2)


def test_pdf_chapters_come_from_its_headings_without_bookmarks(tmp_path):
    found = read_pdf(tmp_path, PAGES)
    assert list(found) == ["1", "2", "2.1", "2.2"]
    assert found["2.1"][1].splitlines()[0] == "Detection finds cars."


def test_pdf_without_headings_has_pages(tmp_path):
    found = read_pdf(tmp_path, [["The camera finds objects around the car."]] * 2)
    assert [t for t, _, _ in found.values()] == ["Page 1", "Page 2"]


def test_pdf_with_a_password_says_what_to_do(tmp_path):
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf_bytes(PAGES))))
    writer.encrypt("secret")
    out = io.BytesIO()
    writer.write(out)
    with pytest.raises(CantRead, match="password"):
        pdf.extract(save(tmp_path, "a.pdf", out.getvalue()))


def test_html_and_markdown(tmp_path):
    page = b"<style>p{}</style><h1>1 Limits</h1><p>33&nbsp;ms <script>x()</script></p>"
    found = plain.read_html(save(tmp_path, "a.html", page))
    assert [(c.key, c.title, c.text) for c in found.chapters] == [("1", "Limits", "33 ms")]
    text = b"# Limits\n\n33 ms\n\n```\n# no heading\n```\n## Heat\n95 degrees"
    found = plain.read_markdown(save(tmp_path, "a.md", text))
    assert [c.title for c in found.chapters] == ["Limits", "Heat"]


def test_a_file_that_nobody_can_read(tmp_path):
    """The reader runs as a process of its own, and its message is for the person."""
    with pytest.raises(CantRead, match="damaged"):
        reader.read("pdf", save(tmp_path, "a.pdf", b"%PDF-1.4 nothing"), tmp_path / "out")
    with pytest.raises(CantRead, match=r"\.docx"):
        reader.kind_of("SWAD.doc")


def test_a_source_is_found_word_for_word(tmp_path):
    marks = [("Overview", 0), ("Components", 1), ("Tracking", 2)]
    found = pdf.build(pdf.extract(save(tmp_path, "a.pdf", pdf_bytes(PAGES, marks))), {})
    library = Library([Text("D1", "SWAD", "a.pdf", found, tmp_path)])
    text, chapter = library.chapter("doc:D1/c2")
    assert (text.label, chapter.title) == ("SWAD", "Components")
    assert library.quoted(chapter, "Detection finds cars. One image  takes 33 ms.") == (True, 2)
    assert not library.quoted(chapter, "One image takes 40 ms.")[0]
    assert "D1/c2 Components" in library.search("images take 33 ms")
