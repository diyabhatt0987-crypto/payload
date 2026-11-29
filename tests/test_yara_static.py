"""Real-engine checks for the optional static YARA scanner."""
import contextlib
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import payloadlab.yara_scan as lab


class YaraInputTests(unittest.TestCase):
    def test_invalid_rules_and_timeout_rejected_before_engine(self):
        for rules, timeout in (("", 5), (" " * 2, 5), ("x" * 200001, 5),
                               (lab.SAMPLE_YARA_RULE, False), (lab.SAMPLE_YARA_RULE, 16)):
            with self.subTest(timeout=timeout, rule_size=len(rules)):
                with patch.object(lab, "yara_status", side_effect=AssertionError("must validate first")):
                    with self.assertRaises(ValueError):
                        lab.scan_yara_bytes(b"hello", rules, timeout=timeout)

    def test_missing_engine_is_an_error(self):
        with patch.object(lab, "yara_status", return_value={"available": False, "detail": "Install YARA"}):
            with self.assertRaisesRegex(ValueError, "Install YARA"):
                lab.scan_yara_bytes(b"hello", lab.SAMPLE_YARA_RULE)

    def test_rules_file_utf8_bom_and_limits(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rules.yar"
            path.write_bytes(b"\xef\xbb\xbf" + lab.SAMPLE_YARA_RULE.encode())
            self.assertEqual(lab.read_yara_rules(path), lab.SAMPLE_YARA_RULE)
            for data in (b"\xff\xfe", b"x" * 200001, b"   "):
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    lab.read_yara_rules(path)


@unittest.skipUnless(lab.yara_status()["available"], "Install optional yara-python first")
class YaraEngineTests(unittest.TestCase):
    def scan(self, data, source=None):
        return lab.scan_yara_bytes(data, source or lab.SAMPLE_YARA_RULE)

    def test_sample_rule_offsets(self):
        result = self.scan(lab.SAMPLE_TEXT.encode())
        self.assertTrue(result["completed"])
        self.assertTrue(result["matched"])
        self.assertEqual(result["matches"][0]["rule"], "PayloadLab_DemoMarkers")
        self.assertEqual({row["offset"] for row in result["matches"][0]["strings"]}, {0, 12})

    def test_no_match_is_a_completed_observation(self):
        result = self.scan(b"ordinary harmless example")
        self.assertFalse(result["matched"])
        self.assertEqual(result["matches"], [])
        self.assertTrue(result["completed"])
        self.assertIn("does not establish", result["scope"])

    def test_empty_target_is_valid(self):
        self.assertFalse(self.scan(b"")["matched"])
        self.assertTrue(self.scan(b"", "rule Empty {condition: filesize == 0}")["matched"])

    def test_wide_file_offsets_and_exact_hash(self):
        data = b"\xff\x00" + lab.SAMPLE_TEXT.encode("utf-16le")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wide.bin"
            path.write_bytes(data)
            result = lab.scan_yara_file(path, lab.SAMPLE_YARA_RULE)
        self.assertTrue(result["matched"])
        self.assertEqual({row["offset"] for row in result["matches"][0]["strings"]}, {2, 26})
        self.assertEqual(result["source_sha256"], lab.hashlib.sha256(data).hexdigest())

    def test_custom_hex_rule_and_binary_preview(self):
        result = self.scan(b"xx\x00\xff\x41yy", "rule Bytes {strings:$x={00 FF 41} condition:$x}")
        row = result["matches"][0]["strings"][0]
        self.assertEqual((row["offset"], row["length"], row["preview_hex"]), (2, 3, "00ff41"))
        self.assertEqual(row["preview_text"], r"\x00\xffA")

    def test_bad_syntax_and_disk_includes_are_errors(self):
        for source in ("invalid rule", 'include "other.yar"\nrule X {condition:true}'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                self.scan(b"hello", source)

    def test_console_module_does_not_corrupt_result_json(self):
        source = 'import "console"\nrule X {condition: console.log("test") and true}'
        self.assertTrue(self.scan(b"hello", source)["matched"])

    def test_match_instance_and_preview_limits_are_explicit(self):
        result = self.scan(b"A" * 1002, 'rule X {strings:$a="A" condition:$a}')
        self.assertEqual(result["summary"]["stored_instances"], 1000)
        self.assertTrue(result["summary"]["truncated"])
        result = self.scan(b"A" * 200, 'rule X {strings:$a=/A{200}/ condition:$a}')
        row = result["matches"][0]["strings"][0]
        self.assertEqual((row["length"], len(row["preview_hex"])), (200, 256))
        self.assertTrue(row["preview_truncated"])

    def test_match_limit_across_separate_strings(self):
        source = 'rule X {strings:$a="A" $b="B" condition:any of them}'
        result = self.scan(b"A" * 1000 + b"B", source)
        self.assertEqual(result["summary"]["stored_instances"], 1000)
        self.assertTrue(result["summary"]["truncated"])

    def test_rule_limit_is_an_error(self):
        source = "\n".join(f"rule R{i} {{condition:true}}" for i in range(201))
        with self.assertRaisesRegex(ValueError, "200 rules"):
            self.scan(b"", source)

    def test_worker_timeout_and_crash_are_never_no_match(self):
        with patch.object(lab.subprocess, "run", side_effect=subprocess.TimeoutExpired(["helper"], 9)):
            with self.assertRaisesRegex(ValueError, "timed out"):
                self.scan(b"hello")
        with patch.object(lab.subprocess, "run", return_value=subprocess.CompletedProcess([], -1, "", "")):
            with self.assertRaisesRegex(ValueError, "completed result"):
                self.scan(b"hello")

    def test_incomplete_worker_response_is_never_completed(self):
        import json
        responses = [
            {"ok": True}, {"ok": True, "result": None},
            {"ok": True, "result": {"matched": False, "matches": []}},
            {"ok": True, "result": {"engine_version": "4.5.4", "matched": False, "matches": [],
             "summary": {"rules_matched": 1, "stored_instances": 0, "truncated": False}, "warnings": []}},
        ]
        for response in responses:
            process = subprocess.CompletedProcess([], 0, json.dumps(response), "")
            with self.subTest(response=response), patch.object(lab.subprocess, "run", return_value=process):
                with self.assertRaisesRegex(ValueError, "incomplete result"):
                    self.scan(b"hello")
    def test_worker_runs_only_own_script_with_data_over_stdin(self):
        original = subprocess.run
        calls = []
        def record(args, **kwargs):
            calls.append((args, kwargs))
            return original(args, **kwargs)
        with patch.object(lab.subprocess, "run", side_effect=record):
            self.scan(b"hello")
        args, kwargs = calls[0]
        self.assertEqual(args[-1], "--yara-worker")
        self.assertEqual(Path(args[-2]), lab.config.PROJECT_DIR / "paymain.py")
        self.assertFalse(kwargs["shell"])
        self.assertEqual(kwargs["timeout"], 9)
        self.assertIn('"data":', kwargs["input"])


if __name__ == "__main__":
    unittest.main()
