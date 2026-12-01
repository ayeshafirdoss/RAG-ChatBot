#!/bin/bash
set -euo pipefail

# Always run the API server using the user-owned virtualenv.
# The old ./venv may be root-owned and/or have incompatible wheels (e.g. NumPy X86_V2).

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PY="${ROOT_DIR}/venv-user/bin/python"

if [ ! -x "${VENV_PY}" ]; then
  echo "ERROR: venv-user not found. Create it with:"
  echo "  cd ${ROOT_DIR}"
  echo "  python3 -m venv venv-user"
  echo "  source venv-user/bin/activate"
  echo "  pip install -r requirements.txt"
  exit 1
fi

exec "${VENV_PY}" "${ROOT_DIR}/main.py"


