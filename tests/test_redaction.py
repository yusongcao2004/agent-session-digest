import json
import unittest

from agent_session_digest import redact, redact_path


class RedactionTest(unittest.TestCase):
    def test_key_families_and_ordinary_words(self):
        examples = [
            "sk-" + "f" * 24, "sk-proj-" + "f_" * 14, "sk-ant-" + "f" * 24,
            *("gh" + kind + "_" + "F" * 24 for kind in "pousr"),
            "github_pat_" + "Z_" * 16, "AIza" + "F" * 26,
            "AKIA" + "F" * 16, "xoxb-" + "2" * 12,
        ]
        for key in examples:
            with self.subTest(prefix=key[:4]):
                self.assertEqual(redact("key (" + key + ")."), "key ([KEY]).")
        # A compact signed token can have a short algorithm header and payload.
        jwt = "eyJ" + "f" * 13 + "." + "b" * 5 + "." + "c" * 6
        self.assertEqual(redact(jwt), "[JWT]")
        ordinary = "task-notification disk-operations mask-sensitive nonsecret=value"
        self.assertEqual(redact(ordinary), ordinary)

    def test_opaque_json_values_and_escaping(self):
        secret = 'fixture "quoted" with spaces, a slash \\ and a newline\nend'
        fields = {
            "token": secret, "access_token": secret, "refreshToken": secret,
            "id_token": "x", "api-key": 17, "client_secret": {"nested": secret},
            "private_key": secret, "AWS_SECRET_ACCESS_KEY": secret, "密码": secret, "口令": secret,
        }
        source = {"ordinary": "keep this", "settings": [fields, {"after": 1}]}
        safe = json.loads(redact(json.dumps(source)))
        self.assertEqual(safe, {"ordinary": "keep this", "settings": [
            dict.fromkeys(fields, "[REDACTED]"), {"after": 1}]})
        wrapped = {"arguments": json.dumps(source)}
        self.assertEqual(json.loads(json.loads(redact(json.dumps(wrapped)))["arguments"]), safe)
        escaped = r'{"t\u006fken": "fixture", "untouched": 1}'
        self.assertEqual(json.loads(redact(escaped)), {"token": "[REDACTED]", "untouched": 1})

    def test_plain_assignments_and_authorization_header(self):
        raw = "TOKEN=xy, visible; password='fixture with spaces'; API_KEY=zz"
        self.assertEqual(redact(raw), "TOKEN=[REDACTED], visible; password=[REDACTED]; API_KEY=[REDACTED]")
        self.assertEqual(redact("Authorization: Bearer opaque-fixture\nnext"),
                         "Authorization: Bearer [REDACTED]\nnext")
        self.assertEqual(redact("验证码是4321, verification code: 127894."),
                         "验证码是[CODE], verification code: [CODE].")
        for label in ("Codex sessions", "Unicode text"):
            self.assertEqual(redact("123456 " + label), "123456 " + label)
        self.assertEqual(redact("123456 code"), "[CODE] code")

    def test_assignment_in_json_prose_keeps_neighboring_fields_and_delimiters(self):
        examples = {"password=demo": "password=[REDACTED]",
                    'password="foo" and keep': 'password="[REDACTED]" and keep',
                    "password=demo\nand keep": "password=[REDACTED]\nand keep"}
        for value, expected in examples.items():
            with self.subTest(value=value):
                result = redact(json.dumps({"text": value, "keep": "after"}))
                self.assertEqual(json.loads(result), {"text": expected, "keep": "after"})
                self.assertEqual(redact(result), result)
        self.assertEqual(redact(r'password=\"demo\" and keep'), r'password=\"[REDACTED]\" and keep')

    def test_email_and_home_paths(self):
        address = ".".join(("fixture", "detail+tag")) + "@" + "mail" + "." + "invalid"
        self.assertEqual(redact("contact <" + address + ">."), "contact <[EMAIL]>.")
        homes = ["/" + "Users/", "/" + "home/", "C:" + "\\" + "Users" + "\\"]
        for prefix in homes:
            with self.subTest(prefix=prefix):
                path = prefix + "placeholder/Folder with spaces/file.txt"
                self.assertEqual(redact_path(path), "[HOME]")
                self.assertEqual(redact('check "' + path + '" then continue'), 'check "[HOME]" then continue')
                self.assertEqual(json.loads(redact(json.dumps({"path": path}))), {"path": "[HOME]"})
        self.assertEqual(redact("open " + homes[0] + "placeholder/file and continue"),
                         "open [HOME] and continue")

    def test_long_ordinary_line_keeps_its_text(self):
        simple = "task-notification sample text; " * 4000
        self.assertEqual(redact(simple), simple)


if __name__ == "__main__":
    unittest.main()
