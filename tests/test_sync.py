"""Verify just sync and checker-setup behavior in isolated temp repositories."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
JUST = shutil.which("just")
GIT = shutil.which("git")

UV_STUB = """#!/bin/sh
set -eu
printf 'uv %s\\n' "$*" >> "$TEST_LOG"
case "${1:-}" in
    tool)
        case "${2:-}" in
            dir)
                printf '%s\\n' "$TEST_TOOL_DIR"
                ;;
            install)
                if [ "${4:-}" = ".[check]" ]; then
                    mkdir -p "$TEST_TOOL_DIR/docserve/bin"
                    cat > "$TEST_TOOL_DIR/docserve/bin/playwright" <<'PW'
#!/bin/sh
set -eu
printf 'playwright %s\\n' "$*" >> "$TEST_LOG"
PW
                    chmod +x "$TEST_TOOL_DIR/docserve/bin/playwright"
                fi
                ;;
        esac
        ;;
esac
"""


@unittest.skipUnless(JUST and GIT, "just and git are required for justfile sync tests")
class JustSyncTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        shutil.copy2(ROOT / "justfile", self.repo / "justfile")
        shutil.copytree(ROOT / "utils", self.repo / "utils")
        self.tool_dir = self.root / "tools"
        self.tool_dir.mkdir()
        self.stub_bin = self.root / "bin"
        self.stub_bin.mkdir()
        self.log_file = self.root / "calls.log"
        self.log_file.write_text("", encoding="utf-8")

        uv_stub = self.stub_bin / "uv"
        uv_stub.write_text(UV_STUB, encoding="utf-8")
        uv_stub.chmod(0o755)

        self.init_git_repo(self.repo, branch="main")

    def init_git_repo(self, directory, branch="main"):
        self.git(directory, "init", "-b", branch)
        self.git(directory, "config", "user.name", "Test User")
        self.git(directory, "config", "user.email", "test@example.com")
        self.git(directory, "add", "justfile", "utils")
        self.git(directory, "commit", "-m", "init")

    def git(self, cwd, *args):
        result = subprocess.run(
            [GIT, "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def run_just(self, cwd, recipe, extra_env=None):
        env = dict(os.environ)
        env.pop("SERVE_HTML_CHROMIUM_EXECUTABLE", None)
        if extra_env:
            env.update(extra_env)
        env["PATH"] = f"{self.stub_bin}:{env.get('PATH', '')}"
        env["TEST_TOOL_DIR"] = str(self.tool_dir)
        env["TEST_LOG"] = str(self.log_file)
        return subprocess.run(
            [JUST, "--justfile", str(cwd / "justfile"), "--working-directory", str(cwd), recipe],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def read_calls(self):
        return self.log_file.read_text(encoding="utf-8").splitlines()

    def test_sync_serving_only_when_playwright_absent(self):
        result = self.run_just(self.repo, "sync")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            self.read_calls(),
            ["uv tool dir", "uv tool install --reinstall ."],
        )

    def test_sync_preserves_checker_when_playwright_present(self):
        pw_bin = self.tool_dir / "docserve/bin"
        pw_bin.mkdir(parents=True)
        pw = pw_bin / "playwright"
        pw.write_text("#!/bin/sh\nprintf 'playwright %s\\n' \"$*\" >> \"$TEST_LOG\"\n", encoding="utf-8")
        pw.chmod(0o755)

        result = self.run_just(self.repo, "sync")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            self.read_calls(),
            [
                "uv tool dir",
                "uv tool install --reinstall .[check]",
                "playwright install chromium --only-shell",
            ],
        )

    def test_checker_setup_installs_extra_and_chromium(self):
        result = self.run_just(self.repo, "checker-setup")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(
            self.read_calls(),
            [
                "uv tool install --reinstall .[check]",
                "uv tool dir",
                "playwright install chromium --only-shell",
            ],
        )

    def make_fake_chrome(self, name="chrome", executable=True):
        chrome = self.root / name
        chrome.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        chrome.chmod(0o755 if executable else 0o644)
        return chrome

    def test_sync_skips_chromium_download_when_shared_executable_set(self):
        pw_bin = self.tool_dir / "docserve/bin"
        pw_bin.mkdir(parents=True)
        pw = pw_bin / "playwright"
        pw.write_text("#!/bin/sh\nprintf 'playwright %s\\n' \"$*\" >> \"$TEST_LOG\"\n", encoding="utf-8")
        pw.chmod(0o755)
        chrome = self.make_fake_chrome()

        result = self.run_just(
            self.repo,
            "sync",
            extra_env={"SERVE_HTML_CHROMIUM_EXECUTABLE": str(chrome)},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("skipping Chromium download", result.stdout)
        self.assertEqual(
            self.read_calls(),
            [
                "uv tool dir",
                "uv tool install --reinstall .[check]",
            ],
        )

    def test_checker_setup_skips_chromium_download_when_shared_executable_set(self):
        chrome = self.make_fake_chrome()
        result = self.run_just(
            self.repo,
            "checker-setup",
            extra_env={"SERVE_HTML_CHROMIUM_EXECUTABLE": str(chrome)},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("skipping Chromium download", result.stdout)
        self.assertEqual(
            self.read_calls(),
            [
                "uv tool install --reinstall .[check]",
                "uv tool dir",
            ],
        )

    def test_checker_setup_downloads_chromium_when_executable_env_invalid(self):
        missing = self.root / "does-not-exist"
        result_missing = self.run_just(
            self.repo,
            "checker-setup",
            extra_env={"SERVE_HTML_CHROMIUM_EXECUTABLE": str(missing)},
        )
        self.assertEqual(result_missing.returncode, 0, result_missing.stdout + result_missing.stderr)

        non_exec = self.make_fake_chrome(name="non-exec-chrome", executable=False)
        result_non_exec = self.run_just(
            self.repo,
            "checker-setup",
            extra_env={"SERVE_HTML_CHROMIUM_EXECUTABLE": str(non_exec)},
        )
        self.assertEqual(result_non_exec.returncode, 0, result_non_exec.stdout + result_non_exec.stderr)

        self.assertEqual(
            self.read_calls(),
            [
                "uv tool install --reinstall .[check]",
                "uv tool dir",
                "playwright install chromium --only-shell",
                "uv tool install --reinstall .[check]",
                "uv tool dir",
                "playwright install chromium --only-shell",
            ],
        )

    def test_guards_reject_non_main_branch_and_linked_worktree(self):
        self.git(self.repo, "checkout", "-b", "topic")
        branch_result = self.run_just(self.repo, "sync")
        self.assertNotEqual(branch_result.returncode, 0)
        self.assertIn("Run just sync from main.", branch_result.stderr)
        self.assertEqual(self.read_calls(), [])

        self.git(self.repo, "checkout", "main")
        worktree = self.root / "linked-wt"
        self.git(self.repo, "worktree", "add", str(worktree), "-b", "wt-branch", "main")
        wt_result = self.run_just(worktree, "sync")
        self.assertNotEqual(wt_result.returncode, 0)
        self.assertIn("Run just sync from the primary checkout.", wt_result.stderr)
        self.assertEqual(self.read_calls(), [])


if __name__ == "__main__":
    unittest.main()
