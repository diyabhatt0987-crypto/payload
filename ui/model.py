"""GUI-independent state and toolkit integration."""

from pathlib import Path

from payloadlab import api as lab


class LabModel:
    """GUI-independent application state around the existing toolkit APIs.

    Call methods from one worker at a time. No method reads terminal input,
    prints CLI output, accesses Tk, or stores an XOR key on the model.
    """

    def __init__(self):
        self.report = None
        self.decoded_text = None
        self.self_test = None
        self.history_path = None
        self.chunk_size = 3
        self.noise_count = 1
        self.startup_notice = ""
        self.binary_data = None
        self.binary_source_name = "sample.bin"
        self.binary_bundle = None
        self.restored_binary = None
        self.behavior_report = None

    def load_latest(self):
        """Load the latest valid history entry, retaining memory on failure."""
        try:
            report, path = lab.load_latest_experiment()
        except (ValueError, OSError, RecursionError) as error:
            self.startup_notice = f"History could not be loaded: {error}"
            return None
        if report is None:
            self.startup_notice = "No saved experiments found."
            return None
        self.report, self.history_path = report, path
        self.startup_notice = "Previous experiment loaded."
        return report

    @staticmethod
    def _settings(chunk_size, noise_count):
        """Validate settings even when the selected methods do not use them."""
        lab.positive_integer(chunk_size, "Chunk size", 1000)
        lab.positive_integer(noise_count, "Noise characters", 10)

    @staticmethod
    def _checked_decoded(text):
        """Reject invalid or oversized decoded text before changing state."""
        lab.check_text(text, lab.MAX_OUTPUT_CHARS)
        try:
            text.encode("utf-8")
        except UnicodeEncodeError as error:
            raise ValueError("Decoded output contains invalid Unicode text.") from error
        return text

    def _experiment(self, text, pipelines, key, keywords, chunk_size, noise_count):
        self._settings(chunk_size, noise_count)
        report = lab.build_report(
            text, pipelines, key=key, keywords=keywords,
            chunk_size=chunk_size, noise_count=noise_count,
        )
        lab.validate_report(report)
        notice = ""
        try:
            history_path = lab.save_history(report)
        except (ValueError, OSError, RecursionError) as error:
            history_path = None
            notice = f"Result is ready, but history could not be saved: {error}"
        self.report = report
        self.history_path = history_path
        self.chunk_size, self.noise_count = chunk_size, noise_count
        return {
            "report": report,
            "output": report["results"][0]["output"],
            "notice": notice,
            "restored": all(result["round_trip_ok"] for result in report["results"]),
        }

    def transform(self, text, methods, key=None, chunk_size=3, noise_count=1, keywords=None):
        """Apply an ordered pipeline and autosave; default to no keyword scan."""
        if not isinstance(methods, (list, tuple)):
            raise ValueError("Choose an ordered list of transformation methods.")
        return self._experiment(
            text, [list(methods)], key, [] if keywords is None else keywords,
            chunk_size, noise_count,
        )

    def compare(self, text, key, keywords, chunk_size=3, noise_count=1):
        """Compare every standard pipeline; None keywords selects lab defaults."""
        return self._experiment(
            text, lab.comparison_pipelines(), key, keywords, chunk_size, noise_count,
        )

    def decode(self, text, method, key=None):
        """Decode a single output, preserving meaningful source whitespace."""
        lab.check_text(text, lab.MAX_OUTPUT_CHARS)
        if not isinstance(method, str) or method not in lab.METHODS:
            raise ValueError("Choose a supported decoding method.")
        if method == "insert":
            raise ValueError("Restore inserted characters using their saved bundle.")
        if method in {"base64", "xor", "split", "escape"}:
            text = text.strip()
        decoded = self._checked_decoded(lab.reverse_layer(text, method, key=key))
        self.decoded_text = decoded
        return decoded

    def decode_layers(self, text, methods, key=None):
        """Reverse an ordered pipeline when no layer needs saved metadata."""
        lab.check_text(text, lab.MAX_OUTPUT_CHARS)
        if not isinstance(methods, (list, tuple)) or not 1 <= len(methods) <= lab.MAX_LAYERS:
            raise ValueError(f"Choose between 1 and {lab.MAX_LAYERS} transformation methods.")
        methods = list(methods)
        if any(not isinstance(method, str) or method not in lab.METHODS for method in methods):
            raise ValueError("Choose supported decoding methods in their original encoding order.")
        if "insert" in methods:
            raise ValueError("Use a saved bundle for inserted characters.")
        output = text.strip() if methods[-1] in {"base64", "xor", "split", "escape"} else text
        for method in reversed(methods):
            output = self._checked_decoded(lab.reverse_layer(output, method, key=key))
        self.decoded_text = output
        return output

    def restore_data(self, bundle, key=None):
        """Restore an already loaded bundle and commit only verified text."""
        restored = self._checked_decoded(lab.restore_bundle(bundle, key))
        self.decoded_text = restored
        return restored

    def restore(self, path, key=None):
        """Restore a bundle and verify its source checksum before committing."""
        bundle = lab.read_bundle_file(path)
        return self.restore_data(bundle, key)

    def load_report(self, path):
        """Open a valid report without copying it into experiment history."""
        report = lab.read_report_file(path)
        history_path = Path(path).expanduser().resolve()
        self.report, self.history_path = report, history_path
        return report

    def histories(self):
        """List saved experiment paths and labels; validate on opening."""
        return [
            {"path": path, "label": lab.history_label(path)}
            for path in lab.list_history_files()
        ]

    def bundles(self):
        """List valid standalone bundles without asking for or storing keys."""
        return lab.list_saved_bundles()

    def run_tests(self):
        """Run isolated built-in checks without replacing experiment state."""
        result = lab.run_self_tests()
        self.self_test = result
        return result

    def _current_report(self):
        if self.report is None:
            raise ValueError("Run an experiment or open a saved report first.")
        lab.validate_report(self.report)
        return self.report

    @staticmethod
    def _variant(report, variant):
        if type(variant) is not int or not 0 <= variant < len(report["results"]):
            raise ValueError(f"Choose a result from 1 to {len(report['results'])}.")
        return report["results"][variant]

    def export(self, kind, path, variant=0):
        """Export exact data through exclusive-create backend writers.

        ``variant`` is a zero-based result index for bundle/output exports.
        Decoded text and self-test exports do not require an experiment report.
        """
        allowed = {"json", "html", "csv", "bundle", "output", "source", "decoded", "self_test"}
        if not isinstance(kind, str) or kind not in allowed:
            raise ValueError("Choose JSON, HTML, CSV, bundle, output, source, decoded, or self_test export.")
        if kind == "decoded":
            if self.decoded_text is None:
                raise ValueError("Decode or restore some text first.")
            return lab.write_text_output(self.decoded_text, path)
        if kind == "self_test":
            if self.self_test is None:
                raise ValueError("Run the toolkit self-test first.")
            return lab.write_json(self.self_test, path)
        report = self._current_report()
        if kind == "json":
            return lab.write_json(report, path)
        if kind == "html":
            return lab.write_html_report(report, path)
        if kind == "csv":
            return lab.write_csv_report(report, path)
        if kind == "source":
            return lab.write_text_output(report["original"], path)
        result = self._variant(report, variant)
        if kind == "bundle":
            return lab.write_json(result["bundle"], path)
        return lab.write_text_output(result["output"], path)



    def load_binary(self, path):
        data = lab.read_binary_file(path)
        name = Path(path).name
        self.binary_data, self.binary_source_name = data, name
        self.binary_bundle, self.restored_binary = None, None
        return {"name": name, "size": len(data), "preview": lab.binary_preview(data)}

    def encode_binary(self, method, key=None):
        if self.binary_data is None:
            raise ValueError("Choose a binary file first.")
        bundle = lab.encode_binary(self.binary_data, method, key, self.binary_source_name)
        restored = lab.restore_binary_bundle(bundle, key)
        self.binary_bundle, self.restored_binary = bundle, restored
        return bundle

    def load_binary_bundle(self, path):
        bundle = lab.read_binary_bundle(path)
        self.binary_bundle = bundle
        self.binary_data, self.restored_binary = None, None
        self.binary_source_name = bundle["source_name"]
        return bundle

    def restore_binary(self, key=None):
        if self.binary_bundle is None:
            raise ValueError("Open a binary bundle or encode a file first.")
        data = lab.restore_binary_bundle(self.binary_bundle, key)
        self.binary_data = self.restored_binary = data
        self.binary_source_name = self.binary_bundle["source_name"]
        return data

    def compare_behavior(self, demo_id, methods, key=None):
        report = lab.compare_demo_behavior(demo_id, methods, key)
        self.behavior_report = report
        return report
