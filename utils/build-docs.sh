#!/usr/bin/env sh
set -eu

archify_dir="${1:-${ARCHIFY:-$HOME/.agents/skills/archify}}"
node "$archify_dir/bin/archify.mjs" finalize explainer docs/architecture.archify.md docs/architecture.html --json
rm -f docs/architecture.finalize*.json docs/architecture.delivery.json
