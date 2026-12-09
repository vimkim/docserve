# How docserve serves local files over SSH and LAN {#docserve-architecture}

`docserve` runs a standard-library Python HTTP server on a free four-digit port. It mounts Git or directory roots on demand and bundles all Markdown, math, and Mermaid browser assets offline in one wheel.

- The CLI resolves the target path to its enclosing Git root and detects Tailscale, VPN, or LAN IPv4 addresses via `ip -j address show`.
- `PreviewHTTPRequestHandler` routes directory listings, wrapped HTML previews, sanitized Markdown viewers, Git comparisons, and `/__serve_html__/api/*` JSON endpoints.
- `DocumentRoots` maps primary, `--allow-root`, and automatic `/__docserve_fs__/auto-*` roots without mutating the primary URL tree.
- Native `fd`, `rg`, and `find` scanners back file, content, and recent-update searches alongside per-root JSON visit history.

@answer scope="docserve 0.1.0 · Python 3.10+ stdlib server · offline browser bundle"
@meta locale=en

## Request routing and components {#components}

@architecture id=docserve-system title="docserve runtime components"
| role frontend | Browser UI |
| role backend | Python Server |
| role database | Host Tools & Cache |
| browser | Browser Viewer & Listing | frontend |
| handler | PreviewHTTPRequestHandler | backend |
| roots | DocumentRoots | backend |
| finder | Finder | backend |
| history | VisitHistory | backend |
| git | GitCompare | backend |
| disk | Filesystem & Visit Cache | database |
| cli_tools | fd, rg, find, git | database |
| browser > handler | HTTP & JSON API |
| handler > roots | resolve URL or path |
| handler > finder | search & preview |
| handler > history | record & read visits |
| handler > git | history & blobs |
| finder > cli_tools | bounded NUL scan |
| history > disk | flock + os.replace |
| roots > disk | read files & dirs |

@steps id=component-steps
| step-browser | Browser Viewer & Listing | Renders directory tables, inline paste-to-open bar, Finder dialog, and Markdown or sandboxed HTML panes with light theme by default. | docserve-system | browser |
| step-handler | PreviewHTTPRequestHandler | Dispatches document requests, wrapped HTML iframes, `/__serve_html__/api/*` JSON routes, `/architecture`, `/api-docs`, and `/openapi.json`. | docserve-system | handler |
| step-roots | DocumentRoots | Tracks primary, explicit `--allow-root`, and automatic base64-encoded `/__docserve_fs__/auto-*` roots while rejecting symlink escapes. | docserve-system | roots |
| step-finder | Finder | Runs deadline-bounded `fd`, `rg`, and `find` scans with `docserve.ignore` root pruning and UTF-8 line previews. | docserve-system | finder |
| step-history | VisitHistory | Persists up to 100 visited paths per resolved root in `~/.cache/html-serve/visits/<sha256>.json` with file locking and atomic replacement. | docserve-system | history |
| step-git | GitCompare | Reads up to 100 first-parent revisions and serves historical blobs under `/__serve_html__/git/` for rendered diff comparison. | docserve-system | git |

## Open-a-path and navigation flow {#navigation-flow}

Pasting a server path into the directory listing input triggers immediate resolution before form submission, turning an absolute, relative, or `file:///` path into a browsable URL.

@sequence id=open-path-sequence title="Paste-to-open and visit recording"
| actor browser | Browser | frontend |
| actor server | PreviewHTTPRequestHandler | backend |
| actor roots | DocumentRoots | backend |
| actor history | VisitHistory | backend |
| browser | server | GET /__serve_html__/api/open?path=... |
| server | roots | resolve_open_path() |
| roots | server | primary or /__docserve_fs__/auto-... URL | return |
| server | browser | 200 JSON {url, kind, server_path} | return |
| browser | server | GET target URL | emphasis |
| server | history | record() on document navigation |
| server | browser | 200 HTML viewer or directory listing | return |

@steps id=open-path-steps
| seq-browser | Browser | The `paste` listener reads the clipboard text, updates `#open-path-input`, and requests `/__serve_html__/api/open` immediately without requiring a button click. | open-path-sequence | browser |
| seq-server | PreviewHTTPRequestHandler | `resolve_open_path()` normalizes `file:///` URIs, rejects control characters and `..` segments, and handles `/__serve_html__/open` as a `303` fallback when scripts are disabled. | open-path-sequence | server |
| seq-roots | DocumentRoots | Paths inside the primary root map to relative URLs; external paths mount a new automatic Git or parent directory root under `/__docserve_fs__/`. | open-path-sequence | roots |
| seq-history | VisitHistory | `end_headers()` records completed `GET` document navigations, skipping embedded frames, supporting assets, `/architecture`, `/api-docs`, and `/openapi.json`. | open-path-sequence | history |

## Endpoints and offline asset bundle {#endpoints}

| Route | Purpose | Theme or Format |
| --- | --- | --- |
| `/` and `/<path>` | Directory listings, wrapped HTML, Markdown viewer | Light default, opt-in `data-theme="dark"` |
| `/__docserve_fs__/<id>/` | Automatic or `--allow-root` mounted trees | Shares primary navigation and history isolation |
| `/__serve_html__/api/*` | Search, preview, recent, directory, path, open, git-history, visit | JSON (`Cache-Control: no-store`) |
| `/architecture` and `/api-docs` | Archify explainer and pinned Scalar OpenAPI 3.1 reference | Light theme forced by default |

@facts id=packaging-facts
| Python runtime dependencies | None (Python 3.10+ standard library and Linux `ip`) |
| Bundled frontend libraries | `marked`, `dompurify`, `katex`, `mermaid`, `github-markdown-css` via `esbuild` |
| Wheel extras stamped at build | `build-time.txt` UTC stamp plus `architecture.html` and `openapi.json` |
| Optional Mermaid CLI checker | `docserve-check mermaid` (`docserve[check]` with Playwright) |
