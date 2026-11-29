"""Frontend boundaries after moving terminal menus out of the backend."""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from payloadlab import api as lab
from payloadlab import cli, config


class TerminalInterfaceTests(unittest.TestCase):
    def test_invalid_choice_retries_one_menu(self):
        output = io.StringIO()
        with patch("builtins.input", side_effect=["", "abc", "99", "1"]):
            with contextlib.redirect_stdout(output):
                result = cli.menu("Example", [("chosen", "Continue")])
        self.assertEqual(result, "chosen")
        self.assertEqual(output.getvalue().count("Please enter one number"), 3)

    def test_main_encodes_through_api_and_autosaves_once(self):
        output = io.StringIO()
        answers = ["1", "1", "1", "Diya", "0", "0"]
        with patch.object(lab, "load_latest_experiment", return_value=(None, None)):
            with patch.object(lab, "save_history", return_value=Path("test-history.json")) as save:
                with patch("builtins.input", side_effect=answers):
                    with contextlib.redirect_stdout(output):
                        cli.main()
        self.assertIn("Output: RGl5YQ==", output.getvalue())
        self.assertIn("Original restored: True", output.getvalue())
        self.assertIn("Goodbye!", output.getvalue())
        save.assert_called_once()
        self.assertEqual(save.call_args.args[0]["original"], "Diya")

    def test_default_save_reads_the_current_config_directory(self):
        with tempfile.TemporaryDirectory(prefix="payloadlab-cli-path-", dir=Path.cwd()) as folder:
            directory = Path(folder) / "selected-reports"
            with patch.object(config, "REPORTS_DIR", directory):
                with patch("builtins.input", side_effect=["1"]):
                    with contextlib.redirect_stdout(io.StringIO()):
                        saved = cli.save_data({"test": True}, "test")
            files = list(directory.glob("test_*.json"))
            self.assertTrue(saved)
            self.assertEqual(len(files), 1)
            self.assertEqual(json.loads(files[0].read_text(encoding="utf-8")), {"test": True})

    def test_failed_history_save_keeps_completed_result(self):
        state = {}
        report = lab.build_report("hello", [["base64"]], keywords=[])
        with patch.object(lab, "save_history", side_effect=PermissionError("read-only folder")):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                cli.remember_experiment(state, report)
        self.assertIs(state["report"], report)
        self.assertIsNone(state["history_path"])
        self.assertIn("Result is ready", output.getvalue())

    def test_text_file_loading_preserves_exact_newlines(self):
        text = "  first\r\nनमस्ते 🌸\nlast  "
        with tempfile.TemporaryDirectory(prefix="payloadlab-cli-input-", dir=Path.cwd()) as folder:
            path = Path(folder) / "input.txt"
            path.write_bytes(text.encode("utf-8"))
            with patch("builtins.input", side_effect=["2", str(path)]):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.read_text_input(), text)

    def test_optional_tools_receive_backend_api_not_cli_module(self):
        state = {}
        with patch("advanced.cli.advanced_tools_menu") as advanced:
            with patch("builtins.input", side_effect=["7", "0"]):
                with contextlib.redirect_stdout(io.StringIO()):
                    cli.project_tools_menu(state)
        advanced.assert_called_once_with(lab, state)


if __name__ == "__main__":
    unittest.main()
