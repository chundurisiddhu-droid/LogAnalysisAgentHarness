#!/usr/bin/env bash
# Installs this LUMINA release into ./venv inside its own folder, offline, from ./wheels.
# Run it once after unpacking, before pointing "current" at this folder.
# Don't rename or move the folder afterwards: the venv remembers its path.
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3.12}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "Python 3.12 is needed. On RHEL: sudo dnf install python3.12" >&2
  exit 1
fi

if [ -d venv ]; then
  echo "This release is already installed (./venv exists). Delete ./venv to reinstall." >&2
  exit 1
fi

"$PYTHON" -m venv venv
./venv/bin/python -m pip install --quiet --no-index --find-links wheels lumina

echo "Installed LUMINA $(./venv/bin/lumina --version) in $(pwd)"
echo "Next: see INSTALL.md (upgrade: stop the service, migrate, switch 'current', start)."
