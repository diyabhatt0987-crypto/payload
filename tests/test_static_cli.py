"""CLI regressions for the optional static-analysis tools."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from payloadlab import api as lab
from payloadlab import cli
from payloadlab import yara_scan


class StaticToolCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="payloadlab-cli-", dir=Path.cwd())
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def drive(self, function, answers, state):
        output = io.StringIO()
        with patch("builtins.input", side_effect=answers), contextlib.redirect_stdout(output):
            function(state)
        return output.getvalue()

    @staticmethod
    def extraction_report():
        return {
            "source_name": "sample.exe", "file_type": "PE32", "source_bytes": 256,
            "total_strings": 1, "truncated": False,
            "strings": [{"offset": 32, "encoding": "ascii", "section": ".rdata",
                         "text": "LAB_MARKER", "truncated": False, "original_length": 10}],
        }

    def require_yara(self):
        status = lab.yara_status()
        if not status["available"]:
            self.skipTest(status["detail"])

    def test_strings_options_and_export_writers(self):
        report = self.extraction_report()
        previous_experiment = object()
        state = {"report": previous_experiment}
        source = self.directory / "sample.exe"
        with patch.object(lab, "inspect_executable_file", return_value=report, create=True) as inspect:
            with patch.object(lab, "write_strings_csv", create=True) as csv_writer:
                with patch.object(lab, "write_strings_text", create=True) as text_writer:
                    with patch.object(cli, "save_data") as save:
                        output = self.drive(cli.executable_strings_menu, [
                            "1", str(source), "2", "abc", "65", "", "1",
                            "2", "3", "4", "5", "0",
                        ], state)
        inspect.assert_called_once_with(source, min_length=4, encodings=None)
        self.assertIs(state["strings_report"], report)
        self.assertIs(state["report"], previous_experiment)
        self.assertEqual(output.count("Enter a whole number from 3 to 64."), 3)
        self.assertEqual(save.call_count, 3)
        self.assertEqual(save.call_args_list[1].kwargs, {"file_format": "csv", "writer": csv_writer})
        self.assertEqual(save.call_args_list[2].kwargs, {"file_format": "txt", "writer": text_writer})

    def test_strings_encoding_choices(self):
        report = self.extraction_report()
        for choice, expected in [("1", None), ("2", ["ascii"]), ("3", ["utf-16le"]), ("4", ["utf-16be"])]:
            with self.subTest(choice=choice):
                with patch.object(lab, "inspect_executable_file", return_value=report, create=True) as inspect:
                    self.drive(cli.executable_strings_menu, ["1", "file.bin", "8", choice, "0"], {})
                inspect.assert_called_once_with(Path("file.bin"), min_length=8, encodings=expected)

    def test_strings_failure_and_cancel_retain_prior_result(self):
        previous = self.extraction_report()
        state = {"strings_report": previous}
        with patch.object(lab, "inspect_executable_file", side_effect=ValueError("Not PE or ELF"), create=True) as inspect:
            output = self.drive(cli.executable_strings_menu, [
                "1", "", "1", "cancel.bin", "", "0",
                "1", "invalid.bin", "", "1", "0",
            ], state)
        self.assertEqual(inspect.call_count, 1)
        self.assertIs(state["strings_report"], previous)
        self.assertIn("Could not complete string extraction", output)

    def test_project_tools_menu_matches_available_features(self):
        names = ["binary_files_menu", "behavior_demos_menu",
                 "executable_strings_menu", "yara_static_rules_menu"]
        patches = {name: unittest.mock.DEFAULT for name in names}
        with patch.multiple(cli, **patches) as handlers:
            output = self.drive(cli.project_tools_menu, ["1", "2", "3", "4", "0"], {})
        for handler in handlers.values():
            handler.assert_called_once()
        self.assertNotIn("Generate demo screenshots", output)
        self.assertNotIn("Workflow and architecture diagrams", output)
        self.assertIn("3. PE / ELF string extraction", output)
        self.assertIn("4. YARA static rules", output)

    def test_missing_yara_does_not_prompt_or_install(self):
        unavailable = {"available": False, "version": None, "detail": "Project-local YARA is missing."}
        with patch.object(lab, "yara_status", return_value=unavailable):
            with patch.object(lab, "scan_yara_bytes") as scan_bytes:
                with patch.object(lab, "scan_yara_file") as scan_file:
                    with patch.object(yara_scan.subprocess, "run") as process:
                        output = self.drive(cli.yara_static_rules_menu, ["1", "2", "5", "0"], {})
        scan_bytes.assert_not_called()
        scan_file.assert_not_called()
        process.assert_not_called()
        self.assertEqual(output.count(unavailable["detail"]), 3)

    def test_real_yara_typed_text_and_json_export(self):
        self.require_yara()
        target = self.directory / "yara.json"
        state = {}
        output = self.drive(cli.yara_static_rules_menu, [
            "1", "LAB_MARKER demo_command", "1",
            "4", "2", str(target), "0",
        ], state)
        saved = json.loads(target.read_text(encoding="utf-8"))
        self.assertTrue(saved["matched"])
        self.assertTrue(saved["completed"])
        self.assertEqual(saved["source_name"], "Typed text")
        self.assertEqual(saved["source_bytes"], 23)
        self.assertIn("Result: MATCH", output)
        self.assertIn("not a safe/malicious verdict", output)
        self.assertEqual(saved, state["yara_report"])

    def test_real_yara_file_and_bom_rule_source(self):
        self.require_yara()
        source = self.directory / "sample.bin"
        source.write_bytes(b"\x00prefix\xffPAYLOADLAB_TEST")
        rules = self.directory / "sample.yar"
        rules.write_text(
            'rule Marker { strings: $a = "PAYLOADLAB_TEST" condition: $a }',
            encoding="utf-8-sig",
        )
        state = {}
        output = self.drive(cli.yara_static_rules_menu, [
            "2", str(source), "2", str(rules), "3", "0",
        ], state)
        self.assertTrue(state["yara_report"]["matched"])
        self.assertEqual(state["yara_report"]["source_name"], source.name)
        self.assertEqual(state["yara_report"]["matches"][0]["strings"][0]["offset"], 8)
        self.assertIn("Rule: Marker", output)

    def test_real_yara_empty_and_literal_zero_text(self):
        self.require_yara()
        for value in ["", "0"]:
            with self.subTest(value=value):
                state = {}
                self.drive(cli.yara_static_rules_menu, ["1", value, "1", "0"], state)
                self.assertEqual(state["yara_report"]["source_bytes"], len(value))
                self.assertFalse(state["yara_report"]["matched"])

    def test_yara_cancel_preserves_previous_result(self):
        self.require_yara()
        previous = object()
        state = {"yara_report": previous}
        with patch.object(lab, "scan_yara_bytes") as scan:
            self.drive(cli.yara_static_rules_menu, ["1", "LAB_MARKER", "0", "0"], state)
        scan.assert_not_called()
        self.assertIs(state["yara_report"], previous)

    def test_real_yara_syntax_error_preserves_previous_result(self):
        self.require_yara()
        rules = self.directory / "invalid.yar"
        rules.write_text("rule Broken { condition: }", encoding="utf-8")
        previous = object()
        state = {"yara_report": previous}
        output = self.drive(cli.yara_static_rules_menu, [
            "1", "LAB_MARKER", "2", str(rules), "0",
        ], state)
        self.assertIs(state["yara_report"], previous)
        self.assertIn("Could not complete the YARA scan", output)


if __name__ == "__main__":
    unittest.main()
