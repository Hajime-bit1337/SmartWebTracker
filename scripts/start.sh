#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
if [ -x .venv/bin/python ]; then
    PYTHON=.venv/bin/python
else
    PYTHON=python3
fi
export PYTHONPATH="$PWD/src"
exec "$PYTHON" -m smartwebtracker "$@"
