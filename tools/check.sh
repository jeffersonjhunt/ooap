#!/bin/sh
# tools/check.sh: the repository's check. Every tool's unit tests, the reference model's, and the vectors'
# self-check (the model makes the committed set again, and it must match byte for byte).
#
# It runs in the tools' virtualenv (README), so the tests that use mpmath run rather than skip: .venv/bin/python3,
# or the interpreter PYTHON names.
set -eu
cd "$(dirname "$0")/.."
if [ -n "${PYTHON:-}" ]; then
    py=$PYTHON
elif [ -x .venv/bin/python3 ]; then
    py=.venv/bin/python3
else
    echo "check.sh: no .venv here (README, \"Setting up\"), and PYTHON isn't set" >&2
    exit 1
fi
if ! "$py" -c 'import mpmath' 2>/dev/null; then
    echo "check.sh: $py has no mpmath; install tools/requirements.txt into it" >&2
    exit 1
fi
echo "== tools: unit tests"
"$py" -m unittest discover -s tools
echo "== ref: unit tests"
"$py" -m unittest discover -s ref -t .
echo "== vectors: the self-check"
"$py" -I tools/vecgen.py --check vectors
echo "check.sh: all passed"
