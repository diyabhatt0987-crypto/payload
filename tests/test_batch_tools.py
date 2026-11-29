"""Batch regressions using temporary inputs and the real text-transform engine."""

import csv
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from advanced import batch_tools
from payloadlab import api as lab


def toolkit_proxy(transform=None):
    return SimpleNamespace(
        METHODS=lab.METHODS, MAX_LAYERS=lab.MAX_LAYERS, MAX_INPUT_CHARS=lab.MAX_INPUT_CHARS,
        REPORTS_DIR=lab.config.REPORTS_DIR,
        transform_text=transform or lab.transform_text, restore_bundle=lab.restore_bundle,
    )


class BatchToolTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="payloadlab-batch-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def source(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def run_batch(self, paths, methods=None, **options):
        options.setdefault("toolkit", lab)
        options.setdefault("output_parent", self.root / "out")
        return batch_tools.run_batch(paths, methods or ["base64"], **options)

    def test_unicode_bom_crlf_nul_exact_restoration_and_metadata_only(self):
        raw = b"\xef\xbb\xbf" + " \r\nनमस्ते 🌸\x00\n ".encode("utf-8")
        source = self.source("unicode.txt", raw)
        key = "BATCH_SECRET_KEY_NOT_WRITTEN_93ef"
        report = self.run_batch([source], ["insert", "split", "xor", "base64"], key=key, chunk_size=2)
        self.assertEqual(report["summary"], {"total": 1, "succeeded": 1, "failed": 0, "cancelled": 0})
        row = report["rows"][0]
        self.assertEqual(row["status"], "ok")
        self.assertEqual(row["input_bytes"], len(raw))
        bundle = json.loads(Path(row["bundle_path"]).read_text(encoding="utf-8"))
        self.assertEqual(lab.restore_bundle(bundle, key).encode("utf-8"), raw)
        self.assertEqual(Path(row["output_path"]).read_bytes(), bundle["output"].encode("utf-8"))
        self.assertEqual(row["output_bytes"], Path(row["output_path"]).stat().st_size)
        self.assertTrue(row["restored_exactly"])
        self.assertEqual(source.read_bytes(), raw)
        stored = json.loads(Path(report["summary_json_path"]).read_text(encoding="utf-8"))
        self.assertEqual(stored, report)
        self.assertNotIn("नमस्ते", json.dumps(report, ensure_ascii=False))
        for path in Path(report["output_directory"]).rglob("*"):
            if path.is_file():
                self.assertNotIn(key.encode("utf-8"), path.read_bytes())

    def test_missing_directory_bad_utf8_continue_and_leave_sources(self):
        good = self.source("good.txt", b"hello\r\n")
        invalid = self.source("bad.txt", b"\xff\xfe")
        directory = self.root / "directory"; directory.mkdir()
        last = self.source("last.txt", b"last")
        report = self.run_batch([good, invalid, self.root / "missing.txt", directory, last])
        self.assertEqual([row["status"] for row in report["rows"]], ["ok", "error", "error", "error", "ok"])
        self.assertEqual(report["summary"], {"total": 5, "succeeded": 2, "failed": 3, "cancelled": 0})
        self.assertEqual(invalid.read_bytes(), b"\xff\xfe")
        self.assertEqual(good.read_bytes(), b"hello\r\n")

    def test_duplicates_options_and_counts_reject_before_output_creation(self):
        source = self.source("input.txt", b"hello")
        cases = [
            ([], ["base64"], {}),
            ([source] * 26, ["base64"], {}),
            ([source, source], ["base64"], {}),
            ([source], [], {}),
            ([source], "base64", {}),
            ([source], ["unknown"], {}),
            ([source], ["base64"] * 9, {}),
            ([source], ["xor"], {"key": ""}),
            ([source], ["base64"], {"chunk_size": 0}),
            ([source], ["base64"], {"noise_count": True}),
            ([source], ["base64"], {"cancel_event": True}),
        ]
        for index, (paths, methods, settings) in enumerate(cases):
            output = self.root / f"invalid-{index}"
            with self.subTest(index=index), self.assertRaises(ValueError):
                batch_tools.run_batch(paths, methods, toolkit=lab, output_parent=output, **settings)
            self.assertFalse(output.exists())

    def test_same_basename_unique_runs_no_overwrites(self):
        first = self.source("a/outputs.txt", b"first")
        second = self.source("b/outputs.txt", b"second")
        a = self.run_batch([first, second], ["rot13", "base64", "base64"])
        old = {row["output_path"]: Path(row["output_path"]).read_bytes() for row in a["rows"]}
        b = self.run_batch([first, second])
        self.assertNotEqual(a["output_directory"], b["output_directory"])
        self.assertNotEqual(a["rows"][0]["output_path"], a["rows"][1]["output_path"])
        for path, data in old.items():
            self.assertEqual(Path(path).read_bytes(), data)
        self.assertEqual(first.read_bytes(), b"first")
        self.assertEqual(second.read_bytes(), b"second")

    def test_hardlink_duplicate_rejected_when_supported(self):
        source = self.source("original.txt", b"hello")
        alias = self.root / "alias.txt"
        try:
            os.link(source, alias)
        except OSError:
            self.skipTest("Hardlinks unavailable on this test filesystem")
        output = self.root / "duplicates"
        with self.assertRaises(ValueError):
            self.run_batch([source, alias], output_parent=output)
        self.assertFalse(output.exists())

    def test_global_total_limit_before_folder_creation(self):
        raw = "🌸".encode("utf-8") * 100_000
        paths = [self.source(f"large-{index}.txt", raw) for index in range(13)]
        output = self.root / "too-large"
        with self.assertRaisesRegex(ValueError, "total input limit"):
            self.run_batch(paths, output_parent=output)
        self.assertFalse(output.exists())

    def test_per_file_byte_and_character_limits_continue(self):
        too_many_bytes = self.source("byte-limit.txt", b"x" * 400_001)
        too_many_characters = self.source("character-limit.txt", b"x" * 100_001)
        exact = self.source("exact.txt", "🌸".encode("utf-8") * 100_000)
        report = self.run_batch([too_many_bytes, too_many_characters, exact])
        self.assertEqual([r["status"] for r in report["rows"]], ["error", "error", "ok"])
        self.assertEqual(report["rows"][2]["input_bytes"], 400_000)

    def test_bounded_read_when_file_grows_after_stat(self):
        source = self.source("growing.txt", b"x" * 2_000_000).resolve()
        actual_stat = Path.stat
        def fake_stat(path, *args, **kwargs):
            if path == source:
                return SimpleNamespace(st_size=0, st_mode=stat.S_IFREG, st_dev=1, st_ino=12345)
            return actual_stat(path, *args, **kwargs)
        with patch.object(Path, "stat", fake_stat):
            report = self.run_batch([source])
        self.assertEqual(report["rows"][0]["status"], "error")
        self.assertEqual(report["rows"][0]["input_bytes"], 400_001)

    def test_cancel_between_files_retains_completed_outputs(self):
        sources = [self.source(f"input-{index}.txt", b"text") for index in range(3)]
        cancelled = threading.Event()
        def transform(*args, **kwargs):
            bundle = lab.transform_text(*args, **kwargs)
            cancelled.set()
            return bundle
        report = self.run_batch(sources, toolkit=toolkit_proxy(transform), cancel_event=cancelled)
        self.assertEqual([r["status"] for r in report["rows"]], ["ok", "cancelled", "cancelled"])
        self.assertEqual(report["summary"], {"total": 3, "succeeded": 1, "failed": 0, "cancelled": 2})
        self.assertTrue(Path(report["rows"][0]["bundle_path"]).is_file())
        self.assertIsNone(report["rows"][1]["output_path"])

    def test_pre_cancelled_and_empty_files(self):
        source = self.source("empty.txt", b"")
        event = threading.Event(); event.set()
        report = self.run_batch([source], cancel_event=event)
        self.assertEqual(report["summary"]["cancelled"], 1)
        self.assertEqual(list(Path(report["output_directory"]).glob("???_*")), [])
        success = self.run_batch([source])
        self.assertEqual(success["rows"][0]["status"], "ok")
        self.assertEqual(Path(success["rows"][0]["output_path"]).read_bytes(), b"")

    def test_toolkit_failure_continues_and_redacts_key(self):
        sources = [self.source(f"case-{index}.txt", f"text-{index}".encode()) for index in range(3)]
        key = "UNIQUE_SECRET_BATCH_KEY_8a37"
        def transform(text, *args, **kwargs):
            if text == "text-1":
                raise RuntimeError("injected failure containing " + key)
            return lab.transform_text(text, *args, **kwargs)
        report = self.run_batch(sources, ["xor"], key=key, toolkit=toolkit_proxy(transform))
        self.assertEqual([r["status"] for r in report["rows"]], ["ok", "error", "ok"])
        self.assertNotIn(key, json.dumps(report))
        self.assertIn("[redacted key]", report["rows"][1]["error"])

    def test_failed_verification_has_no_partial_output_folder(self):
        source = self.source("input.txt", b"hello")
        toolkit = toolkit_proxy(); toolkit.restore_bundle = lambda *args, **kwargs: "wrong"
        report = self.run_batch([source], toolkit=toolkit)
        self.assertEqual(report["rows"][0]["status"], "error")
        self.assertEqual(list(Path(report["output_directory"]).glob("???_*")), [])

    def test_summary_metadata_and_spreadsheet_safe_names(self):
        source = self.source("=1+1.txt", b"private original payload")
        report = self.run_batch([source])
        with Path(report["summary_csv_path"]).open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(rows[0]["source_name"], "'=1+1.txt")
        self.assertNotIn("private original payload", Path(report["summary_json_path"]).read_text(encoding="utf-8"))

    def test_summary_io_failure_retains_completed_files(self):
        source = self.source("input.txt", b"hello")
        with patch.object(batch_tools, "_write_csv", side_effect=OSError("disk unavailable")):
            report = self.run_batch([source])
        self.assertEqual(report["summary"]["succeeded"], 1)
        self.assertIsNone(report["summary_csv_path"])
        self.assertTrue(Path(report["summary_json_path"]).is_file())
        self.assertIn("disk unavailable", report["notice"])
        self.assertTrue(Path(report["rows"][0]["output_path"]).is_file())

    def test_output_parent_cannot_replace_input_file(self):
        source = self.source("input.txt", b"hello")
        with self.assertRaises(ValueError):
            self.run_batch([source], output_parent=source)
        self.assertEqual(source.read_bytes(), b"hello")
        with self.assertRaises(ValueError):
            self.run_batch([source], output_parent=source / "nested")
        self.assertEqual(source.read_bytes(), b"hello")


if __name__ == "__main__":
    unittest.main()
