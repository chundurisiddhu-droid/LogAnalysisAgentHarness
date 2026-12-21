"""Code graphs (phase 5): Graphify's ``graph.json`` with PR #1875's log statements.

``reader`` streams the file, ``index`` turns it into a SQLite index per graph version,
``logcalls`` parses log statements and matches runtime lines to them, ``checks`` and
``graphmd`` describe a new version, ``service`` keeps the versions.
"""
