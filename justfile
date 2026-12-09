host := env_var_or_default("HOST", "0.0.0.0")
dev2_host := "192.168.4.2"
port := env_var_or_default("PORT", "0")
archify := env_var_or_default("ARCHIFY", env_var("HOME") / ".agents/skills/archify")

[private]
default:
    @just --list

# Install or refresh the regular tool from the primary main checkout
sync:
    ./utils/sync.sh

# Install optional Mermaid checker dependencies and Chromium
checker-setup:
    ./utils/checker-setup.sh

# Run docserve bound to all interfaces (0.0.0.0 by default)
serve *args:
    uv run docserve --bind {{host}} --port {{port}} {{args}}

# Run docserve bound to the dev2 LAN interface (192.168.4.2)
serve-dev2 *args:
    uv run docserve --bind {{dev2_host}} --port {{port}} {{args}}

# Run the Python unit test suite
test:
    uv run python -B -m unittest discover -s tests -v

# Run Mermaid checker tests (requires optional Playwright setup)
checker-test:
    uv run --extra check python -B -m unittest discover -s tests -p test_mermaid_check.py -v

# Run Playwright browser tests for viewer and navigation assets
browser-test:
    npm --prefix tools/serve-html-assets ci --no-audit --no-fund
    npm --prefix tools/serve-html-assets test

# Rebuild bundled frontend vendor assets and notices
assets:
    npm --prefix tools/serve-html-assets ci --no-audit --no-fund
    npm --prefix tools/serve-html-assets run build

# Rebuild the /architecture Archify explainer page
docs:
    ./utils/build-docs.sh "{{archify}}"

# Regenerate light and dark README Archify SVG diagrams
readme-diagrams:
    ./utils/readme-diagrams.sh "{{archify}}"

# Build sdist and wheel packages
build:
    uv build

# Run unit tests and package build checks
check: test build
