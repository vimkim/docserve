#!/usr/bin/env sh
set -eu

if [ ! -d .git ]; then
    echo "Run just checker-setup from the primary checkout." >&2
    exit 1
fi
if [ "$(git branch --show-current)" != main ]; then
    echo "Run just checker-setup from main." >&2
    exit 1
fi

uv tool install --reinstall '.[check]'
tool_dir="$(uv tool dir)"
test -n "$tool_dir"

if [ -n "${SERVE_HTML_CHROMIUM_EXECUTABLE:-}" ] && [ -x "$SERVE_HTML_CHROMIUM_EXECUTABLE" ]; then
    echo "Using SERVE_HTML_CHROMIUM_EXECUTABLE=$SERVE_HTML_CHROMIUM_EXECUTABLE; skipping Chromium download."
else
    "$tool_dir/docserve/bin/playwright" install chromium --only-shell
fi
