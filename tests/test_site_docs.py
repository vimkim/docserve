"""Verify /architecture, /api-docs, /openapi.json, footer links, and open-path endpoints."""

import base64
import hashlib
import json
from pathlib import Path
import re
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import test_serve_html as existing


ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
helper = existing.helper


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SiteDocsAndOpenPathTests(unittest.TestCase):
    server = existing.ServeHTML.server

    def opener(self):
        return build_opener(ProxyHandler({}), _NoRedirect())

    def test_openapi_spec_matches_api_routes_exactly(self):
        spec = json.loads((DOCS / "openapi.json").read_text(encoding="utf-8"))
        documented = {
            path: tuple(sorted(method for method in item if method in ("get", "post")))
            for path, item in spec["paths"].items()
        }
        expected = {path: tuple(sorted(methods)) for path, methods in helper.API_ROUTES.items()}
        self.assertEqual(documented, expected)

    def test_site_docs_theme_csp_footer_and_visit_skip(self):
        built = (DOCS / "architecture.html").read_text(encoding="utf-8")
        self.assertIn(helper.ARCHIFY_THEME_DEFAULT, built)
        expected_spec = json.loads((DOCS / "openapi.json").read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "readme.md").write_text("# Hello\n", encoding="utf-8")
            with self.server(root, "--bind", "127.0.0.1") as (_, urls, _):
                base = urls[0]
                client = self.opener()

                doc_headers = {"Accept": "text/html", "Sec-Fetch-Dest": "document"}
                with client.open(Request(base, headers=doc_headers), timeout=2) as response:
                    listing = response.read().decode("utf-8")
                footer = re.search(r'<footer class="site-footer">(.*?)</footer>\s*</body>', listing, re.DOTALL)
                self.assertIsNotNone(footer)
                self.assertEqual(
                    re.findall(r'<a href="([^"]+)">([^<]+)</a>', footer.group(1)),
                    [("/architecture", "Architecture"), ("/api-docs", "API Docs")],
                )
                self.assertIn('id="open-path-form"', listing)
                self.assertIn('id="open-path-input"', listing)
                self.assertIn('id="theme-toggle"', listing)

                with client.open(Request(base + "openapi.json", headers=doc_headers), timeout=2) as response:
                    self.assertTrue(response.headers["Content-Type"].startswith("application/json"))
                    self.assertEqual(json.load(response), expected_spec)

                with client.open(Request(base + "architecture", headers=doc_headers), timeout=2) as response:
                    arch = response.read().decode("utf-8")
                self.assertIn(helper.ARCHIFY_THEME_LIGHT, arch)
                self.assertNotIn(helper.ARCHIFY_THEME_DEFAULT, arch)

                with client.open(Request(base + "api-docs", headers=doc_headers), timeout=2) as response:
                    policy = response.headers["Content-Security-Policy"]
                    api_docs = response.read().decode("utf-8")
                self.assertIn("@scalar/api-reference@1.87.0/", api_docs)
                self.assertIn('integrity="sha384-', api_docs)
                inline = re.findall(r"<script>(.*?)</script>", api_docs, re.DOTALL)[-1]
                self.assertIn("darkMode: false", inline)
                self.assertIn("'/openapi.json'", inline)
                digest = base64.b64encode(hashlib.sha256(inline.encode()).digest()).decode()
                self.assertIn(f"'sha256-{digest}'", policy)

                for head_path in ("openapi.json", "architecture", "api-docs"):
                    with client.open(Request(base + head_path, method="HEAD"), timeout=2) as response:
                        self.assertEqual(response.status, 200)
                        self.assertEqual(response.read(), b"")

                with client.open(base + "__serve_html__/api/recent", timeout=2) as response:
                    recent = [entry["path"] for entry in json.load(response)["results"]]
                self.assertEqual(recent, [""])

    def test_open_path_api_and_redirect_endpoint(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "root"
            external = Path(temp) / "external"
            (root / "docs").mkdir(parents=True)
            external.mkdir()
            inside_file = root / "docs/note.md"
            inside_dir = root / "docs"
            outside_file = external / "outside.md"
            inside_file.write_text("# Note\n", encoding="utf-8")
            outside_file.write_text("# Outside\n", encoding="utf-8")

            with self.server(root, "--bind", "127.0.0.1") as (_, urls, _):
                base = urls[0]
                client = self.opener()

                with client.open(base + "__serve_html__/api/open?" + urlencode({"path": f"  {inside_file}  "})) as res:
                    data = json.load(res)
                self.assertEqual(data["url"], "/docs/note.md")
                self.assertEqual(data["kind"], "file")

                with client.open(base + "__serve_html__/api/open?" + urlencode({"path": str(inside_dir)})) as res:
                    data = json.load(res)
                self.assertEqual(data["url"], "/docs/")
                self.assertEqual(data["kind"], "directory")

                with client.open(base + "__serve_html__/api/open?" + urlencode({"path": f"file://{inside_file}"})) as res:
                    self.assertEqual(json.load(res)["url"], "/docs/note.md")

                with client.open(base + "__serve_html__/api/open?" + urlencode({"path": "note.md", "scope_url": "/docs/"})) as res:
                    self.assertEqual(json.load(res)["url"], "/docs/note.md")

                with client.open(base + "__serve_html__/api/open?" + urlencode({"path": str(outside_file)})) as res:
                    outside = json.load(res)
                self.assertTrue(outside["url"].startswith("/__docserve_fs__/auto-"))
                self.assertTrue(outside["url"].endswith("/outside.md"))

                try:
                    client.open(base + "__serve_html__/open?" + urlencode({"path": str(inside_file)}))
                except HTTPError as redirect:
                    self.assertEqual(redirect.code, 303)
                    self.assertEqual(redirect.headers["Location"], "/docs/note.md")
                    redirect.close()
                else:
                    self.fail("Expected 303 redirect from /__serve_html__/open")

                for bad, expected_code in (
                    ("", 400),
                    ("../escape", 400),
                    ("//server/share", 400),
                    ("bad\npath", 400),
                    (str(root / "missing.md"), 404),
                ):
                    with self.subTest(bad=bad), self.assertRaises(HTTPError) as caught:
                        client.open(base + "__serve_html__/api/open?" + urlencode({"path": bad}))
                    self.assertEqual(caught.exception.code, expected_code)
                    caught.exception.close()


if __name__ == "__main__":
    unittest.main()
