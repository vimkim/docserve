#!/usr/bin/env sh
set -eu

if [ ! -d .git ]; then
    echo "Run just sync from the primary checkout." >&2
    exit 1
fi
if [ "$(git branch --show-current)" != main ]; then
    echo "Run just sync from main." >&2
    exit 1
fi

tool_dir="$(uv tool dir)"
test -n "$tool_dir"

if [ -x "$tool_dir/docserve/bin/playwright" ]; then
    uv tool install --reinstall '.[check]'
    if [ -n "${SERVE_HTML_CHROMIUM_EXECUTABLE:-}" ] && [ -x "$SERVE_HTML_CHROMIUM_EXECUTABLE" ]; then
        echo "Using SERVE_HTML_CHROMIUM_EXECUTABLE=$SERVE_HTML_CHROMIUM_EXECUTABLE; skipping Chromium download."
    else
        "$tool_dir/docserve/bin/playwright" install chromium --only-shell
    fi
else
    uv tool install --reinstall .
fi
