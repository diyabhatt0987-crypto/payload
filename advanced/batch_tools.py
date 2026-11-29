"""PayloadLab batch transformations; input files are data and are never run.

The toolkit module is injected by the CLI/GUI, or imported lazily by run_batch.
Only metadata is retained in the batch report. Each file is processed on its own.
"""

import csv
import json
import os
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path


BATCH_REPORT_FORMAT = "payloadlab-batch-report"
MAX_BATCH_FILES = 25
MAX_FILE_INPUT_BYTES = 400_000
MAX_BATCH_INPUT_BYTES = 5_000_000
from payloadlab.config import MAX_INPUT_CHARS as MAX_TEXT_CHARACTERS


def _error_text(error, key=None):
    text = f"{type(error).__name__}: {error}"
    if isinstance(key, str) and key:
        text = text.replace(key, "[redacted key]")
    return text.encode("utf-8", errors="backslashreplace").decode("utf-8")[:700]


def _safe_folder_name(name):
    forbidden = '<>:"/\\|?*'
    safe = "".join("_" if char in forbidden or ord(char) < 32 or ord(char) == 127 else char for char in name)
    return safe.strip(" .")[:80].rstrip(" .") or "file"


def _write_text(path, text):
    created, complete = False, False
    try:
        with path.open("x", encoding="utf-8", newline="") as handle:
            created = True
            handle.write(text)
        complete = True
    finally:
        if created and not complete:
            path.unlink(missing_ok=True)


def _write_json(path, data):
    created, complete = False, False
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            created = True
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        complete = True
    finally:
        if created and not complete:
            path.unlink(missing_ok=True)


def _spreadsheet_text(value):
    text = "" if value is None else str(value)
    index = 0
    while index < len(text) and (text[index].isspace() or ord(text[index]) < 32
                                or ord(text[index]) == 127 or text[index] == "\ufeff"):
        index += 1
    leading_control = bool(text) and (ord(text[0]) < 32 or ord(text[0]) == 127)
    return "'" + text if leading_control or text[index:index + 1] in ("=", "+", "-", "@") else text


def _write_csv(path, report):
    created, complete = False, False
    fields = ["index", "source_name", "source_path", "status", "error", "input_bytes",
              "output_bytes", "restored_exactly", "output_path", "bundle_path"]
    try:
        with path.open("x", encoding="utf-8-sig", newline="") as handle:
            created = True
            writer = csv.writer(handle)
            writer.writerow(["methods_in_order"] + fields)
            for row in report["rows"]:
                values = [_spreadsheet_text(" -> ".join(report["methods"]))]
                for field in fields:
                    value = row.get(field)
                    if field == "restored_exactly":
                        values.append("Yes" if value else "No")
                    elif field in {"index", "input_bytes", "output_bytes"}:
                        values.append("" if value is None else value)
                    else:
                        values.append(_spreadsheet_text(value))
                writer.writerow(values)
        complete = True
    finally:
        if created and not complete:
            path.unlink(missing_ok=True)


def _prepare(paths, methods, key, chunk_size, noise_count, toolkit, cancel_event, output_parent):
    if not isinstance(paths, (list, tuple)) or not 1 <= len(paths) <= MAX_BATCH_FILES:
        raise ValueError(f"Choose between 1 and {MAX_BATCH_FILES} explicit file paths.")
    if not callable(getattr(toolkit, "transform_text", None)) or not callable(getattr(toolkit, "restore_bundle", None)):
        raise ValueError("The toolkit must provide transform_text and restore_bundle.")
    known_methods = getattr(toolkit, "METHODS", {})
    layer_limit = getattr(toolkit, "MAX_LAYERS", 8)
    if type(layer_limit) is not int or not 1 <= layer_limit <= 8:
        raise ValueError("The toolkit layer limit is invalid.")
    if not isinstance(methods, (list, tuple)) or not 1 <= len(methods) <= layer_limit:
        raise ValueError(f"Choose an ordered list of 1 to {layer_limit} methods.")
    if any(not isinstance(method, str) or method not in known_methods for method in methods):
        raise ValueError("Choose supported transformation method names.")
    methods = list(methods)  # Repeated methods are intentional ordered layers.
    for value, name, maximum in [(chunk_size, "Chunk size", 1000), (noise_count, "Noise count", 10)]:
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValueError(f"{name} must be an integer from 1 to {maximum}.")
    if "xor" in methods:
        if not isinstance(key, str) or not key:
            raise ValueError("An XOR pipeline requires a nonempty text key.")
        key.encode("utf-8")
    if cancel_event is not None and not callable(getattr(cancel_event, "is_set", None)):
        raise ValueError("Cancellation must provide an is_set() event method.")
    limit = getattr(toolkit, "MAX_INPUT_CHARS", MAX_TEXT_CHARACTERS)
    if type(limit) is not int or limit < 1:
        raise ValueError("The toolkit text limit is invalid.")
    limit = min(limit, MAX_TEXT_CHARACTERS)
    parent = Path(output_parent).expanduser() if output_parent is not None else Path(
        getattr(getattr(toolkit, "config", toolkit), "REPORTS_DIR", Path(__file__).resolve().parents[1] / "reports")
    ) / "batches"
    parent = parent.resolve()
    if parent.exists() and not parent.is_dir():
        raise ValueError("Choose a directory for batch output.")
    prepared, seen_paths, seen_files, total = [], set(), set(), 0
    for item in paths:
        try:
            value = os.fspath(item)
        except TypeError as error:
            raise ValueError("Each input must be an explicit file path.") from error
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Each input must be a nonempty text file path.")
        value.encode("utf-8")
        path = Path(value).expanduser().resolve()
        identity = os.path.normcase(str(path))
        if identity in seen_paths:
            raise ValueError("The same input file was selected more than once.")
        seen_paths.add(identity)
        info = {"path": path, "size": None, "pre_error": "", "is_directory": False}
        try:
            details = path.stat()
            info["size"] = details.st_size
            info["is_directory"] = stat.S_ISDIR(details.st_mode)
            if not stat.S_ISREG(details.st_mode):
                info["pre_error"] = "Input is not a regular file."
            else:
                file_id = (details.st_dev, details.st_ino)
                if details.st_ino and file_id in seen_files:
                    raise ValueError("The same input file was selected through another path.")
                if details.st_ino:
                    seen_files.add(file_id)
                if details.st_size > MAX_FILE_INPUT_BYTES:
                    info["pre_error"] = f"Input exceeds the {MAX_FILE_INPUT_BYTES:,}-byte per-file limit."
                else:
                    total += details.st_size
        except OSError as error:
            info["pre_error"] = _error_text(error)
        if not info["is_directory"] and (parent == path or path in parent.parents):
            raise ValueError("The output directory must not be an input file or inside an input file path.")
        prepared.append(info)
    if total > MAX_BATCH_INPUT_BYTES:
        raise ValueError(f"Selected eligible files exceed the {MAX_BATCH_INPUT_BYTES:,}-byte total input limit.")
    return prepared, methods, parent, limit


def _save_artifacts(directory, index, source_name, output, bundle):
    folder = directory / f"{index:03d}_{_safe_folder_name(source_name)}"
    folder.mkdir()  # Exclusive new numbered subfolder; sources are never written.
    output_path, bundle_path = folder / "outputs.txt", folder / "bundle.json"
    complete = False
    try:
        _write_text(output_path, output)
        _write_json(bundle_path, bundle)
        complete = True
        return output_path, bundle_path
    finally:
        if not complete:
            for path in (output_path, bundle_path):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            try:
                folder.rmdir()  # Nonrecursive: never remove another party's files.
            except OSError:
                pass


def run_batch(paths, methods, key=None, output_parent=None, chunk_size=3, noise_count=1,
              toolkit=None, cancel_event=None):
    """Transform explicit UTF-8 files with bounded reads and between-file cancel.

    Global option/duplicate/aggregate-size errors raise before output creation.
    Individual file failures are rows and do not stop later files. Output and
    bundle files are written only after exact restoration succeeds. Keys are
    passed to the toolkit transiently and are never included in batch metadata.
    """
    if toolkit is None:
        from payloadlab import api as toolkit
    prepared, methods, parent, character_limit = _prepare(
        paths, methods, key, chunk_size, noise_count, toolkit, cancel_event, output_parent,
    )
    parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    directory = Path(tempfile.mkdtemp(prefix=f"batch_{stamp}_", dir=parent)).resolve()
    report = {
        "format": BATCH_REPORT_FORMAT, "version": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "methods": methods, "output_directory": str(directory), "rows": [],
        "summary_json_path": str(directory / "summary.json"),
        "summary_csv_path": str(directory / "summary.csv"),
        "notice": "",
    }
    cancelled, bytes_used = False, 0
    for index, info in enumerate(prepared, 1):
        path = info["path"]
        row = {"index": index, "source_name": path.name, "source_path": str(path),
               "status": "error", "error": "", "output_path": None, "bundle_path": None,
               "input_bytes": None, "output_bytes": None, "restored_exactly": False}
        if cancelled or (cancel_event is not None and cancel_event.is_set()):
            cancelled = True
            row["status"] = "cancelled"
            report["rows"].append(row)
            continue
        try:
            if info["pre_error"]:
                row["input_bytes"] = info["size"]
                raise ValueError(info["pre_error"])
            remaining = max(0, MAX_BATCH_INPUT_BYTES - bytes_used)
            allowed = min(MAX_FILE_INPUT_BYTES, remaining)
            with path.open("rb") as handle:
                raw = handle.read(allowed + 1)
            row["input_bytes"] = len(raw)
            bytes_used += min(len(raw), remaining)
            if len(raw) > allowed:
                raise ValueError("Input grew beyond the remaining batch or per-file byte limit.")
            text = raw.decode("utf-8")  # Binary read avoids any CRLF/NUL conversion.
            if len(text) > character_limit:
                raise ValueError(f"Input exceeds the {character_limit:,}-character text limit.")
            bundle = toolkit.transform_text(text, methods, key=key, chunk_size=chunk_size, noise_count=noise_count)
            restored = toolkit.restore_bundle(bundle, key)
            if not isinstance(restored, str) or restored != text:
                raise ValueError("Exact text restoration failed; no output was saved.")
            output = bundle["output"]
            if not isinstance(output, str):
                raise ValueError("The toolkit returned a non-text output.")
            output_bytes = output.encode("utf-8")
            output_path, bundle_path = _save_artifacts(directory, index, path.name, output, bundle)
            row.update(status="ok", output_path=str(output_path), bundle_path=str(bundle_path),
                       output_bytes=len(output_bytes), restored_exactly=True)
        except Exception as error:
            row["error"] = _error_text(error, key)
        report["rows"].append(row)
    report["summary"] = {
        "total": len(report["rows"]),
        "succeeded": sum(row["status"] == "ok" for row in report["rows"]),
        "failed": sum(row["status"] == "error" for row in report["rows"]),
        "cancelled": sum(row["status"] == "cancelled" for row in report["rows"]),
    }
    warnings = []
    try:
        _write_csv(Path(report["summary_csv_path"]), report)
    except Exception as error:
        report["summary_csv_path"] = None
        warnings.append("CSV summary could not be saved: " + _error_text(error, key))
    report["notice"] = " ".join(warnings)
    try:
        _write_json(Path(report["summary_json_path"]), report)
    except Exception as error:
        report["summary_json_path"] = None
        warnings.append("JSON summary could not be saved: " + _error_text(error, key))
        report["notice"] = " ".join(warnings)
    return report
