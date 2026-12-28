"""Pictures as the model gets them: PNG or JPEG, not bigger than it can use.

Opening a picture and drawing a PDF page run in a process of their own (reader.py), because the
files come from people and the libraries that open them are written in C.
"""

import io
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

LONGEST = 1600  # pixels; models make bigger ones smaller themselves
SMALLEST = 48  # an icon or a bullet
MAX_PNG = 1024 * 1024  # a bigger one is a photo or a scan: JPEG makes it smaller
QUALITY = 85

Image.MAX_IMAGE_PIXELS = 200_000_000


class CantOpen(Exception):
    """Ends the sentence "a picture that LUMINA can't open: ..."."""


def _write(image: Image.Image, path: Path) -> None:
    """Always under the given name: what is in it says the first bytes."""
    if max(image.size) > LONGEST:
        image.thumbnail((LONGEST, LONGEST), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, "PNG")
    if out.tell() > MAX_PNG:
        out = io.BytesIO()
        image.save(out, "JPEG", quality=QUALITY)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out.getvalue())


def save(data: bytes, path: Path) -> bool:
    """False for a picture that is too small to show anything."""
    if data[:4] == b"\x01\x00\x00\x00" or data[:4] == b"\xd7\xcd\xc6\x9a":
        raise CantOpen("a Windows drawing (EMF or WMF). Paste it in Word as a PNG")
    try:
        with Image.open(io.BytesIO(data)) as opened:
            if opened.format in ("EMF", "WMF"):
                raise CantOpen("a Windows drawing (EMF or WMF). Paste it in Word as a PNG")
            image = ImageOps.exif_transpose(opened) or opened
            if min(image.size) < SMALLEST:
                return False
            if image.mode in ("RGBA", "LA", "PA", "P"):  # see-through parts are white in Word
                image = image.convert("RGBA")
                white = Image.new("RGBA", image.size, "white")
                image = Image.alpha_composite(white, image)
            image = image.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise CantOpen("its format is unknown, or the file is damaged") from exc
    _write(image, path)
    return True


def draw_pages(pdf: Path, numbers: list[int], folder: Path) -> None:
    """The pages of a PDF as pictures: p<page>.png."""
    import pypdfium2  # noqa: PLC0415

    document = pypdfium2.PdfDocument(pdf)
    try:
        for n in numbers:
            page = document[n - 1]
            scale = min(LONGEST / max(page.get_size()), 4)
            _write(page.render(scale=scale).to_pil().convert("RGB"), folder / f"p{n}.png")
    finally:
        document.close()


def media_type(data: bytes) -> str:
    return "image/jpeg" if data[:2] == b"\xff\xd8" else "image/png"
