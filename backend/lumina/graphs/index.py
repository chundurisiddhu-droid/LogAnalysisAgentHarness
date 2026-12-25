"""The SQLite index of one graph version, built once at upload, then opened read-only.

Tables: ``nodes`` (one row per Graphify node, with LUMINA's kind, name, qualified name,
file and line), ``edges`` (integer node numbers), ``logs`` (one row per log statement,
from PR #1875's ``PRINTS_LOG`` edges, with level, tag and literal text pieces),
``node_tokens`` and ``log_tokens`` (words to rows, for search without full-text
extensions, which RHEL's SQLite may lack), ``files``, ``communities``, ``degree`` and
``meta``. Edges are staged in a separate file while loading and joined to node numbers
in SQL, so memory stays flat whatever the graph's size.
"""

import json
import re
import sqlite3
import zlib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lumina.graphs import logcalls

SCHEMA = 1
BATCH = 20_000
LOC = re.compile(r"L(\d+)")
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
LOG_RELATION = "PRINTS_LOG"
STRUCTURAL = ("contains", "method", "imports", "references")

LANGS = {
    ".java": "java", ".kt": "kotlin", ".kts": "kotlin", ".c": "c", ".h": "c/c++ header",
    ".cc": "c++", ".cpp": "c++", ".cxx": "c++", ".hpp": "c++", ".hh": "c++", ".hxx": "c++",
    ".py": "python", ".go": "go", ".rs": "rust", ".js": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".cs": "c#", ".swift": "swift", ".m": "objc",
    ".mm": "objc", ".scala": "scala", ".rb": "ruby", ".php": "php", ".lua": "lua",
    ".sh": "shell", ".aidl": "aidl", ".proto": "proto", ".groovy": "groovy",
}  # fmt: skip
OPTIONAL_FIELDS = (
    "signature",
    "return_type",
    "line_range",
    "log_templates",
    "success_templates",
    "docstring",
)

DDL = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE nodes(
  n INTEGER PRIMARY KEY, id TEXT NOT NULL, label TEXT NOT NULL, name TEXT NOT NULL,
  qual TEXT, kind TEXT NOT NULL, file_type TEXT NOT NULL, file TEXT NOT NULL,
  line INTEGER, community INTEGER, lang TEXT NOT NULL, sig INTEGER NOT NULL, extra TEXT
);
CREATE TABLE edges(
  src INTEGER NOT NULL, dst INTEGER NOT NULL, rel TEXT NOT NULL, conf TEXT NOT NULL,
  line INTEGER, k INTEGER NOT NULL
);
CREATE TABLE logs(
  s INTEGER PRIMARY KEY, node INTEGER NOT NULL, log_node INTEGER NOT NULL, file TEXT NOT NULL,
  line INTEGER, lang TEXT NOT NULL, call TEXT NOT NULL, level TEXT NOT NULL, tag TEXT NOT NULL,
  text TEXT NOT NULL, pieces TEXT NOT NULL, k INTEGER NOT NULL
);
CREATE TABLE node_tokens(token TEXT NOT NULL, n INTEGER NOT NULL);
CREATE TABLE log_tokens(token TEXT NOT NULL, s INTEGER NOT NULL);
CREATE TABLE communities(c INTEGER PRIMARY KEY, name TEXT NOT NULL, size INTEGER NOT NULL);
"""
STAGING = """
CREATE TABLE raw_edges(
  src TEXT, dst TEXT, rel TEXT, conf TEXT, line INTEGER, k INTEGER, meta TEXT
);
"""


def key64(*parts: str) -> int:
    """A stable 64-bit key (SQLite integer) for diffing versions."""
    data = "\x00".join(parts).encode("utf-8", "replace")
    value = (zlib.crc32(data) << 32) | zlib.adler32(data)
    return value - (1 << 63)


def lang_of(path: str) -> str:
    i = path.rfind(".")
    return LANGS.get(path[i:].lower(), "") if i > path.rfind("/") else ""


def name_of(label: str) -> str:
    name = label.strip()
    if name.startswith("."):
        name = name[1:]
    if name.endswith("()"):
        name = name[:-2]
    return name


def words(text: str) -> set[str]:
    """Search words of a name: the whole name and its camelCase / snake_case parts."""
    out: set[str] = set()
    for part in re.split(r"[^A-Za-z0-9]+", text):
        if not part:
            continue
        out.add(part.lower())
        for w in _CAMEL.findall(part):
            if len(w) >= 2:
                out.add(w.lower())
    return {w for w in out if len(w) >= 2}


def _line(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        m = LOC.search(value)
        if m:
            return int(m[1])
    return None


def _type_info(node: dict[str, Any]) -> tuple[str | None, str | None]:
    """(package, type path) from Graphify's per-language type attributes, if any."""
    for key, value in node.items():
        if key.startswith("_") and key.endswith("_type") and isinstance(value, dict):
            pkg, path = value.get("package"), value.get("path")
            if isinstance(path, str):
                return (pkg if isinstance(pkg, str) else None), path
    return None, None


def _log_meta(edge: dict[str, Any]) -> dict[str, Any]:
    """The metadata of a log edge, with the file's path within the project. In ``metadata.file``
    Graphify writes its path on the machine that built the graph, which no other file has here
    and which changes with the folder of the build. The edge's own ``source_file`` has the right
    one."""
    found = edge.get("metadata")
    meta = dict(found) if isinstance(found, dict) else {}
    file = edge.get("source_file")
    if isinstance(file, str) and file:
        meta["file"] = file
    return meta


def kind_of(node: dict[str, Any], label: str, file: str) -> str:
    if node.get("type") == "log":
        return "log"
    if node.get("external") or node.get("type") == "external":
        return "external"
    if node.get("file_type") not in (None, "code"):
        return str(node.get("file_type"))
    base = file.rsplit("/", 1)[-1]
    if base and label == base:
        return "file"
    if node.get("_callable_class") or _type_info(node)[1]:
        return "class"
    if label.endswith("()"):
        return "function"
    return "other"


@dataclass
class BuildStats:
    nodes: int = 0
    node_problems: Counter[str] = field(default_factory=Counter)
    kinds: Counter[str] = field(default_factory=Counter)
    file_types: Counter[str] = field(default_factory=Counter)
    langs: Counter[str] = field(default_factory=Counter)
    optional: Counter[str] = field(default_factory=Counter)
    duplicate_ids: int = 0
    edges: int = 0
    edge_problems: Counter[str] = field(default_factory=Counter)
    relations: Counter[str] = field(default_factory=Counter)
    confidence: Counter[str] = field(default_factory=Counter)
    self_loops: int = 0
    dangling: int = 0
    log_nodes: int = 0
    log_edges: int = 0
    log_statements: int = 0
    log_langs: Counter[str] = field(default_factory=Counter)
    log_calls: dict[str, Counter[str]] = field(default_factory=lambda: defaultdict(Counter))
    log_levels: Counter[str] = field(default_factory=Counter)
    logs_on_files: int = 0
    log_nodes_unlinked: int = 0
    log_edges_not_to_log: int = 0
    log_statements_no_text: int = 0
    functions: int = 0
    functions_logging: int = 0
    files: int = 0

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in self.__dict__.items():
            if isinstance(v, defaultdict):
                out[k] = {kk: dict(vv.most_common(30)) for kk, vv in v.items()}
            elif isinstance(v, Counter):
                out[k] = dict(v.most_common())
            else:
                out[k] = v
        return out


Report = Callable[[str], None]


class Builder:
    """Loads nodes, then edges, then derives everything else (:meth:`finish`)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.staging = path.with_suffix(".staging")
        for p in (path, self.staging):
            p.unlink(missing_ok=True)
        self.db = sqlite3.connect(path)
        for pragma in ("journal_mode=OFF", "synchronous=OFF", "temp_store=FILE"):
            self.db.execute(f"PRAGMA {pragma}")
        self.db.executescript(DDL)
        self.db.execute("ATTACH DATABASE ? AS st", (str(self.staging),))
        self.db.execute("PRAGMA st.journal_mode=OFF")
        self.db.execute("PRAGMA st.synchronous=OFF")
        self.db.executescript(STAGING.replace("CREATE TABLE ", "CREATE TABLE st."))
        self.stats = BuildStats()
        self._communities: dict[int, str] = {}

    # -- nodes ---------------------------------------------------------------------------
    def add_nodes(self, nodes: Iterable[dict[str, Any]]) -> None:
        rows: list[tuple[Any, ...]] = []
        tokens: list[tuple[str, int]] = []
        st = self.stats
        n = 0
        for node in nodes:
            raw_id = node.get("id")
            if not isinstance(raw_id, (str, int)) or isinstance(raw_id, bool) or raw_id == "":
                st.node_problems["no id"] += 1
                continue
            node_id = str(raw_id)
            label = node.get("label")
            if not isinstance(label, str) or not label:
                st.node_problems["no label"] += 1
                label = node_id
            file = node.get("source_file") if isinstance(node.get("source_file"), str) else ""
            file = file.replace("\\", "/")
            line = _line(node.get("source_location"))
            kind = kind_of(node, label, file)
            file_type = str(node.get("file_type") or "")
            community = node.get("community") if isinstance(node.get("community"), int) else None
            if community is not None and community not in self._communities:
                cname = node.get("community_name")
                self._communities[community] = (
                    cname if isinstance(cname, str) else f"Community {community}"
                )
            lang = lang_of(file)
            name = label if kind in ("log", "file") else name_of(label)
            pkg, type_path = _type_info(node)
            qual = (f"{pkg}.{type_path}" if pkg else type_path) if kind == "class" else None
            meta = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
            extra: dict[str, Any] = {}
            for key in OPTIONAL_FIELDS:
                value = node.get(key, meta.get(key))
                if value not in (None, "", [], {}):
                    st.optional[key] += 1
                    if key in ("signature", "return_type", "line_range"):
                        extra[key] = value
            n += 1
            st.nodes += 1
            st.kinds[kind] += 1
            st.file_types[file_type or "none"] += 1
            if kind == "function":
                st.functions += 1
            if kind == "log":
                st.log_nodes += 1
            if lang and kind not in ("external", "log"):
                st.langs[lang] += 1
            sig = key64(label, file, str(line or 0), kind)
            rows.append(
                (
                    n,
                    node_id,
                    label,
                    name,
                    qual,
                    kind,
                    file_type,
                    file,
                    line,
                    community,
                    lang,
                    sig,
                    json.dumps(extra) if extra else None,
                )
            )
            if kind not in ("log",):
                for w in words(name) | (words(qual) if qual else set()):
                    tokens.append((w, n))
                if kind == "file":
                    tokens.append((file.lower(), n))
            if len(rows) >= BATCH:
                self._flush_nodes(rows, tokens)
        self._flush_nodes(rows, tokens)

    def _flush_nodes(self, rows: list[tuple[Any, ...]], tokens: list[tuple[str, int]]) -> None:
        if rows:
            self.db.executemany("INSERT INTO nodes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
            rows.clear()
        if tokens:
            self.db.executemany("INSERT INTO node_tokens VALUES (?,?)", tokens)
            tokens.clear()

    def index_nodes(self, report: Report) -> None:
        """Drop duplicate IDs (the first one stays) and index node IDs; call before edges."""
        report("Indexing nodes…")
        dupes = self.db.execute(
            "SELECT count(*) FROM (SELECT id FROM nodes GROUP BY id HAVING count(*) > 1)"
        ).fetchone()[0]
        self.stats.duplicate_ids = dupes
        if dupes:
            self.db.execute(
                "DELETE FROM nodes WHERE n NOT IN (SELECT min(n) FROM nodes GROUP BY id)"
            )
            self.db.execute("DELETE FROM node_tokens WHERE n NOT IN (SELECT n FROM nodes)")
        self.db.execute("CREATE UNIQUE INDEX nodes_id ON nodes(id)")
        self.db.commit()

    # -- edges ---------------------------------------------------------------------------
    def add_edges(self, edges: Iterable[dict[str, Any]]) -> None:
        rows: list[tuple[Any, ...]] = []
        st = self.stats
        for edge in edges:
            src, dst, rel = edge.get("source"), edge.get("target"), edge.get("relation")
            if src is None or dst is None or src == "" or dst == "":
                st.edge_problems["no source or target"] += 1
                continue
            if not isinstance(rel, str) or not rel:
                st.edge_problems["no relation"] += 1
                rel = "related"
            src, dst = str(src), str(dst)
            conf = edge.get("confidence")
            conf = conf if isinstance(conf, str) and conf else "EXTRACTED"
            st.edges += 1
            st.relations[rel] += 1
            st.confidence[conf] += 1
            if src == dst:
                st.self_loops += 1
            meta = None
            if rel == LOG_RELATION:
                st.log_edges += 1
                meta = json.dumps(_log_meta(edge))
            rows.append(
                (
                    src,
                    dst,
                    rel,
                    conf,
                    _line(edge.get("source_location")),
                    key64(src, dst, rel),
                    meta,
                )
            )
            if len(rows) >= BATCH:
                self.db.executemany("INSERT INTO st.raw_edges VALUES (?,?,?,?,?,?,?)", rows)
                rows.clear()
        if rows:
            self.db.executemany("INSERT INTO st.raw_edges VALUES (?,?,?,?,?,?,?)", rows)
        self.db.commit()

    # -- derived -------------------------------------------------------------------------
    def finish(self, metadata: dict[str, Any], report: Report) -> BuildStats:
        db, st = self.db, self.stats
        report("Linking edges to nodes…")
        db.execute(
            "INSERT INTO edges SELECT a.n, b.n, r.rel, r.conf, r.line, r.k FROM st.raw_edges r "
            "JOIN nodes a ON a.id = r.src JOIN nodes b ON b.id = r.dst"
        )
        linked = db.execute("SELECT count(*) FROM edges").fetchone()[0]
        st.dangling = st.edges - linked
        report("Reading log statements…")
        self._log_statements()
        db.commit()
        db.execute("DETACH DATABASE st")
        self.staging.unlink(missing_ok=True)
        report("Indexing edges and names…")
        for ddl in (
            "CREATE INDEX edges_src ON edges(src, rel)",
            "CREATE INDEX edges_dst ON edges(dst, rel)",
            "CREATE INDEX edges_k ON edges(k)",
            "CREATE INDEX nodes_file ON nodes(file, line)",
            "CREATE INDEX nodes_name ON nodes(name COLLATE NOCASE)",
            "CREATE INDEX nodes_qual ON nodes(qual)",
            "CREATE INDEX nodes_community ON nodes(community)",
            "CREATE INDEX node_tokens_t ON node_tokens(token)",
            "CREATE INDEX logs_node ON logs(node)",
            "CREATE INDEX logs_file ON logs(file, line)",
            "CREATE INDEX logs_k ON logs(k)",
            "CREATE INDEX log_tokens_t ON log_tokens(token)",
        ):
            db.execute(ddl)
        self._qualified_names()
        report("Counting files and components…")
        db.execute(
            "CREATE TABLE degree AS SELECT n, count(*) AS d FROM ("
            " SELECT src AS n FROM edges WHERE rel != ? UNION ALL"
            " SELECT dst FROM edges WHERE rel != ?) GROUP BY n",
            (LOG_RELATION, LOG_RELATION),
        )
        db.execute("CREATE UNIQUE INDEX degree_n ON degree(n)")
        db.execute(
            "CREATE TABLE files AS SELECT file AS path, max(lang) AS lang, count(*) AS nodes,"
            " sum(kind = 'function') AS functions, 0 AS logs, sum(sig % 1000000007) AS checksum"
            " FROM nodes WHERE file != '' AND kind NOT IN ('log', 'external') GROUP BY file"
        )
        db.execute("CREATE UNIQUE INDEX files_path ON files(path)")
        for path, count, check in db.execute(
            "SELECT file, count(*), sum(k % 1000000007) FROM logs GROUP BY file"
        ).fetchall():
            db.execute(
                "UPDATE files SET logs = ?, checksum = checksum + ? WHERE path = ?",
                (count, check, path),
            )
        st.files = db.execute("SELECT count(*) FROM files").fetchone()[0]
        st.functions_logging = db.execute(
            "SELECT count(DISTINCT l.node) FROM logs l JOIN nodes f ON f.n = l.node "
            "WHERE f.kind = 'function'"
        ).fetchone()[0]
        sizes = dict(
            db.execute(
                "SELECT community, count(*) FROM nodes WHERE community IS NOT NULL "
                "GROUP BY community"
            ).fetchall()
        )
        db.executemany(
            "INSERT INTO communities VALUES (?,?,?)",
            [(c, self._communities.get(c, f"Community {c}"), size) for c, size in sizes.items()],
        )
        meta = {
            "schema": SCHEMA,
            "graph": metadata.get("graph") or {},
            "built_at_commit": metadata.get("built_at_commit"),
            "stats": st.as_dict(),
        }
        db.executemany(
            "INSERT INTO meta VALUES (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()]
        )
        db.commit()
        db.execute("ANALYZE")
        db.commit()
        db.close()
        return st

    def _log_statements(self) -> None:
        db, st = self.db, self.stats
        rows: list[tuple[Any, ...]] = []
        tokens: list[tuple[str, int]] = []
        s = 0
        cur = db.execute(
            "SELECT a.n, a.kind, a.file, a.lang, b.n, b.kind, b.label, r.line, r.meta "
            "FROM st.raw_edges r JOIN nodes a ON a.id = r.src JOIN nodes b ON b.id = r.dst "
            "WHERE r.rel = ?",
            (LOG_RELATION,),
        )
        for fn, fn_kind, fn_file, fn_lang, lg, lg_kind, label, eline, meta_json in cur:
            if lg_kind != "log":
                st.log_edges_not_to_log += 1
            meta = json.loads(meta_json or "{}")
            lines = [x for x in (meta.get("lines") or []) if isinstance(x, int)]
            file = str(meta.get("file") or fn_file).replace("\\", "/")
            lang = str(meta.get("lang") or fn_lang or lang_of(file))
            calls = logcalls.split_calls(label)
            on_file = fn_kind == "file"
            for i, text in enumerate(calls):
                stmt = logcalls.parse(text)
                line = lines[i] if i < len(lines) else (lines[0] if lines else eline)
                s += 1
                st.log_statements += 1
                st.log_langs[lang or "unknown"] += 1
                st.log_calls[lang or "unknown"][stmt.call] += 1
                st.log_levels[stmt.level or "?"] += 1
                if on_file:
                    st.logs_on_files += 1
                if not stmt.pieces:
                    st.log_statements_no_text += 1
                rows.append(
                    (
                        s,
                        fn,
                        lg,
                        file,
                        line,
                        lang,
                        stmt.call,
                        stmt.level,
                        stmt.tag,
                        text,
                        json.dumps(stmt.pieces),
                        key64(file, text),
                    )
                )
                for w in logcalls.tokens(" ".join(stmt.pieces)):
                    tokens.append((w, s))
            if len(rows) >= BATCH:
                self._flush_logs(rows, tokens)
        cur.close()
        self._flush_logs(rows, tokens)
        st.log_nodes_unlinked = db.execute(
            "SELECT count(*) FROM nodes WHERE kind = 'log' AND id NOT IN "
            "(SELECT dst FROM st.raw_edges WHERE rel = ?)",
            (LOG_RELATION,),
        ).fetchone()[0]

    def _flush_logs(self, rows: list[tuple[Any, ...]], tokens: list[tuple[str, int]]) -> None:
        if rows:
            self.db.executemany("INSERT INTO logs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
            rows.clear()
        if tokens:
            self.db.executemany("INSERT INTO log_tokens VALUES (?,?)", tokens)
            tokens.clear()

    def _qualified_names(self) -> None:
        """Methods get their class's name in front: com.example.TokenManager.refresh."""
        db = self.db
        updates = db.execute(
            "SELECT m.n, coalesce(c.qual, c.name) || '.' || m.name FROM edges e "
            "JOIN nodes c ON c.n = e.src JOIN nodes m ON m.n = e.dst "
            "WHERE e.rel = 'method' AND m.qual IS NULL"
        ).fetchall()
        db.executemany("UPDATE nodes SET qual = ? WHERE n = ?", [(q, n) for n, q in updates])
        tokens = [(w, n) for n, q in updates for w in words(q)]
        db.executemany("INSERT INTO node_tokens VALUES (?,?)", tokens)
        db.commit()

    def abort(self) -> None:
        try:
            self.db.close()
        finally:
            self.path.unlink(missing_ok=True)
            self.staging.unlink(missing_ok=True)
