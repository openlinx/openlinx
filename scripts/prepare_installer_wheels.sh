#!/usr/bin/env bash
# Prepare the locked runtime dependencies for offline installs on disposable CI runners.
set -euo pipefail

: "${RUNNER_TEMP:?set RUNNER_TEMP to a temporary directory}"
uv sync --locked
uv export --locked --no-dev --no-emit-project --no-annotate \
    --format requirements.txt > "$RUNNER_TEMP/requirements.txt"
uv run --no-project --python "$(cat .python-version)" --with pip python -m pip download \
    --only-binary=:all: --require-hashes -r "$RUNNER_TEMP/requirements.txt" \
    -d "$RUNNER_TEMP/wheels"
