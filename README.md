<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/hero-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/hero-light.svg">
    <img src="./assets/readme/hero-light.svg" width="100%" alt="docserve: SSH and LAN HTML and Markdown preview server">
  </picture>
</p>

<p align="center"><strong>English</strong> · <a href="./README.ko.md">한국어</a> · <a href="./docs/guide.md">Command reference</a></p>

`docserve` serves HTML and Markdown documents from a remote SSH host over Tailscale, VPN, or LAN with one command. It chooses a memorable free port, bundles all rendering assets offline, and links nearby files from the enclosing Git repository.

> [!WARNING]
> **Development use only. Do not use docserve for production serving.**
> Passing a file or directory can expose its entire Git repository, including hidden or sensitive files.
> Absolute filesystem URLs can also read files and browse directories outside that root without extra flags.
> Any file readable by the server process can be exposed, including hidden or sensitive files.
> Symbolic links can expose files outside the serving directory.
> The server binds to all IPv4 interfaces by default and has no authentication or TLS.
> Anyone who can reach the server may read the served files. Use only on trusted development networks.
> Use `--bind 127.0.0.1` with an SSH tunnel for local access. `-d` chooses the main directory and does not restrict absolute filesystem access.

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/how-it-works-light.svg">
    <img src="./assets/readme/how-it-works-light.svg" width="100%" alt="docserve architecture: CLI, HTTP handler, DocumentRoots, Finder, VisitHistory, and GitCompare">
  </picture>
</p>

`docserve` resolves a target file or directory to its Git root, discovers active IPv4 addresses via `ip -j address show`, and starts `ThreadingHTTPServer` on an open four-digit port. `PreviewHTTPRequestHandler` serves directory listings with an inline paste-to-open bar, renders Markdown with bundled `marked`, `katex`, and `mermaid`, wraps HTML pages in a sandboxed navigation shell, and exposes search, recent visit, and Git diff APIs. When the server is running, open `/architecture` for the live explainer and `/api-docs` for the interactive OpenAPI 3.1 reference.

## Quickstart

Install [uv](https://docs.astral.sh/uv/) and [just](https://github.com/casey/just), clone the repository, and install the CLI tools:

```sh
git clone https://github.com/vimkim/docserve.git ~/gh/docserve
cd ~/gh/docserve
just sync
```

Run `just sync` from the primary `main` checkout after source updates so `docserve`, `html-serve`, and `md-serve` run from a regular `uv` tool install independent of `.venv`. Run `just --choose` to pick interactive project tasks such as `serve`, `serve-dev2`, `test`, and `build`.

Serve the current directory, a Markdown file, or an HTML report:

```sh
docserve                     # Browse the current directory
docserve docs/review.md      # Read Markdown, with its Git project as the root
docserve output/report.html  # Open HTML with its surrounding assets
```

## Proof

Running `docserve docs/review.md` on a host with Tailscale prints direct root and document links and keeps running until you press **Ctrl+C**:

```text
Serving /home/vimkim/gh/app on port 7777

Then open from your PC:

Root directory:
- http://100.64.0.12:7777/ — Tailscale

Selected path:
- http://100.64.0.12:7777/docs/review.md — Tailscale

Press **Ctrl+C** in the SSH terminal when finished.
```

## Usage and configuration

- **Inline paste-to-open.** Every directory listing shows the **Open a path** input at the top. Pasting a server path, relative path, or `file:///` URI navigates immediately without clicking a submit button, mounting external Git or directory roots under `/__docserve_fs__/` when needed.
- **Directory listings and viewers.** Click **Title**, **Created**, or **Modified** headers to sort entries. Document pages include a top banner, a **Directory listing** drawer, **Compact view** floating controls, **Compare with previous Git version**, **Open standalone**, and a light-default **Dark mode** toggle stored in `localStorage`.
- **Search and recent history.** **Find files**, **Find contents**, **Find directories**, **Recently visited**, and **Recently updated** search the serving root or current directory using `fd` (or `find` for `Recently updated`) and `rg`. Run `docserve-recent .` (or `--json`) in a terminal for the same `Recently updated` scan.
- **Mermaid syntax and render checks.** Install optional headless Chromium support with `just checker-setup`, then run `docserve-check mermaid document.md --render --json`. Later `just sync` runs keep checker support installed.
- **Root documentation.** Every directory listing footer links to `/architecture` (Archify explainer in light theme) and `/api-docs` (Scalar UI backed by `/openapi.json`).

Detailed flags and behavior live in [`docs/guide.md`](docs/guide.md):

- [Paths, Git roots, and directory browsing](docs/guide.md#paths-and-file-selection)
- [Document navigation](docs/guide.md#document-navigation)
- [Finding and revisiting paths](docs/guide.md#finding-and-revisiting-paths)
- [Markdown, Mermaid, math, and themes](docs/guide.md#markdown-preview)
- [Ports, network addresses, and server options](docs/guide.md#server-options)
- [Source and installation](docs/guide.md#source-and-installation)

## Development and license

Serving requires **Python 3.10+** and Linux **iproute2** (`ip`). The Python runtime has no third-party dependencies; Node and npm are used only to rebuild bundled vendor assets and run Playwright browser tests.

| Task | Command | Notes |
| --- | --- | --- |
| Run unit tests | `just test` | Runs `unittest` across `tests/` |
| Run browser tests | `just browser-test` | Runs Playwright assertions in `tests/test_serve_html_browser.mjs` |
| Run Mermaid checker tests | `just checker-test` | Requires `docserve[check]` and Chromium |
| Rebuild frontend vendor bundle | `just assets` | Rebuilds `src/html_serve/assets/vendor/` via `esbuild` |
| Rebuild `/architecture` explainer | `just docs` | Renders `docs/architecture.archify.md` to `docs/architecture.html` |
| Regenerate README diagrams | `just readme-diagrams` | Exports `assets/readme/how-it-works-{light,dark}.svg` |
| Build sdist and wheel | `just build` | Stamps UTC `build-time.txt` and bundles `site-docs` |

See [`docs/guide.md`](docs/guide.md) and [`GLOSSARY.md`](GLOSSARY.md) for terminology and packaging checks.
