#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD/src"
if [ -x .venv/bin/python ]; then
    exec .venv/bin/python scripts/showcase.py "$@"
fi
exec python3 scripts/showcase.py "$@"
