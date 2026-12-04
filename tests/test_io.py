import contextlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import agent_session_digest as digest
from test_digest import CLI, response, write_records


class InputOutputTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or CLI.parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.src = self.root / "source with spaces"
        self.src.mkdir()
        self.out = self.root / "parts"

    def run_cli(self, *args, search_path=None):
        environment = {
            "PATH": search_path if search_path is not None else os.environ.get("PATH", os.defpath),
            "HOME": str(self.root), "TMPDIR": str(self.root), "PYTHONUTF8": "1",
        }
        return subprocess.run(
            [sys.executable, "-B", str(CLI), "--tool", "codex", "--src", str(self.src),
             "--out", str(self.out), *args],
            cwd=self.root, env=environment, text=True, capture_output=True, timeout=30,
        )

    def test_unresolvable_home_path_is_an_input_error(self):
        for option in ("--out", "--src"):
            with self.subTest(option=option):
                result = self.run_cli(option, "~" + "missing-fixture-account-314/parts")
                self.assertEqual(result.returncode, 1)
                self.assertIn("Error", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    @unittest.skipUnless(shutil.which("zstdcat"), "needs zstdcat")
    def test_invalid_compressed_file_is_not_read_as_plaintext(self):
        record = response("message", role="user", content="Invalid compressed fixture")
        write_records(self.src / "invalid.jsonl.zst", [record])
        write_records(self.src / "valid.jsonl", [response("message", role="user", content="Valid fixture")])
        result = self.run_cli()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("could not decode", result.stderr)
        part, = self.out.glob("*.md")
        self.assertIn("Valid fixture", part.read_text(encoding="utf-8"))
        self.assertNotIn("Invalid compressed fixture", part.read_text(encoding="utf-8"))

    @unittest.skipUnless(os.name == "posix", "uses a POSIX executable")
    def test_decoder_diagnostic_stays_private(self):
        decoder = self.root / "zstdcat"
        decoder.write_text("#!/bin/sh\necho private-fixture-path >&2\nexit 1\n", encoding="utf-8")
        decoder.chmod(0o700)
        (self.src / "damaged.jsonl.zst").touch()
        result = self.run_cli(search_path=str(self.root))
        self.assertEqual(result.returncode, 1)
        self.assertIn("could not decode", result.stderr)
        self.assertNotIn("private-fixture-path", result.stderr)

    def test_directory_read_error_keeps_readable_sessions(self):
        inaccessible = self.src / "unreadable"
        inaccessible.mkdir()
        write_records(self.src / "ok.jsonl", [response("message", role="user", content="Readable fixture")])
        scandir = os.scandir

        def guarded_scandir(path):
            if Path(path) == inaccessible:
                raise PermissionError("fixture directory is unreadable")
            return scandir(path)

        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("os.scandir", side_effect=guarded_scandir), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            status = digest.main(["--tool", "codex", "--src", str(self.src), "--out", str(self.out)])
        self.assertEqual(status, 1)
        self.assertIn("unreadable", stderr.getvalue())
        part, = self.out.glob("*.md")
        self.assertIn("Readable fixture", part.read_text(encoding="utf-8"))

    def test_title_index_read_error_keeps_readable_sessions(self):
        index = self.src / "session_index.jsonl"
        index.touch()
        write_records(self.src / "sessions" / "ok.jsonl", [
            response("message", role="user", content="Readable fixture"),
        ])
        open_path = Path.open

        def guarded_open(path, *args, **kwargs):
            if path == index:
                raise PermissionError("fixture title index is unreadable")
            return open_path(path, *args, **kwargs)

        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(Path, "open", guarded_open), \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            status = digest.main(["--tool", "codex", "--src", str(self.src), "--out", str(self.out)])
        self.assertEqual(status, 1)
        self.assertIn("index", stderr.getvalue())
        part, = self.out.glob("*.md")
        self.assertIn("Readable fixture", part.read_text(encoding="utf-8"))

    def test_project_directory_symlink_is_followed_at_claude_project_depth(self):
        project = self.root / "fixture project"
        write_records(project / "session.jsonl", [{"type": "user", "message": {"content": "Linked fixture"}}])
        write_records(project / "nested" / "session.jsonl",
                      [{"type": "user", "message": {"content": "Nested fixture"}}])
        try:
            (self.src / "linked project").symlink_to(project, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("directory symlinks are unavailable")
        result = self.run_cli("--tool", "claude")
        self.assertEqual(result.returncode, 0, result.stderr)
        part, = self.out.glob("*.md")
        text = part.read_text(encoding="utf-8")
        self.assertIn("Linked fixture", text)
        self.assertNotIn("Nested fixture", text)
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Files scanned: 0", result.stdout)


if __name__ == "__main__":
    unittest.main()
