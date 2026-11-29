"""Exclusive file writers, saved bundles and experiment history."""

from datetime import datetime, timezone
from pathlib import Path
import json
import re
import tempfile
from . import config
from .common import (
    check_text,
)
from .config import (
    MAX_FILE_BYTES,
    MAX_REPORT_FILE_BYTES,
)
from .experiments import (
    validate_report,
)
from .transforms import (
    validate_bundle,
)


def write_json(data, path):
    """Save without replacing an existing file."""
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return destination.resolve()


def read_bundle_file(path):
    source = Path(path).expanduser()
    if source.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Bundle file is too large.")
    def reject_constant(value):
        raise ValueError(f"Invalid JSON number: {value}")

    bundle = json.loads(source.read_text(encoding="utf-8-sig"), parse_constant=reject_constant)
    return validate_bundle(bundle)


def list_saved_bundles(directory=None):
    """List standalone bundles in the reports folder without loading XOR keys."""
    directory = Path(directory) if directory is not None else config.REPORTS_DIR
    if not directory.exists():
        return []
    entries = []
    for path in directory.iterdir():
        try:
            if not path.is_file() or path.suffix.lower() != ".json":
                continue
            bundle = read_bundle_file(path)
            methods = [layer["method"] for layer in bundle["layers"]]
            entries.append({
                "path": path,
                "methods": methods,
                "xor_key_required": "xor" in methods,
                "modified_ns": path.stat().st_mtime_ns,
            })
        except (ValueError, OSError, RecursionError):
            continue
    return sorted(entries, key=lambda entry: (entry["modified_ns"], entry["path"].name), reverse=True)


def write_text_output(text, path):
    """Write exact UTF-8 text without adding a newline or replacing a file."""
    check_text(text)
    text.encode("utf-8")
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return destination.resolve()


def read_report_file(path):
    source = Path(path).expanduser()
    if source.stat().st_size > MAX_REPORT_FILE_BYTES:
        raise ValueError("Report file is too large.")

    def reject_constant(value):
        raise ValueError(f"Invalid JSON number: {value}")

    report = json.loads(source.read_text(encoding="utf-8-sig"), parse_constant=reject_constant)
    return validate_report(report)


def save_history(report, directory=None):
    """Publish a complete history file with an atomic rename."""
    validate_report(report)
    directory = Path(directory) if directory is not None else config.HISTORY_DIR
    directory.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n",
            prefix=".experiment-", suffix=".tmp", dir=directory, delete=False,
        ) as handle:
            temporary = Path(handle.name)
            json.dump(report, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        if temporary.stat().st_size > MAX_REPORT_FILE_BYTES:
            raise ValueError("Experiment exceeds the history file size limit.")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        token = temporary.stem.removeprefix(".experiment-")
        destination = directory / f"experiment_{stamp}_{token}.json"
        temporary.replace(destination)
        temporary = None
        return destination.resolve()
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def list_history_files(directory=None):
    directory = Path(directory) if directory is not None else config.HISTORY_DIR
    return sorted(
        (path for path in directory.glob("experiment_*.json") if path.is_file()),
        key=lambda path: path.name, reverse=True,
    )


def load_latest_experiment(directory=None):
    for path in list_history_files(directory):
        try:
            return read_report_file(path), path
        except (ValueError, OSError, RecursionError):
            continue
    return None, None


def history_label(path):
    match = re.match(r"experiment_(\d{8}_\d{6})_", path.stem)
    if match:
        try:
            value = datetime.strptime(match.group(1), "%Y%m%d_%H%M%S")
            return value.strftime("%d %b %Y, %H:%M:%S UTC")
        except ValueError:
            pass
    return path.stem
