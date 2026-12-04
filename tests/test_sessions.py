import json
import os
from pathlib import Path
import tempfile
import unittest

from agent_session_digest import claude_session, codex_session
from test_digest import CLI, response, write_records


class SessionParsingTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or CLI.parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def codex(self, rows, filename="fixture.jsonl"):
        path = self.root / filename
        write_records(path, rows)
        return codex_session(path, {})

    def claude(self, rows, filename="fixture.jsonl"):
        path = self.root / filename
        write_records(path, rows)
        return claude_session(path, self.root)

    def test_codex_filters_individual_prompt_blocks(self):
        for blocks in (
            ["<environment_context>omit</environment_context>", "Keep this"],
            ["Keep this", "<subagent_notification>omit</subagent_notification>"],
        ):
            with self.subTest(blocks=blocks):
                session = self.codex([response("message", role="user", content=[
                    {"type": "input_text", "text": text} for text in blocks
                ])])
                self.assertEqual(session.prompts, ["Keep this"])

    def test_codex_edit_paths_are_patch_headers(self):
        patch = ("*** Begin Patch\n*** Update File: demo file.txt\n"
                 "+*** Add File: example inside a diff\n*** End Patch")
        session = self.codex([
            response("function_call", name="apply_patch", arguments=json.dumps({"patch": patch})),
            response("custom_tool_call", name="apply_patch", input=patch),
            response("function_call", name="example", arguments=patch),
        ])
        self.assertEqual(session.calls, 3)
        self.assertEqual(session.files, {"demo file.txt": 2})

    def test_codex_subagent_marker_is_structural(self):
        for source, expected in (({"subagent": {"kind": "sample"}}, True),
                                 ({"custom": "subagent example"}, False)):
            with self.subTest(source=source):
                session = self.codex([{"type": "session_meta", "payload": {"source": source}}])
                self.assertEqual(session.subagent, expected)

    def test_calendar_dates_and_renamed_codex_files(self):
        invalid = "2025-02-29"
        fallback = {"type": "session_meta", "payload": {"timestamp": "2024-02-29T00:00:00Z"}}
        self.assertEqual(self.codex([], "rollout-" + invalid + "T0.jsonl").day, "unknown")
        self.assertEqual(self.codex([fallback]).day, "2024-02-29")
        self.assertEqual(self.claude([{"timestamp": invalid}]).day, "unknown")
        self.assertEqual(self.claude([{"timestamp": invalid}, fallback["payload"]]).day, "2024-02-29")

    def test_claude_keeps_user_text_alongside_generated_blocks(self):
        content = [
            {"type": "tool_result", "content": "Omit tool output"},
            {"type": "text", "text": "<system-reminder>Omit reminder</system-reminder> Keep this"},
        ]
        session = self.claude([{"type": "user", "message": {"content": content}}])
        self.assertEqual(session.prompts, ["Keep this"])

    def test_claude_sidechain_title_is_ignored(self):
        session = self.claude([
            {"type": "custom-title", "customTitle": "Main title"},
            {"type": "custom-title", "customTitle": "Hidden title", "isSidechain": True},
        ])
        self.assertEqual(session.title, "Main title")

    def test_claude_plain_and_multipart_replies(self):
        rows = [
            {"type": "user", "message": {"content": "First"}},
            {"type": "assistant", "message": {"content": "Plain answer"}},
            {"type": "user", "message": {"content": "Second"}},
            {"type": "assistant", "message": {"content": [
                {"type": "text", "text": "Opening"}, {"type": "text", "text": "Conclusion"},
            ]}},
        ]
        self.assertEqual(self.claude(rows).replies, {0: "Plain answer", 1: "Opening\nConclusion"})

    def test_claude_notebook_edit_uses_notebook_path(self):
        content = [{"type": "tool_use", "name": "NotebookEdit", "input": {"notebook_path": "demo.ipynb"}}]
        self.assertEqual(self.claude([{"type": "assistant", "message": {"content": content}}]).files,
                         {"demo.ipynb": 1})

    def test_claude_encoded_home_directories_are_private(self):
        for prefix in ("-Users-", "-home-", "C--Users-"):
            path = prefix + "private-account-demo/fixture.jsonl"
            with self.subTest(prefix=prefix):
                session = self.claude([], path)
                self.assertNotIn("private-account", session.source_file)
                self.assertTrue(session.source_file.endswith("fixture.jsonl"))
