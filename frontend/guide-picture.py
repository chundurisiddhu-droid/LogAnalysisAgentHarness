"""Makes a picture of the guides (docs/22-guides.md) from a screenshot. Needs Pillow.

    python frontend/guide-picture.py <screenshot.png> <name> [scale]

``name`` is how the guide calls it: ![What it shows](name). ``scale`` is the deviceScaleFactor the
screenshot was taken with, 2 if you leave it out. A picture with this name is replaced.
"""

import json
import sys
from pathlib import Path

from PIL import Image

SRC = Path(__file__).parent / "src"
KEEP = 1.25  # pixels of the picture for each pixel of the page: sharp enough, and about 60 KB


def main(shot: str, name: str, scale: str = "2") -> None:
    image = Image.open(shot).convert("RGB")
    width, height = (round(side / float(scale)) for side in image.size)
    out = SRC / "assets/guides" / f"{name}.webp"
    small = image.resize((round(width * KEEP), round(height * KEEP)), Image.Resampling.LANCZOS)
    small.save(out, "WEBP", quality=78, method=6)
    listed = SRC / "guides/pictures.json"
    sizes = json.loads(listed.read_text()) | {name: [width, height]}
    rows = ",\n".join(f'  "{key}": {json.dumps(size)}' for key, size in sizes.items())
    listed.write_text("{\n" + rows + "\n}\n")
    print(f"{out}: {width} x {height} on the page, {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    main(*sys.argv[1:])
