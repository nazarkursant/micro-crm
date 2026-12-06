#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"

if [[ ! -x .venv/bin/python ]]; then
    python3 -m venv .venv
fi
if ! cmp -s app/requirements.txt .venv/.propagenza-requirements; then
    echo "Installing the Library's Python packages. The first setup needs internet access."
    if [[ -n ${PROPAGENZA_WHEELHOUSE:-} ]]; then
        .venv/bin/python -m pip install --disable-pip-version-check --no-index --find-links "$PROPAGENZA_WHEELHOUSE" -r app/requirements.txt
    else
        .venv/bin/python -m pip install --disable-pip-version-check -r app/requirements.txt
    fi
    cp app/requirements.txt .venv/.propagenza-requirements
fi

exec .venv/bin/python -m app.server "$@"
