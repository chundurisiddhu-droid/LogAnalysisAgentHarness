"""Build a LUMINA release zip for a server without internet access.

    python deploy/release/build.py            # from the repository root

Produces ``dist/lumina-<version>-linux-x86_64.zip`` holding one folder,
``lumina-<version>/``, with:

    VERSION          the release version
    INSTALL.md       first install, upgrade and rollback steps
    install.sh       creates ./venv from ./wheels, offline
    lumina.service   systemd unit (install once; it runs whatever "current" points to)
    sandbox/         Containerfile and build script of the Python sandbox image (phase 6)
    wheels/          LUMINA (with the web app inside) and every dependency

The release holds code only. All data lives in the central folder (LUMINA_HOME).
Needs Node 22 and Python 3.12 with pip on the build machine.
"""

import argparse
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"

# Linux x86_64 wheels that run on RHEL 8 and 9 (glibc 2.28+), for CPython 3.12.
LINUX_PLATFORMS = [
    "manylinux2014_x86_64",
    "manylinux_2_17_x86_64",
    "manylinux_2_28_x86_64",
]


def run(cmd: list[str], cwd: Path) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


def version() -> str:
    text = (BACKEND / "lumina" / "__init__.py").read_text()
    match = re.search(r'__version__ = "([^"]+)"', text)
    if not match:
        raise SystemExit("Couldn't read __version__ from backend/lumina/__init__.py")
    return match.group(1)


def build_web(skip_npm_ci: bool) -> None:
    npm = shutil.which("npm") or "npm"
    if not skip_npm_ci:
        run([npm, "ci", "--no-audit", "--no-fund"], FRONTEND)
    run([npm, "run", "build"], FRONTEND)
    target = BACKEND / "lumina" / "web"
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(FRONTEND / "dist", target)


def build_wheels(out: Path) -> None:
    out.mkdir(parents=True)
    pip = [sys.executable, "-m", "pip"]
    run([*pip, "wheel", "--no-deps", "--wheel-dir", str(out), str(BACKEND)], ROOT)
    lumina_wheel = next(out.glob("lumina-*.whl"))
    platforms = [arg for p in LINUX_PLATFORMS for arg in ("--platform", p)]
    run(
        [
            *pip,
            "download",
            "--only-binary=:all:",
            *platforms,
            "--python-version",
            "3.12",
            "--implementation",
            "cp",
            "--abi",
            "cp312",
            "--dest",
            str(out),
            str(lumina_wheel),
        ],
        ROOT,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skip-npm-ci", action="store_true", help="Reuse frontend/node_modules")
    args = parser.parse_args()

    ver = version()
    name = f"lumina-{ver}"
    stage = ROOT / "build" / name
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)

    build_web(args.skip_npm_ci)
    build_wheels(stage / "wheels")
    (stage / "VERSION").write_text(ver + "\n")
    for file in ("install.sh", "lumina.service", "INSTALL.md"):
        shutil.copy2(HERE / file, stage / file)
    (stage / "install.sh").chmod(0o755)
    shutil.copytree(ROOT / "deploy" / "sandbox", stage / "sandbox")

    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    archive = dist / f"{name}-linux-x86_64.zip"
    archive.unlink(missing_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(stage.rglob("*")):
            zf.write(path, path.relative_to(stage.parent))  # keeps file modes (install.sh)
    size_mb = archive.stat().st_size / 1_000_000
    print(f"\nRelease ready: {archive} ({size_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
