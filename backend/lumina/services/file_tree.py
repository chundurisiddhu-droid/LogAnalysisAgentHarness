"""The file tree the user ticks in "Files to use": archive -> folders -> files, with why.

Each file node carries its *member path* as ``id`` ("" for a plain attachment or
upload), so the browser sends back exactly what was ticked.
"""

from typing import Any

from lumina.files.archives import SEPARATOR
from lumina.files.rules import Classifier


def _file_node(
    node_id: str, name: str, size: int, path: str, sniff: dict[str, Any], c: Classifier
) -> dict[str, Any]:
    verdict = c.classify(path, size, sniff)
    return {
        "id": node_id,
        "name": name,
        "type": "file",
        "size": size,
        "why": verdict.why,
        "why_text": verdict.text,
        "ticked": verdict.ticked,
        "locked": verdict.locked,
        "error": "",
        "files": 1,
        "children": [],
    }


def _entries_to_nodes(
    entries: list[dict[str, Any]], prefix: str, c: Classifier
) -> list[dict[str, Any]]:
    roots: list[dict[str, Any]] = []
    dirs: dict[str, dict[str, Any]] = {}

    def parent_list(path: str) -> list[dict[str, Any]]:
        parts = path.split("/")[:-1]
        children = roots
        for i in range(len(parts)):
            key = "/".join(parts[: i + 1]) + "/"
            if key not in dirs:
                node = {
                    "id": f"dir:{prefix}{key}",
                    "name": parts[i] + "/",
                    "type": "dir",
                    "size": 0,
                    "why": "",
                    "why_text": "",
                    "ticked": False,
                    "locked": False,
                    "error": "",
                    "files": 0,
                    "children": [],
                }
                dirs[key] = node
                children.append(node)
            children = dirs[key]["children"]
        return children

    for entry in entries:
        path = entry["path"]
        name = path.rsplit("/", 1)[-1]
        member = prefix + path
        if entry["kind"] == "archive" and (entry.get("entries") or not entry.get("error")):
            children = _entries_to_nodes(entry.get("entries", []), member + SEPARATOR, c)
            node = {
                "id": f"arc:{member}",
                "name": name,
                "type": "archive",
                "size": 0,
                "why": "",
                "why_text": "",
                "ticked": False,
                "locked": False,
                "error": entry.get("error", ""),
                "files": 0,
                "children": children,
            }
        elif entry["kind"] == "archive":
            # LUMINA couldn't open it (RAR, too deep, too big): offer the archive itself.
            node = _file_node(member, name, int(entry.get("size") or 0), member, {}, c)
            node.update(why="none", why_text=entry["error"], ticked=False)
        else:
            node = _file_node(
                member, name, int(entry.get("size") or 0), member, entry.get("sniff") or {}, c
            )
            if entry.get("error"):
                node.update(why="none", why_text=entry["error"], ticked=False)
        parent_list(path).append(node)

    def total(node: dict[str, Any]) -> None:
        if node["type"] == "file":
            return
        for child in node["children"]:
            total(child)
        node["size"] = sum(ch["size"] for ch in node["children"])
        node["files"] = sum(ch["files"] for ch in node["children"])

    for node in roots:
        total(node)
    return roots


def build_tree(name: str, inv: dict[str, Any] | None, c: Classifier) -> dict[str, Any] | None:
    """The tree of one attachment or upload, or None while LUMINA hasn't looked inside yet."""
    if inv is None:
        return None
    if inv["kind"] == "file":
        return _file_node("", name, int(inv.get("size") or 0), name, inv.get("sniff") or {}, c)
    children = _entries_to_nodes(inv.get("entries", []), "", c)
    if not children and inv.get("error"):
        node = _file_node("", name, int(inv.get("size") or 0), name, {}, c)
        node.update(why="none", why_text=inv["error"], ticked=False)
        node["locked"] = bool(inv.get("one_part"))  # of a split zip: no use without the others
        return node
    node = {
        "id": "arc:",
        "name": name,
        "type": "archive",
        "size": sum(ch["size"] for ch in children),
        "why": "",
        "why_text": "",
        "ticked": False,
        "locked": False,
        "error": inv.get("error", ""),
        "files": sum(ch["files"] for ch in children),
        "children": children,
    }
    if inv.get("truncated"):
        node["error"] = (node["error"] + " " if node["error"] else "") + (
            "Too many files: only the first ones are listed."
        )
    return node
