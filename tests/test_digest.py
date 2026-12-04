import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "agent_session_digest.py"


def write_records(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record) + "\n")


def response(kind, **fields):
    return {"type": "response_item", "payload": {"type": kind, **fields}}


class DigestSmokeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or CLI.parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        home = self.root / "home"
        home.mkdir()
        self.environment = {
            "PATH": os.environ.get("PATH", os.defpath),
            "HOME": str(home),
            "CODEX_HOME": str(home / ".codex"),
            "CLAUDE_CONFIG_DIR": str(home / ".claude"),
            "TMPDIR": str(self.root),
            "PYTHONUTF8": "1",
        }

    def run_cli(self, tool, out, *options, succeeds=True):
        result = subprocess.run(
            [sys.executable, "-B", str(CLI), "--tool", tool, "--out", str(out), *options],
            cwd=self.root, env=self.environment, capture_output=True, text=True, timeout=30,
        )
        if succeeds:
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        else:
            self.assertNotEqual(result.returncode, 0, result.stderr + result.stdout)
        return sorted(out.glob("*.md"))

    def test_two_formats(self):
        codex = self.root / "rollouts"
        claude = self.root / "projects"
        fake_key = "sk-" + "x" * 24
        token_examples = [
            "ghp_" + "p" * 24, "github_pat_" + "n" * 24, "AIza" + "k" * 24,
            "eyJ" + "a" * 24 + "." + "b" * 12 + "." + "c" * 8, "Q" * 205,
        ]
        codex_file = codex / "rollout-2025-01-02T00-00-00-test.jsonl"
        claude_file = claude / "demo" / "example-session.jsonl"
        write_records(codex_file, [
            {"type": "session_meta", "payload": {"id": "test-run", "cwd": "demo/" + fake_key}},
            response("message", role="user", content="<environment_context>omit this"),
            response("message", role="user", content=[{"input_text": "Make a fixture"}]),
            response("custom_tool_call", input="*** Add File: notes.txt"),
            response("message", role="assistant", content=[{"output_text": "Fixture complete"}]),
        ])
        write_records(claude_file, [
            {"type": "custom-title", "customTitle": "Demo " + fake_key},
            {"type": "user", "timestamp": "2025-01-03T11:00:00Z",
             "message": {"content": "Check the fixture. password=example-only\n"
                         + " ".join(token_examples) + "\n123456 code. 验证码 4321"}},
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "Edit", "input": {"file_path": "notes.txt"}},
                {"type": "text", "text": "Fixture checked"}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "content": "omit this"}]}},
        ])
        originals = {path: path.read_bytes() for path in (codex_file, claude_file)}
        for tool, src, filename, expected in [
            ("codex", codex, "2025-01_part01.md", ["Make a fixture", "Fixture complete"]),
            ("claude", claude, "claude_part01.md", ["Check the fixture", "Fixture checked"]),
        ]:
            with self.subTest(tool=tool):
                out = self.root / (tool + "-output")
                parts = self.run_cli(tool, out, "--src", str(src))
                self.assertEqual([path.name for path in parts], [filename])
                text = parts[0].read_text(encoding="utf-8")
                header, _, body = text.partition("\n")
                self.assertIn("private", header.lower())
                for snippet in expected + [
                    "[KEY]", "tool_calls: 1", "files_written: notes.txt",
                    "--- USER[1/1]", "--- " + tool.upper() + " final[1]",
                ]:
                    self.assertIn(snippet, body)
                self.assertNotIn(fake_key, text)
                self.assertNotIn("omit this", text)
                if tool == "claude":
                    for marker in ("[REDACTED]", "[JWT]", "[BLOB]", "[CODE]"):
                        self.assertIn(marker, body)
                    for sensitive in token_examples + ["example-only", "123456", "4321"]:
                        self.assertNotIn(sensitive, body)
                translated = self.run_cli(tool, self.root / (tool + "-de"),
                                          "--src", str(src), "--lang", "de")
                de_header, _, de_body = translated[0].read_text(encoding="utf-8").partition("\n")
                self.assertNotEqual(header, de_header)
                self.assertEqual(body, de_body)
        for path, original in originals.items():
            self.assertEqual(path.read_bytes(), original)

    def test_default_codex_roots_and_part_size(self):
        home = Path(self.environment["CODEX_HOME"])
        write_records(home / "session_index.jsonl", [{"id": "test-run", "thread_name": "Example title"}])
        for day, folder in [(1, "sessions"), (2, "archived_sessions")]:
            path = home / folder / f"rollout-2025-02-{day:02d}T00-00-00-test.jsonl"
            write_records(path, [{"type": "session_meta", "payload": {"id": "test-run"}},
                                 response("message", role="user", content=f"Request {day}")])
        parts = self.run_cli("codex", self.root / "out", "--part-size", "1")
        self.assertEqual([part.name for part in parts], ["2025-02_part01.md", "2025-02_part02.md"])
        for day, part in enumerate(parts, 1):
            text = part.read_text(encoding="utf-8")
            self.assertIn(f"Request {day}", text)
            self.assertIn("Example title", text)

    def test_claude_byte_boundary_and_default_scope(self):
        home = Path(self.environment["CLAUDE_CONFIG_DIR"])
        project = home / "projects" / "demo"
        sample = "\u96eaé" * 60

        def message(text):
            return {"type": "user", "message": {"content": text}}

        write_records(home / "outside.jsonl", [message("outside")])
        write_records(project / "subagents" / "nested.jsonl", [message("nested")])
        for day in (1, 2):
            write_records(project / f"day{day}.jsonl", [message(sample + str(day))])
        combined, = self.run_cli("claude", self.root / "combined")
        text = combined.read_text(encoding="utf-8")
        self.assertNotIn("outside", text)
        self.assertNotIn("nested", text)
        size = combined.stat().st_size
        exact = self.run_cli("claude", self.root / "exact", "--part-size", str(size))
        self.assertEqual(len(exact), 1)
        smaller = self.run_cli("claude", self.root / "smaller", "--part-size", str(size - 1))
        self.assertEqual(len(smaller), 2)
        for index, part in enumerate(smaller, start=1):
            self.assertIn(sample + str(index), part.read_text(encoding="utf-8"))

    def test_explicit_source_ignores_outside_indexes(self):
        sessions = self.root / "selected" / "sessions"
        session_id = "-".join(["0" * 8, "0" * 4, "0" * 4, "0" * 4, "0" * 12])
        for folder in (Path(self.environment["CODEX_HOME"]), sessions.parent):
            write_records(folder / "session_index.jsonl", [
                {"id": session_id, "thread_name": "OUTSIDE_TITLE"}])
        path = sessions / f"rollout-2025-03-01T00-00-00-{session_id}.jsonl"
        write_records(path, [response("message", role="user", content="Selected session")])
        parts = self.run_cli("codex", self.root / "out", "--src", str(sessions))
        self.assertEqual(len(parts), 1)
        text = parts[0].read_text(encoding="utf-8")
        self.assertIn("Selected session", text)
        self.assertNotIn("OUTSIDE_TITLE", text)

    def test_unanswered_turn_and_credential_across_clip(self):
        first = "First request " + "sk-" + "x_" * 1000 + "FIXTURETAIL"
        second = "Second request"
        reply = "Reply to second request"
        for tool in ("codex", "claude"):
            with self.subTest(tool=tool):
                if tool == "codex":
                    path = self.root / tool / "rollout-2025-03-01T00-00-00-test.jsonl"
                    records = [response("message", role="user", content=first),
                               response("message", role="user", content=second),
                               response("message", role="assistant", content=reply)]
                else:
                    path = self.root / tool / "project" / "example-session.jsonl"
                    records = [{"type": "user", "message": {"content": first}},
                               {"type": "user", "message": {"content": second}},
                               {"type": "assistant", "message": {"content": [
                                   {"type": "text", "text": reply}]}}]
                write_records(path, records)
                parts = self.run_cli(tool, self.root / (tool + "-out"), "--src", str(path))
                self.assertEqual(len(parts), 1)
                text = parts[0].read_text(encoding="utf-8")
                self.assertIn("First request [KEY]", text)
                self.assertNotIn("FIXTURETAIL", text)
                self.assertNotIn(" final[1]", text)
                self.assertIn(f"--- {tool.upper()} final[2]:\n{reply}", text)

    def test_missing_zstdcat(self):
        path = self.root / "rollout-2025-03-01T00-00-00-test.jsonl.zst"
        path.write_bytes(b"synthetic input")
        empty_path = self.root / "empty-path"
        empty_path.mkdir()
        self.environment["PATH"] = str(empty_path)
        parts = self.run_cli("codex", self.root / "out", "--src", str(path), succeeds=False)
        self.assertEqual(parts, [])

    def test_empty_and_malformed_inputs(self):
        for tool, limit in (("codex", 3_000_000), ("claude", 4_000_000)):
            with self.subTest(tool=tool):
                src = self.root / tool
                src.mkdir()
                path = src / "space ü.jsonl"
                path.touch()
                out = self.root / (tool + "-out")
                self.assertEqual(self.run_cli(tool, out, "--src", str(src)), [])

                def row(prompt):
                    if tool == "codex":
                        item = response("message", role="user", content=prompt)
                    else:
                        item = {"type": "user", "message": {"content": prompt}}
                    return json.dumps(item).encode("utf-8")

                path.write_bytes(b"\n".join([
                    b"null", b"[1]", b"{", b'{"bad":"\xff"}',
                    row("Oversize " + "x" * (limit + 1)), row("Readable final record"),
                ]))
                part, = self.run_cli(tool, out, "--src", str(path))
                text = part.read_text(encoding="utf-8")
                self.assertIn("Readable final record", text)
                self.assertNotIn("Oversize", text)
                self.assertIn("user_msgs: 1", text)

    def test_digest_masks_private_text_and_metadata_in_both_formats(self):
        account = "fixture-account-marker"
        home_path = "/" + "Users/" + account + "/folder with spaces"
        address = "fixture-mail-marker" + "@" + "example" + ".invalid"
        secret = "fixture-secret-marker"
        prompt = "Keep task-notification. " + json.dumps({"access_token": secret, "copy": address})
        reply = "Opened '" + home_path + "'"
        for tool in ("codex", "claude"):
            with self.subTest(tool=tool):
                src = self.root / tool
                if tool == "codex":
                    path = src / "sessions" / "fixture.jsonl"
                    write_records(src / "session_index.jsonl", [{"id": address, "thread_name": address}])
                    rows = [
                        {"type": "session_meta", "payload": {"id": address, "cwd": home_path}},
                        response("message", role="user", content=prompt),
                        response("custom_tool_call", name="apply_patch", input="*** Add File: " + home_path),
                        response("message", role="assistant", content=reply),
                    ]
                else:
                    path = src / ("-Users-" + account) / (address + ".jsonl")
                    rows = [
                        {"type": "custom-title", "customTitle": address},
                        {"type": "user", "cwd": home_path, "message": {"content": prompt}},
                        {"type": "assistant", "message": {"content": [
                            {"type": "tool_use", "name": "Write", "input": {"file_path": home_path}},
                            {"type": "text", "text": reply},
                        ]}},
                    ]
                write_records(path, rows)
                part, = self.run_cli(tool, self.root / (tool + "-out"), "--src", str(src))
                text = part.read_text(encoding="utf-8")
                for private in (account, "folder with spaces", "fixture-mail", secret):
                    self.assertNotIn(private, text)
                for visible in ("Keep task-notification.", "id=[EMAIL]", "[REDACTED]",
                                "files_written: [HOME]", "cwd: [HOME]", "Opened '[HOME]'"):
                    self.assertIn(visible, text)

    @unittest.skipUnless(shutil.which("zstd") and shutil.which("zstdcat"), "needs zstd and zstdcat")
    def test_compressed_rollout_and_damaged_trailing_frame(self):
        src = self.root / "compressed"
        src.mkdir()
        raw = json.dumps(response("message", role="user", content="Compressed fixture")) + "\n"
        compressed = subprocess.run(
            ["zstd", "-qc"], input=raw.encode(), capture_output=True, check=True,
            cwd=self.root, env=self.environment, timeout=30,
        )
        path = src / "rollout-2025-03-01T00-00-00-test.jsonl.zst"
        path.write_bytes(compressed.stdout)
        parts = self.run_cli("codex", self.root / "out", "--src", str(src))
        self.assertEqual([part.name for part in parts], ["2025-03_part01.md"])
        self.assertIn("Compressed fixture", parts[0].read_text(encoding="utf-8"))
        path.write_bytes(compressed.stdout + compressed.stdout[:-5])
        parts = self.run_cli("codex", self.root / "bad-out", "--src", str(src), succeeds=False)
        self.assertEqual(parts, [])


if __name__ == "__main__":
    unittest.main()
