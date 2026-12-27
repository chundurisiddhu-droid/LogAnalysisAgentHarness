"""A made-up camera project for the skill builder: its code graph (in Graphify's form) and its
SWAD as a Word file with a diagram."""

import io
import json
import zipfile
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw

# file -> [(function, line, [log calls])]
CODE: dict[str, list[tuple[str, int, list[tuple[int, str]]]]] = {
    "drivers/sensor/sensor_driver.cpp": [
        ("SensorDriver::start()", 40, [(44, 'LOGI("SENSOR", "stream on, %d fps", fps)')]),
        ("SensorDriver::onIrq()", 80, [(92, 'LOGE("SENSOR", "i2c error %d", err)')]),
    ],
    "isp/isp_task.cpp": [
        ("IspTask::process()", 50, [(57, 'LOGW("ISP", "late frame, %d ms", ms)')]),
    ],
    "framebuf/ring.cpp": [
        ("Ring::push()", 30, [(36, 'LOGW("FRMBUF", "overflow, dropped %u", id)')]),
    ],
    "perception/detect/detect_task.cpp": [
        (
            "DetectTask::onFrame()",
            88,
            [
                (92, 'LOGI("DETECT", "frame %u in", f.id)'),
                (131, 'LOGI("DETECT", "%zu objects to track", out.size())'),
            ],
        ),
        ("DetectTask::pause()", 200, [(204, 'LOGW("DETECT", "paused: no calibration")')]),
        ("DetectTask::warmUp()", 230, [(233, 'LOGW("DETECT", "model warmup slow")')]),
    ],
    "perception/detect/infer_engine.cpp": [
        (
            "InferEngine::run()",
            138,
            [
                (141, 'LOGD("NPU", "infer start")'),
                (167, 'LOGD("NPU", "infer done in %d ms", ms)'),
                (173, 'LOGE("NPU", "infer timeout after %d ms", kInferTimeoutMs)'),
            ],
        ),
    ],
    "perception/track/track_task.cpp": [
        ("TrackTask::update()", 60, [(66, 'LOGI("TRACK", "%zu tracks", tracks.size())')]),
    ],
    "timesync/time_sync.cpp": [
        ("TimeSync::now()", 20, [(29, 'LOGW("TSYNC", "clock jumped %lld ms", ms)')]),
    ],
}
CALLS = [
    ("SensorDriver::onIrq()", "IspTask::process()"),
    ("IspTask::process()", "Ring::push()"),
    ("Ring::push()", "DetectTask::onFrame()"),
    ("DetectTask::onFrame()", "InferEngine::run()"),
    ("DetectTask::onFrame()", "TrackTask::update()"),
    ("DetectTask::onFrame()", "TimeSync::now()"),
]


def node_id(name: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in name).strip("_").lower()


def graph_bytes() -> bytes:
    nodes, links = [], []

    def link(source: str, target: str, relation: str, file: str, line: int, **more) -> None:  # noqa: ANN003
        links.append(
            {
                "source": source,
                "target": target,
                "relation": relation,
                "confidence": "EXTRACTED",
                "confidence_score": 1.0,
                "source_file": file,
                "source_location": f"L{line}",
                "weight": 1.0,
                **more,
            }
        )

    places = {}
    for file, functions in CODE.items():
        base = {"_origin": "ast", "file_type": "code", "source_file": file}
        name = file.rsplit("/", 1)[-1]
        nodes.append({"id": node_id(file), "label": name, "source_location": "L1", **base})
        for label, line, logs in functions:
            places[label] = (file, line)
            nodes.append(
                {
                    "id": node_id(label),
                    "label": label,
                    "_callable": True,
                    "source_location": f"L{line}",
                    **base,
                }
            )
            link(node_id(file), node_id(label), "contains", file, line)
            for at, text in logs:
                nodes.append(
                    {
                        "id": text,
                        "label": text,
                        "type": "log",
                        "file_type": "code",
                        "source_file": file,
                        "source_location": f"L{at}",
                    }
                )
                meta = {"file": f"/build/cam/{file}", "lang": "cpp", "lines": [at]}
                link(node_id(label), text, "PRINTS_LOG", file, at, metadata=meta)
    for a, b in CALLS:
        link(node_id(a), node_id(b), "calls", *places[a], context="call")
    for n in nodes:
        n["norm_label"] = n["label"].lower()
    return json.dumps(
        {
            "directed": False,
            "multigraph": False,
            "graph": {"schema_version": 1, "graphify_version": "0.9.111"},
            "nodes": nodes,
            "links": links,
            "hyperedges": [],
            "built_at_commit": "0" * 40,
        }
    ).encode()


# (level, title) or a paragraph, a table (rows), or the diagram.
DIAGRAM = "(the diagram)"
SWAD: list = [
    (1, "Introduction"),
    "This document describes the software of the camera.",
    (1, "Overview"),
    "Each image passes these components in this order: Sensor driver, Image pipeline, Frame "
    "buffer, Detection, Tracking.",
    DIAGRAM,
    (1, "Components"),
    (2, "Sensor driver"),
    "The Sensor driver configures the image sensor and starts the stream.",
    (2, "Image pipeline"),
    "The Image pipeline corrects each image and hands it to the Frame buffer.",
    (2, "Frame buffer"),
    "The Frame buffer keeps the last 4 images.",
    (2, "Detection"),
    "The Detection component finds vehicles, pedestrians and cyclists in each image and passes "
    "the object list to Tracking. Without a valid calibration, Detection pauses and reports the "
    "reason.",
    (3, "Timing"),
    "Detection processes 30 images per second. Processing one image takes at most 33 ms.",
    [["Limit", "Value"], ["NPU time limit", "40 ms"]],
    (2, "Tracking"),
    "Tracking follows each object from image to image.",
    (2, "Blockage monitor"),
    "The Blockage monitor reports dirt in front of the lens.",
]

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def diagram() -> bytes:
    """Boxes with arrows, as a picture."""
    image = Image.new("RGB", (900, 200), "white")
    draw = ImageDraw.Draw(image)
    names = ["Sensor driver", "Image pipeline", "Frame buffer", "Detection", "Tracking"]
    for i, name in enumerate(names):
        x = 20 + i * 176
        draw.rectangle((x, 70, x + 140, 130), outline="black", width=3)
        draw.text((x + 22, 94), name, fill="black")
        if i:
            draw.line((x - 36, 100, x - 4, 100), fill="black", width=3)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def _run(text: str) -> str:
    return f'<w:p><w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def swad_bytes(content: list | None = None) -> bytes:
    """A .docx whose headings Word numbers by itself, as in a real one."""
    body = []
    for x in SWAD if content is None else content:
        if x == DIAGRAM:
            body.append(
                f'<w:p><w:r><w:drawing><a:blip xmlns:a="{A}" r:embed="rId9"/></w:drawing></w:r>'
                "</w:p>"
            )
        elif isinstance(x, tuple):
            level, title = x
            body.append(
                f'<w:p><w:pPr><w:pStyle w:val="Heading{level}"/></w:pPr>'
                f"<w:r><w:t>{escape(title)}</w:t></w:r></w:p>"
            )
        elif isinstance(x, list):
            rows = "".join(
                "<w:tr>" + "".join(f"<w:tc>{_run(c)}</w:tc>" for c in row) + "</w:tr>" for row in x
            )
            body.append(f"<w:tbl>{rows}</w:tbl>")
        else:
            body.append(_run(x))
    styles = "".join(
        f'<w:style w:type="paragraph" w:styleId="Heading{n}"><w:name w:val="heading {n}"/>'
        f'<w:pPr><w:numPr><w:ilvl w:val="{n - 1}"/><w:numId w:val="1"/></w:numPr>'
        f'<w:outlineLvl w:val="{n - 1}"/></w:pPr></w:style>'
        for n in (1, 2, 3)
    )
    levels = "".join(
        f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
        f'<w:lvlText w:val="{".".join(f"%{k}" for k in range(1, i + 2))}"/></w:lvl>'
        for i in range(3)
    )
    packages = "http://schemas.openxmlformats.org/package/2006"
    files = {
        "[Content_Types].xml": f'<Types xmlns="{packages}/content-types"/>',
        "word/document.xml": f'<w:document xmlns:w="{W}" xmlns:r="{R}">'
        f"<w:body>{''.join(body)}</w:body></w:document>",
        "word/styles.xml": f'<w:styles xmlns:w="{W}">{styles}</w:styles>',
        "word/numbering.xml": f'<w:numbering xmlns:w="{W}"><w:abstractNum w:abstractNumId="0">'
        f'{levels}</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
        "</w:numbering>",
        "word/_rels/document.xml.rels": f'<Relationships xmlns="{packages}/relationships">'
        f'<Relationship Id="rId9" Type="{R}/image" Target="media/image1.png"/></Relationships>',
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, f'<?xml version="1.0"?>{text}')
        z.writestr("word/media/image1.png", diagram())
    return out.getvalue()
