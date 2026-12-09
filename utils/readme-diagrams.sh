#!/usr/bin/env sh
set -eu

archify_dir="${1:-${ARCHIFY:-$HOME/.agents/skills/archify}}"
tmp_dir="$(mktemp -d)"
cleanup() {
    rm -rf "${tmp_dir:?}" .archify
    rm -f assets/readme/source/*.finalize*.json assets/readme/source/*.delivery.json
}
trap cleanup EXIT

node "$archify_dir/bin/archify.mjs" finalize architecture assets/readme/source/how-it-works.json "$tmp_dir/how-it-works.html" --repo-root . --quality showcase --json
rm -f assets/readme/how-it-works-light.svg assets/readme/how-it-works-dark.svg
node "$archify_dir/bin/export-svg.mjs" "$tmp_dir/how-it-works.html" assets/readme/how-it-works-light.svg light
node "$archify_dir/bin/export-svg.mjs" "$tmp_dir/how-it-works.html" assets/readme/how-it-works-dark.svg dark
