"""Statistics, cancellation and export contracts for performance_tools."""

import base64
import copy
import csv
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from advanced import performance_tools as performance


class IdentityToolkit:
    def __init__(self, fail=None, wrong_restore=False, event=None, cancel_at=None):
        self.calls = []
        self.fail = fail
        self.wrong_restore = wrong_restore
        self.event = event
        self.cancel_at = cancel_at

    def apply_layer(self, text, method, key=None):
        self.calls.append(("encode", method))
        if self.event is not None and self.cancel_at == len(self.calls):
            self.event.set()
        if method == self.fail:
            raise ValueError("SECRET_TEST_KEY <script>failed</script>")
        return text, {"method": method}

    def reverse_layer(self, output, method, metadata, key=None):
        self.calls.append(("decode", method))
        return "wrong restored value" if self.wrong_restore else output


class PerformanceToolsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="payloadlab-bench-tests-", dir=Path.cwd())
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def report(self, **kwargs):
        return performance.benchmark_text("é🌸", ["base64"], repeats=2, toolkit=IdentityToolkit(), **kwargs)

    def test_timing_medians_exclude_warmup(self):
        toolkit = IdentityToolkit()
        clock = [
            0, 1_000_000, 2_000_000, 4_000_000,
            10_000_000, 13_000_000, 14_000_000, 18_000_000,
            20_000_000, 22_000_000, 23_000_000, 29_000_000,
        ]
        with patch.object(performance, "perf_counter_ns", side_effect=clock) as timer:
            report = performance.benchmark_text("é🌸", ["base64"], repeats=3, toolkit=toolkit)
        row = report["rows"][0]
        self.assertEqual(row["encode_ms"], 2.0)
        self.assertEqual(row["decode_ms"], 4.0)
        self.assertEqual(row["input_bytes"], 6)
        self.assertEqual(row["output_bytes"], 6)
        self.assertEqual(row["size_ratio"], 1)
        self.assertEqual(timer.call_count, 12)
        self.assertEqual(toolkit.calls.count(("encode", "base64")), 4)
        self.assertEqual(toolkit.calls.count(("decode", "base64")), 4)
        self.assertIs(performance.validate_benchmark_report(report), report)

    def test_real_unicode_methods_use_bytes_not_characters(self):
        from payloadlab import api
        text = "  नमस्ते 🌸\r\n\\x41\x00\n "
        with patch.object(api, "save_history", side_effect=AssertionError("No history writes")) as save:
            report = performance.benchmark_text(text, key="SECRET_TEST_KEY", repeats=1)
        self.assertEqual(report["summary"]["succeeded"], 7)
        self.assertTrue(report["completed"])
        self.assertEqual(report["input_bytes"], len(text.encode("utf-8")))
        row = report["rows"][0]
        self.assertEqual(row["output_bytes"], len(base64.b64encode(text.encode("utf-8"))))
        self.assertNotIn("SECRET_TEST_KEY", json.dumps(report))
        self.assertNotIn("text", report)
        self.assertNotIn("output", row)
        save.assert_not_called()

    def test_empty_input_ratios_are_unavailable(self):
        report = performance.benchmark_text("", key="K", repeats=1)
        self.assertEqual(report["input_bytes"], 0)
        self.assertTrue(all(row["size_ratio"] is None for row in report["rows"]))
        self.assertTrue(all(row["restored_exactly"] for row in report["rows"]))
        self.assertEqual(report["rows"][4]["output_bytes"], 2)  # JSON [].
        self.assertIn("N/A", performance.render_benchmark_html(report))

    def test_defaults_record_xor_key_error_and_continue(self):
        report = performance.benchmark_text("hello", repeats=1)
        self.assertTrue(report["completed"])
        self.assertEqual(report["summary"]["succeeded"], 6)
        self.assertEqual(report["summary"]["failed"], 1)
        row = report["rows"][1]
        self.assertEqual(row["method"], "xor")
        self.assertEqual(row["status"], "error")
        self.assertIsNone(row["encode_ms"])
        self.assertIsNone(row["output_bytes"])
        performance.validate_benchmark_report(report)

    def test_per_method_error_keeps_other_methods(self):
        toolkit = IdentityToolkit(fail="xor")
        report = performance.benchmark_text(
            "hello", ["base64", "xor", "rot13"], key="SECRET_TEST_KEY",
            repeats=2, toolkit=toolkit,
        )
        self.assertEqual([row["status"] for row in report["rows"]], ["ok", "error", "ok"])
        self.assertNotIn("SECRET_TEST_KEY", json.dumps(report))
        self.assertIsNone(report["rows"][1]["decode_ms"])
        self.assertFalse(report["rows"][1]["restored_exactly"])
        performance.validate_benchmark_report(report)

    def test_restoration_failure_never_records_measurements(self):
        with patch.object(performance, "perf_counter_ns", side_effect=AssertionError("Warmup must not be timed")):
            report = performance.benchmark_text(
                "hello", ["rot13"], toolkit=IdentityToolkit(wrong_restore=True),
            )
        row = report["rows"][0]
        self.assertEqual(row["status"], "error")
        self.assertIn("Warmup", row["detail"])
        self.assertEqual(row["repeats"], 0)
        self.assertIsNone(row["encode_ms"])
        self.assertNotIn("0.000 ms", performance.render_benchmark_svg(report, "encode"))

    def test_global_validation_happens_before_toolkit_work(self):
        toolkit = IdentityToolkit()
        cases = [
            {"text": None}, {"text": b"bytes"}, {"text": "\ud800"},
            {"text": "x" * 100_001}, {"methods": "base64"}, {"methods": []},
            {"methods": ("base64",)}, {"methods": ["missing"]},
            {"methods": ["xor", "xor"]}, {"methods": [False]},
            {"repeats": 0}, {"repeats": 16}, {"repeats": True}, {"repeats": 1.2},
            {"key": []}, {"key": "\ud800"}, {"cancel_event": object()},
        ]
        for override in cases:
            with self.subTest(override=list(override)):
                options = {"text": "hello", "methods": ["base64"], "toolkit": toolkit}
                options.update(override)
                with self.assertRaises(ValueError):
                    performance.benchmark_text(**options)
        self.assertEqual(toolkit.calls, [])

    def test_pre_cancelled_report_has_no_fake_measurements(self):
        event = threading.Event()
        event.set()
        toolkit = IdentityToolkit()
        report = performance.benchmark_text(
            "hello", ["base64", "rot13"], toolkit=toolkit, cancel_event=event,
        )
        self.assertEqual(toolkit.calls, [])
        self.assertTrue(report["cancelled"])
        self.assertFalse(report["completed"])
        self.assertFalse(report["time_limit_reached"])
        self.assertEqual(report["summary"]["cancelled"], 2)
        self.assertTrue(all(row["output_bytes"] is None for row in report["rows"]))
        document = performance.render_benchmark_svg(report, "encode")
        root = ET.fromstring(document)
        self.assertEqual(len(root.findall("{http://www.w3.org/2000/svg}rect")), 1)
        self.assertIn("No completed measurements", document)

    def test_mid_method_cancel_discards_partial_timing_statistics(self):
        event = threading.Event()
        # Warmup encode/decode, first repeat encode/decode, second repeat encode.
        toolkit = IdentityToolkit(event=event, cancel_at=5)
        report = performance.benchmark_text(
            "hello", ["base64", "rot13"], repeats=3, toolkit=toolkit, cancel_event=event,
        )
        self.assertTrue(report["cancelled"])
        self.assertEqual(report["rows"][0]["repeats"], 1)
        self.assertIsNone(report["rows"][0]["encode_ms"])
        self.assertTrue(all(row["status"] == "cancelled" for row in report["rows"]))
        performance.validate_benchmark_report(report)

    def test_time_budget_is_explicit_and_distinct_from_user_cancel(self):
        class SlowToolkit(IdentityToolkit):
            def apply_layer(self, text, method, key=None):
                time.sleep(.005)
                return super().apply_layer(text, method, key)

        with patch.object(performance, "MAX_BENCHMARK_SECONDS", .001):
            report = performance.benchmark_text("hello", ["base64", "rot13"], toolkit=SlowToolkit())
        self.assertTrue(report["time_limit_reached"])
        self.assertFalse(report["cancelled"])
        self.assertFalse(report["completed"])
        self.assertEqual(report["summary"]["cancelled"], 2)
        performance.validate_benchmark_report(report)

    def test_partial_cancel_keeps_completed_method_measurements(self):
        event = threading.Event()
        toolkit = IdentityToolkit(event=event, cancel_at=5)
        report = performance.benchmark_text(
            "hello", ["base64", "rot13", "reverse"], repeats=1,
            toolkit=toolkit, cancel_event=event,
        )
        self.assertEqual([row["status"] for row in report["rows"]], ["ok", "cancelled", "cancelled"])
        self.assertEqual(report["summary"], {"total": 3, "succeeded": 1, "failed": 0, "cancelled": 2})
        self.assertIsNotNone(report["rows"][0]["encode_ms"])
        self.assertIsNone(report["rows"][1]["encode_ms"])
        self.assertFalse(report["completed"])
        performance.validate_benchmark_report(report)

    def test_zero_time_is_a_real_recorded_value(self):
        with patch.object(performance, "perf_counter_ns", return_value=0):
            report = self.report()
        self.assertEqual(report["rows"][0]["encode_ms"], 0)
        document = performance.render_benchmark_svg(report, "encode")
        self.assertIn("0.000 ms", document)
        self.assertNotIn("No completed measurements", document)

    def test_reports_export_and_never_overwrite(self):
        report = self.report()
        writers = [
            ("json", performance.write_benchmark_json),
            ("csv", performance.write_benchmark_csv),
            ("svg", performance.write_benchmark_svg),
            ("html", performance.write_benchmark_html),
        ]
        for extension, writer in writers:
            with self.subTest(extension=extension):
                path = self.folder / "nested" / f"benchmark.{extension}"
                self.assertEqual(writer(report, path), path.resolve())
                before = path.read_bytes()
                with self.assertRaises(FileExistsError):
                    writer(report, path)
                self.assertEqual(path.read_bytes(), before)
        saved = json.loads((self.folder / "nested/benchmark.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, report)
        path = self.folder / "nested/benchmark.csv"
        self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["input_bytes"], "6")

    def test_svg_metrics_and_html_are_static_and_escaped(self):
        report = performance.benchmark_text("hello", ["xor"], toolkit=IdentityToolkit(fail="xor"))
        row = report["rows"][0]
        row["detail"] = row["error"] = '=1+1 <script>alert("x")</script> & words'
        for metric in ("size", "encode", "decode"):
            root = ET.fromstring(performance.render_benchmark_svg(report, metric))
            self.assertFalse(any(item.tag.rsplit("}", 1)[-1] == "script" for item in root.iter()))
        document = performance.render_benchmark_html(report)
        self.assertNotIn('<script>', document)
        self.assertIn("&lt;script&gt;", document)

        class Inspect(HTMLParser):
            def __init__(self):
                super().__init__()
                self.ids, self.bad_tags = [], []

            def handle_starttag(self, tag, attrs):
                if tag in ("script", "img", "object", "iframe"):
                    self.bad_tags.append(tag)
                self.ids.extend(value for name, value in attrs if name == "id")

        parser = Inspect()
        parser.feed(document)
        self.assertFalse(parser.bad_tags)
        self.assertEqual(len(parser.ids), len(set(parser.ids)))
        path = self.folder / "formula.csv"
        performance.write_benchmark_csv(report, path)
        with path.open(encoding="utf-8-sig", newline="") as handle:
            exported = next(csv.DictReader(handle))
        self.assertTrue(exported["detail"].startswith("'="))
        self.assertEqual(exported["encode_median_ms"], "N/A")

    def test_malformed_reports_and_invalid_metrics_create_no_file(self):
        original = self.report()
        mutations = [
            lambda r: r.update(created_utc="not a date"),
            lambda r: r.update(version=True),
            lambda r: r.update(input_bytes=500_000),
            lambda r: r["rows"][0].update(encode_ms=float("nan")),
            lambda r: r["rows"][0].update(output_bytes=True),
            lambda r: r["rows"][0].update(output_bytes=10 ** 4000),
            lambda r: r["rows"][0].update(size_ratio=0),
            lambda r: r.update(completed=False),
            lambda r: r["summary"].update(failed=3),
            lambda r: r["rows"][0].update(detail="\ud800"),
        ]
        for index, mutation in enumerate(mutations):
            with self.subTest(index=index):
                report = copy.deepcopy(original)
                mutation(report)
                path = self.folder / f"invalid-{index}" / "report.html"
                with self.assertRaises(ValueError):
                    performance.write_benchmark_html(report, path)
                self.assertFalse(path.parent.exists())
        with self.assertRaises(ValueError):
            performance.write_benchmark_svg(original, self.folder / "bad.svg", metric="missing")
        self.assertFalse((self.folder / "bad.svg").exists())

    def test_csv_guards_control_and_unicode_whitespace_prefixes(self):
        report = performance.benchmark_text("hello", ["xor"], toolkit=IdentityToolkit(fail="xor"))
        for index, prefix in enumerate([" \v", "\ufeff\x7f", "\u2003", "\x00"]):
            with self.subTest(prefix=prefix):
                report["rows"][0]["detail"] = report["rows"][0]["error"] = prefix + "=1+1"
                path = self.folder / f"guarded-{index}.csv"
                performance.write_benchmark_csv(report, path)
                with path.open(encoding="utf-8-sig", newline="") as handle:
                    row = next(csv.DictReader(handle))
                self.assertTrue(row["detail"].startswith("'"))


if __name__ == "__main__":
    unittest.main()
