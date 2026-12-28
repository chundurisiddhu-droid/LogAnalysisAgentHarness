"""The Python sandbox (phase 6, docs/09 "Python scripts", F-23, H-2, H-3).

Each run is one short-lived container: no network, read-only root file system and
workspace, writes only to its own ``/out/<n>/``, no capabilities, no new privileges, time,
memory, CPU and process limits, and a fixed image with a fixed set of libraries
(``deploy/sandbox/``). Inside the container the workspace has the same paths as for the
agent (``/inputs``, ``/notes``, ``/history``, ``/scripts``, ``/skills``, ``/docs``), so a
script reads ``/inputs/x.log`` and writes to ``$LUMINA_OUT``.

The sandbox is off until the LUMINA Admin turns it on (Podman on the server: SV-2, SV-7).
The ``process`` engine runs scripts as a plain process, with no isolation: only for
development and tests, and only when ``LUMINA_SANDBOX_ALLOW_PROCESS=true``.
"""

import os
import shutil
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from lumina import audit
from lumina.errors import Invalid
from lumina.models import AppSetting

SANDBOX_KEY = "sandbox"
ENGINES = ("off", "podman", "docker")
PROCESS_ENV = "LUMINA_SANDBOX_ALLOW_PROCESS"
# Read-only folders of the workspace the script sees, at the same paths.
MOUNTS = ("inputs", "notes", "history", "scripts", "skills", "docs", "graph")
MAX_STREAM_CHARS = 200_000


def process_allowed() -> bool:
    return os.environ.get(PROCESS_ENV, "").strip().lower() in ("1", "true", "yes")


def engines() -> list[str]:
    return [*ENGINES, "process"] if process_allowed() else list(ENGINES)


@dataclass
class SandboxConfig:
    """Set by the LUMINA Admin. Limits per run (H-2 proposal: 10 minutes, 4 GB, 2 CPUs)."""

    engine: str = "off"
    command: str = ""  # path of podman / docker; empty: the engine's name on PATH
    image: str = "localhost/lumina-sandbox:1"
    timeout_seconds: int = 600
    memory_mb: int = 4096
    cpus: float = 2.0
    pids_limit: int = 256
    tmp_mb: int = 512
    # Podman on RHEL with SELinux: relabel the read-only mounts so the container may read
    # them (",z"). Turn off where SELinux is off or the files are already labelled.
    selinux_relabel: bool = True

    @property
    def on(self) -> bool:
        return self.engine != "off" and (self.engine != "process" or process_allowed())

    def check(self) -> None:
        if self.engine not in engines():
            raise Invalid(f"The engine is one of {', '.join(engines())}.")
        if not 10 <= self.timeout_seconds <= 3600:
            raise Invalid("The time limit is between 10 and 3,600 seconds.")
        if not 256 <= self.memory_mb <= 65_536:
            raise Invalid("The memory limit is between 256 MB and 64 GB.")
        if not 0.5 <= self.cpus <= 32:
            raise Invalid("The CPU limit is between 0.5 and 32.")
        if not 16 <= self.pids_limit <= 4096:
            raise Invalid("The process limit is between 16 and 4,096.")
        if not 16 <= self.tmp_mb <= 8192:
            raise Invalid("/tmp is between 16 MB and 8 GB.")
        if self.engine in ("podman", "docker") and not self.image.strip():
            raise Invalid("Name the sandbox image (see deploy/sandbox/README.md).")


def get_sandbox(db: Session) -> SandboxConfig:
    row = db.get(AppSetting, SANDBOX_KEY)
    data = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
    known = {k: v for k, v in data.items() if k in SandboxConfig.__dataclass_fields__}
    return SandboxConfig(**known)


def save_sandbox(db: Session, values: dict[str, Any], actor: str, role: str) -> SandboxConfig:
    before = asdict(get_sandbox(db))
    cfg = SandboxConfig(
        **{**before, **{k: v for k, v in values.items() if k in SandboxConfig.__dataclass_fields__}}
    )
    cfg.command = cfg.command.strip()
    cfg.image = cfg.image.strip()
    cfg.check()
    row = db.get(AppSetting, SANDBOX_KEY)
    if row is None:
        db.add(AppSetting(key=SANDBOX_KEY, value=asdict(cfg)))
    else:
        row.value = asdict(cfg)
    audit.record(
        db,
        actor=actor,
        actor_role=role,
        action="sandbox.update",
        entity="settings",
        entity_id=SANDBOX_KEY,
        summary=f"Python sandbox settings changed (engine {cfg.engine})",
        before=before,
        after=asdict(cfg),
    )
    db.commit()
    return cfg


# -- runs ----------------------------------------------------------------------------------
@dataclass
class RunResult:
    exit_code: int | None
    stdout: str
    stderr: str
    seconds: float
    timed_out: bool = False
    out_dir: str = ""  # workspace path, /out/<n>
    files: list[tuple[str, int]] = field(default_factory=list)
    error: str = ""  # the sandbox itself failed (no engine, no image...)

    def text(self) -> str:
        if self.error:
            return f"Error: {self.error}"
        if self.timed_out:
            head = f"Stopped after {self.seconds:.0f} s: the time limit"
        else:
            head = f"Exit code {self.exit_code} after {self.seconds:.1f} s"
        lines = [head]
        if self.files:
            shown = ", ".join(f"{name} ({_size(n)})" for name, n in self.files[:50])
            more = f" and {len(self.files) - 50} more" if len(self.files) > 50 else ""
            lines.append(f"Files written to {self.out_dir}/: {shown}{more}")
        else:
            lines.append(f"No files written to {self.out_dir}/.")
        lines.append("--- stdout ---")
        lines.append(self.stdout.rstrip() or "(empty)")
        if self.stderr.strip():
            lines.append("--- stderr ---")
            lines.append(self.stderr.rstrip())
        return "\n".join(lines)


def _size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / 1024 / 1024:.1f} MB"


def _cap(data: bytes) -> str:
    text = data.decode("utf-8", errors="replace")
    if len(text) > MAX_STREAM_CHARS:
        cut = len(text) - MAX_STREAM_CHARS
        text = text[:MAX_STREAM_CHARS] + f"\n… {cut:,} more characters (cut)"
    return text


def container_command(
    cfg: SandboxConfig, root: Path, out_rel: str, argv: list[str], name: str
) -> list[str]:
    """The ``podman run`` (or ``docker run``) command for one run."""
    exe = cfg.command or cfg.engine
    label = ",z" if cfg.engine == "podman" and cfg.selinux_relabel else ""
    cmd = [
        exe,
        "run",
        "--rm",
        f"--name={name}",
        "--pull=never",
        "--network=none",
        "--read-only",
        f"--tmpfs=/tmp:rw,size={cfg.tmp_mb}m,mode=1777",
        "--cap-drop=all",
        "--security-opt=no-new-privileges",
        f"--memory={cfg.memory_mb}m",
        f"--memory-swap={cfg.memory_mb}m",
        f"--cpus={cfg.cpus:g}",
        f"--pids-limit={cfg.pids_limit}",
        "--env=PYTHONDONTWRITEBYTECODE=1",
        "--env=PYTHONUNBUFFERED=1",
        "--env=HOME=/tmp",
        "--env=MPLCONFIGDIR=/tmp",
        f"--env=LUMINA_OUT=/{out_rel}",
        f"--workdir=/{out_rel}",
    ]
    if cfg.engine == "podman":
        cmd.append("--userns=keep-id")
    else:
        cmd.append(f"--user={os.getuid()}:{os.getgid()}")
    for sub in MOUNTS:
        src = root / sub
        if src.is_dir():
            cmd.append(f"--volume={src}:/{sub}:ro{label}")
    label_rw = ",z" if cfg.engine == "podman" and cfg.selinux_relabel else ""
    cmd.append(f"--volume={root / out_rel}:/{out_rel}:rw{label_rw}")
    cmd.append(cfg.image)
    cmd.extend(["python3", *argv])
    return cmd


def _process_argv(root: Path, argv: list[str]) -> list[str]:
    """For the process engine: workspace paths in the arguments become real paths."""
    out = []
    for a in argv:
        first = a.lstrip("/").split("/", 1)[0]
        if a.startswith("/") and (first in MOUNTS or first == "out"):
            out.append(str(root / a.lstrip("/")))
        else:
            out.append(a)
    return out


def run(
    cfg: SandboxConfig,
    root: Path,
    number: int,
    argv: list[str],
    timeout: int | None = None,
) -> RunResult:
    """Run ``python3 <argv>`` for tool call #number; output goes to /out/<number>/."""
    out_rel = f"out/{number}"
    out_dir = root / out_rel
    if out_dir.exists():
        shutil.rmtree(out_dir)  # a resumed or repeated call starts clean
    out_dir.mkdir(parents=True)
    limit = min(timeout or cfg.timeout_seconds, cfg.timeout_seconds)
    name = f"lumina-run-{uuid.uuid4().hex[:12]}"
    if cfg.engine == "process":
        if not process_allowed():
            return RunResult(None, "", "", 0, error="The process engine is off on this server.")
        cmd = [sys.executable, "-I", *_process_argv(root, argv)]
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(out_dir),
            "LUMINA_OUT": str(out_dir),
            "LUMINA_ROOT": str(root),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        cwd: Path | None = out_dir
    else:
        exe = cfg.command or cfg.engine
        if shutil.which(exe) is None:
            return RunResult(
                None,
                "",
                "",
                0,
                out_dir=f"/{out_rel}",
                error=f"The sandbox engine {exe!r} isn't installed on this server.",
            )
        cmd = container_command(cfg, root, out_rel, argv, name)
        env = None
        cwd = None
    started = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.run(  # noqa: S603  (fixed argv, no shell)
            cmd, capture_output=True, timeout=limit, cwd=cwd, env=env, check=False
        )
        code: int | None = proc.returncode
        stdout, stderr = proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        code = None
        stdout, stderr = exc.stdout or b"", exc.stderr or b""
        if cfg.engine != "process":
            subprocess.run(  # noqa: S603
                [cfg.command or cfg.engine, "kill", name], capture_output=True, check=False
            )
    seconds = time.monotonic() - started
    files = sorted(
        (str(p.relative_to(out_dir)), p.stat().st_size) for p in out_dir.rglob("*") if p.is_file()
    )
    result = RunResult(
        exit_code=code,
        stdout=_cap(stdout),
        stderr=_cap(stderr),
        seconds=seconds,
        timed_out=timed_out,
        out_dir=f"/{out_rel}",
        files=files,
    )
    if code == 125 and cfg.engine in ("podman", "docker") and not files:
        result.error = "The sandbox couldn't start the container (exit 125). " + (
            result.stderr.strip()[:500] or "Check the image name in LUMINA Admin."
        )
    return result


def missing(cfg: SandboxConfig) -> str:
    """What the sandbox lacks to run a script, or nothing. Quick, because it runs none: a test does
    (:func:`self_test`)."""
    if not cfg.on or cfg.engine == "process":
        return ""
    exe = cfg.command or cfg.engine
    if shutil.which(exe) is None:
        return f"The sandbox engine {exe!r} isn't installed on this server."
    try:
        found = subprocess.run(  # noqa: S603  (fixed argv, no shell)
            [exe, "image", "inspect", "--format", "{{.Id}}", cfg.image],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"{exe} doesn't answer: {type(exc).__name__}."
    if found.returncode == 0:
        return ""
    said = found.stderr.decode(errors="replace").strip().split("\n")[-1][:300]
    return f"{exe} can't find the image {cfg.image}. It says: {said or 'nothing'}"


SELF_TEST = """import sys, platform
print("python", sys.version.split()[0], platform.machine())
missing = []
for name in ("pandas", "numpy", "regex", "dateutil", "yaml", "can"):
    try:
        __import__(name)
    except Exception as exc:
        missing.append(f"{name} ({type(exc).__name__})")
print("libraries:", "all there" if not missing else "missing " + ", ".join(missing))
try:
    import socket
    socket.create_connection(("1.1.1.1", 53), timeout=3)
    print("network: REACHABLE (it should not be)")
except OSError:
    print("network: none")
try:
    open("/inputs/should-not-write", "w")
    print("inputs: WRITABLE (they should not be)")
except OSError:
    print("inputs: read-only")
import os
open(os.path.join(os.environ.get("LUMINA_OUT", "."), "ok.txt"), "w").write("ok")
print("output folder: writable")
"""


def self_test(cfg: SandboxConfig, home: Path) -> RunResult:
    """Run a small script that reports the Python version, the libraries, and whether the
    limits hold (no network, read-only inputs), in a scratch workspace."""
    root = home / "data" / "sandbox-test"
    if root.exists():
        shutil.rmtree(root)
    (root / "inputs").mkdir(parents=True)
    (root / "scripts" / "session").mkdir(parents=True)
    (root / "inputs" / "sample.log").write_text("12-10 08:02:11.402 I TEST: hello\n")
    (root / "scripts" / "session" / "self_test.py").write_text(SELF_TEST)
    try:
        return run(cfg, root, 1, ["/scripts/session/self_test.py"], timeout=120)
    finally:
        shutil.rmtree(root, ignore_errors=True)
