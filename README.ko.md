<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/hero-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/hero-light.svg">
    <img src="./assets/readme/hero-light.svg" width="100%" alt="docserve: SSH와 LAN 환경용 HTML 및 Markdown 미리보기 서버">
  </picture>
</p>

<p align="center"><a href="./README.md">English</a> · <strong>한국어</strong> · <a href="./docs/guide.md">명령어 가이드 (English)</a></p>

`docserve`는 원격 SSH 서버에 있는 HTML과 Markdown 문서를 명령 하나로 Tailscale, VPN, LAN에서 열어 주는 도구입니다. 비어 있는 4자리 포트를 자동으로 잡고, 렌더링 에셋을 로컬 번들에 담아 CDN 없이 동작하며, 문서가 속한 Git 저장소의 주변 파일까지 함께 보여 줍니다.

> [!WARNING]
> **개발 용도로만 사용하세요. 프로덕션 서비스에는 사용하지 마세요.**
> 파일이나 디렉터리를 지정하면 숨김 파일과 민감한 파일을 포함한 Git 저장소 전체가 노출될 수 있습니다.
> 절대 파일시스템 URL은 별도 옵션 없이 서빙 루트 밖의 파일과 디렉터리에도 접근할 수 있습니다.
> 서버 프로세스가 읽을 수 있는 파일은 숨김 파일과 민감한 파일을 포함해 노출될 수 있습니다.
> 심볼릭 링크를 따라 서빙 디렉터리 밖의 파일도 노출될 수 있습니다.
> 기본적으로 모든 IPv4 인터페이스에서 접속을 받으며, 인증이나 TLS를 제공하지 않습니다.
> 서버에 접속할 수 있는 사람은 서빙 중인 파일을 읽을 수 있으므로 신뢰할 수 있는 개발 네트워크에서만 사용하세요.
> 로컬 접근에는 `--bind 127.0.0.1`로 실행한 뒤 SSH 터널로 접속하세요. `-d`는 주 디렉터리를 지정하며 절대 경로 접근을 제한하지 않습니다.

## 동작 방식

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/how-it-works-light.svg">
    <img src="./assets/readme/how-it-works-light.svg" width="100%" alt="docserve 아키텍처: CLI, HTTP 핸들러, DocumentRoots, Finder, VisitHistory, GitCompare">
  </picture>
</p>

`docserve`는 지정한 파일이나 디렉터리의 Git 루트를 찾고, `ip -j address show`로 활성 IPv4 주소를 수집한 뒤 빈 4자리 포트에서 `ThreadingHTTPServer`를 실행합니다. `PreviewHTTPRequestHandler`는 바로 붙여넣어 여는 경로 입력창이 포함된 디렉터리 목록과 함께, 번들된 `marked`·`katex`·`mermaid` 기반 Markdown 뷰어, 샌드박스 HTML 뷰어, 검색·방문 기록·Git 비교 API를 제공합니다. 서버가 실행 중일 때 `/architecture`에서 아키텍처 설명 페이지를, `/api-docs`에서 대화형 OpenAPI 3.1 문서를 열 수 있습니다.

## 빠른 시작

[uv](https://docs.astral.sh/uv/)와 [just](https://github.com/casey/just)를 설치한 뒤 저장소를 복제하고 CLI 도구를 설치하세요.

```sh
git clone https://github.com/vimkim/docserve.git ~/gh/docserve
cd ~/gh/docserve
just sync
```

소스를 바꾼 뒤에는 기본 `main` 체크아웃에서 `just sync`를 실행해 `docserve`, `html-serve`, `md-serve`가 `.venv`와 무관한 일반 `uv` 도구로 설치되도록 유지하세요. `just --choose`를 실행하면 `serve`, `serve-dev2`, `test`, `build` 같은 작업을 바로 골라 실행할 수 있습니다.

현재 디렉터리, Markdown 파일, 또는 HTML 보고서를 여는 기본 명령입니다.

```sh
docserve                     # Browse the current directory
docserve docs/review.md      # Read Markdown, with its Git project as the root
docserve output/report.html  # Open HTML with its surrounding assets
```

## 실행 예시

Tailscale이 켜진 서버에서 `docserve docs/review.md`를 실행하면 루트와 선택한 문서 주소가 바로 출력되며, **Ctrl+C**를 누를 때까지 서버가 유지됩니다.

```text
Serving /home/vimkim/gh/app on port 7777

Then open from your PC:

Root directory:
- http://100.64.0.12:7777/ — Tailscale

Selected path:
- http://100.64.0.12:7777/docs/review.md — Tailscale

Press **Ctrl+C** in the SSH terminal when finished.
```

## 사용법과 주요 기능

- **붙여넣기 즉시 열기.** 모든 디렉터리 목록 상단에 **Open a path** 입력창이 바로 보입니다. 서버 절대 경로, 상대 경로, `file:///` URI를 붙여넣으면 버튼을 누르지 않아도 즉시 이동하며, 필요할 때 외부 Git 루트나 디렉터리를 `/__docserve_fs__/` 아래에 자동 마운트합니다.
- **디렉터리 목록과 문서 뷰어.** **Title**, **Created**, **Modified** 헤더를 눌러 정렬할 수 있습니다. 문서 화면에는 상단 배너, **Directory listing** 서랍, **Compact view** 플로팅 컨트롤, **Compare with previous Git version**, **Open standalone**, 그리고 `localStorage`에 저장되는 라이트 기본 **Dark mode** 전환 버튼이 있습니다.
- **검색과 최근 기록.** **Find files**, **Find contents**, **Find directories**, **Recently visited**, **Recently updated**가 서빙 루트나 현재 디렉터리를 탐색합니다(`fd` 또는 `find`, 본문·파일명 필터에는 `rg` 사용). 터미널에서는 `docserve-recent .`(또는 `--json`)으로 같은 `Recently updated` 스캔을 실행할 수 있습니다.
- **Mermaid 문법·렌더 검사.** `just checker-setup`으로 선택형 헤드리스 Chromium 검사를 설치한 뒤 `docserve-check mermaid document.md --render --json`을 실행하세요. 이후 `just sync`를 다시 실행해도 검사 지원이 유지됩니다.
- **아키텍처와 API 문서.** 모든 디렉터리 목록 바닥글에서 `/architecture`(라이트 테마 Archify 설명 페이지)와 `/api-docs`(`/openapi.json` 기반 Scalar UI)로 이동할 수 있습니다.

자세한 옵션과 동작은 [`docs/guide.md`](docs/guide.md)(영어)에 정리되어 있습니다.

- [경로 지정, Git 루트 탐색, 디렉터리 둘러보기](docs/guide.md#paths-and-file-selection)
- [문서 탐색 컨트롤](docs/guide.md#document-navigation)
- [검색과 최근 방문 기록](docs/guide.md#finding-and-revisiting-paths)
- [Markdown, Mermaid, 수식, 테마](docs/guide.md#markdown-preview)
- [포트, 네트워크 주소, 서버 옵션](docs/guide.md#server-options)
- [소스와 설치 구조](docs/guide.md#source-and-installation)

## 개발 및 라이선스

서빙 실행에는 **Python 3.10+**과 Linux **iproute2**(`ip`)가 필요합니다. Python 런타임 의존성은 없으며, Node와 npm은 번들 프런트엔드 에셋 빌드와 Playwright 브라우저 테스트에만 사용합니다.

| 작업 | 명령 | 설명 |
| --- | --- | --- |
| 단위 테스트 실행 | `just test` | `tests/` 전체 `unittest` 실행 |
| 브라우저 테스트 실행 | `just browser-test` | `tests/test_serve_html_browser.mjs` Playwright 검증 |
| Mermaid 체커 테스트 | `just checker-test` | `docserve[check]` 및 Chromium 필요 |
| 프런트엔드 벤더 번들 재빌드 | `just assets` | `esbuild`로 `src/html_serve/assets/vendor/` 갱신 |
| `/architecture` 페이지 재빌드 | `just docs` | `docs/architecture.archify.md`를 `docs/architecture.html`로 빌드 |
| README 다이어그램 재생성 | `just readme-diagrams` | `assets/readme/how-it-works-{light,dark}.svg` 내보내기 |
| sdist 및 wheel 빌드 | `just build` | UTC `build-time.txt`와 `site-docs`를 포함해 패키징 |

용어 정의와 패키징 검증 규칙은 [`docs/guide.md`](docs/guide.md)와 [`GLOSSARY.md`](GLOSSARY.md)를 참고하세요.
