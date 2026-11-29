"""Terminal interface for PayloadLab.

The menus in this module collect input and display results. Transformation,
analysis and report operations belong to payloadlab.api; mutable project
folders are read from payloadlab.config when an action runs.
"""

from datetime import datetime
from pathlib import Path

from . import api as lab
from . import config


def browse_saved_bundles():
    try:
        entries = lab.list_saved_bundles()
    except OSError as error:
        print(f"Could not list saved bundles: {error}")
        return None
    if not entries:
        print("No valid bundles found in reports. Save one from Reports or enter its path.")
        return None
    page, page_size = 0, 10
    while True:
        current = entries[page * page_size:(page + 1) * page_size]
        options = []
        for entry in current:
            name = entry["path"].name.encode("utf-8", errors="backslashreplace").decode("utf-8")
            label = f"{name} | {' -> '.join(entry['methods'])}"
            options.append((entry["path"], label))
        if (page + 1) * page_size < len(entries):
            options.append(("next", "Next page"))
        if page:
            options.append(("previous", "Previous page"))
        selected = menu(f"Saved bundles - page {page + 1}", options)
        if selected is None:
            return None
        if selected == "next":
            page += 1
        elif selected == "previous":
            page -= 1
        else:
            return selected


def remember_experiment(state, report):
    """Keep a successful result usable even if automatic history saving fails."""
    state["report"] = report
    try:
        state["history_path"] = lab.save_history(report)
    except (ValueError, OSError, RecursionError) as error:
        state["history_path"] = None
        print(f"Result is ready, but history could not be saved: {error}")


def initial_state():
    state = {
        "report": None, "chunk_size": 3, "noise_count": 1,
        "history_path": None, "decoded_text": None, "self_test": None,
    }
    try:
        previous, path = lab.load_latest_experiment()
        if previous is not None:
            state["report"], state["history_path"] = previous, path
            print("Previous experiment loaded. Open Reports to view it.")
    except OSError as error:
        print(f"Experiment history is unavailable: {error}")
    return state


def history_menu(state):
    try:
        paths = lab.list_history_files()
    except OSError as error:
        print(f"Could not list history: {error}")
        return
    if not paths:
        print("No history yet. New experiments are saved here automatically.")
        return
    page, page_size = 0, 10
    while True:
        current = paths[page * page_size:(page + 1) * page_size]
        options = [(path, lab.history_label(path)) for path in current]
        if (page + 1) * page_size < len(paths):
            options.append(("next", "Next page"))
        if page:
            options.append(("previous", "Previous page"))
        selected = menu(f"Experiment history - page {page + 1}", options)
        if selected is None:
            return
        if selected == "next":
            page += 1
            continue
        if selected == "previous":
            page -= 1
            continue
        try:
            report = lab.read_report_file(selected)
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not open that experiment: {error}")
            continue
        state["report"], state["history_path"] = report, selected
        print("Previous experiment opened.")
        show_report(report)
        return


def show_self_test(result):
    print("\n--- Toolkit self-test ---")
    for check in result["checks"]:
        status = "PASS" if check["passed"] else "FAIL"
        print(f"[{status}] {check['name']}")
        if check["detail"]:
            print("  Reason:", check["detail"])
    summary = result["summary"]
    print(f"\nPassed: {summary['passed']}/{summary['total']} | Failed: {summary['failed']}")


def self_test_menu(state):
    while True:
        choice = menu("Toolkit self-test", [
            ("run", "Run all built-in tests"),
            ("show", "Show last self-test results"),
            ("save", "Save self-test results as JSON"),
        ])
        if choice is None:
            return
        if choice == "run":
            state["self_test"] = lab.run_self_tests()
            show_self_test(state["self_test"])
        else:
            result = state.get("self_test")
            if result is None:
                print("Run the self-test first.")
            elif choice == "show":
                show_self_test(result)
            else:
                save_data(result, "self_test", file_format="json")


def preview(text, maximum=500):
    return text if len(text) <= maximum else text[:maximum] + "\n... [save the JSON report for the full output]"


def menu(title, options, back_label="Back"):
    """Ask for one numbered choice at a time and retry invalid choices."""
    choices = {str(index): value for index, (value, _) in enumerate(options, 1)}
    while True:
        print(f"\n--- {title} ---")
        for index, (_, label) in enumerate(options, 1):
            print(f"{index}. {label}")
        print(f"0. {back_label}")
        choice = input("Enter choice: ").strip()
        if choice == "0":
            return None
        if choice in choices:
            return choices[choice]
        print(f"Please enter one number from 0 to {len(options)}.")


def show_report(report):
    print("\n--- Experiment summary ---")
    print("Original:", preview(report["original"]))
    print("Original keyword matches:", ", ".join(report["original_scan"]["matches"]) or "none")
    print()
    print(f"{'Method / layers':<38} {'Keyword match':<16} {'Restored exactly':<18}")
    print("-" * 74)
    for result in report["results"]:
        label = " -> ".join(result["methods"])
        match = "Yes" if result["transformed_scan"]["matched"] else "No"
        restored = "Yes" if result["round_trip_ok"] else "No"
        print(f"{label:<38} {match:<16} {restored:<18}")
    summary = report["summary"]
    print(f"\nExact restorations: {summary['exact_restorations']}/{summary['variants_tested']}")
    print("Keyword checks are simulated; they are not antivirus/EDR test results.")


def show_result(report, index=0):
    result = report["results"][index]
    print("\nMethod:", " -> ".join(result["methods"]))
    print("Output:", preview(result["output"]))
    print("Original restored:", result["round_trip_ok"])
    if any(layer["method"] == "insert" for layer in result["bundle"]["layers"]):
        print("To restore this output later, save its bundle from Reports.")


def read_text_input(limit=lab.MAX_INPUT_CHARS, prompt="Enter text: "):
    while True:
        source = menu("Input", [("text", "Type text"), ("file", "Read a UTF-8 text file")])
        if source is None:
            return None
        try:
            if source == "text":
                text = input(prompt)
            else:
                path = Path(input("Enter file path: ").strip()).expanduser()
                if path.stat().st_size > lab.MAX_FILE_BYTES:
                    raise ValueError("Input file is too large.")
                with path.open("r", encoding="utf-8", newline="") as handle:
                    text = handle.read()
            lab.check_text(text, limit)
            return text
        except (ValueError, OSError) as error:
            print(f"Could not read input: {error}")


def choose_methods(multiple=False, allowed=None, initial_methods=None):
    allowed = list(lab.METHODS) if allowed is None else list(allowed)
    options = [(method, lab.METHODS[method]) for method in allowed]
    if not multiple:
        selected = menu("Choose method", options)
        return [selected] if selected is not None else None
    selected = list(initial_methods) if initial_methods is not None else []
    while True:
        print("\nSelected layers:", " -> ".join(selected) or "none")
        choice = menu(
            "Build layers - choose one method at a time",
            options + [("apply", "Apply selected layers"), ("undo", "Remove last layer")],
        )
        if choice is None:
            return None
        if choice == "apply":
            if selected:
                return selected
            print("Add at least one method first.")
        elif choice == "undo":
            if selected:
                selected.pop()
            else:
                print("No layer to remove.")
        elif len(selected) >= lab.MAX_LAYERS:
            print(f"The limit is {lab.MAX_LAYERS} layers. Apply or remove a layer.")
        else:
            selected.append(choice)


def read_key(methods):
    if "xor" not in methods:
        return None
    while True:
        key = input("Enter XOR key: ")
        if key:
            return key
        print("The key cannot be empty. Please enter a key.")


def read_keywords():
    while True:
        choice = menu("Detection keywords", [
            ("defaults", "Use sample keywords"),
            ("custom", "Enter my own keywords"),
            ("none", "Use no keywords"),
        ])
        if choice is None:
            return None
        if choice == "defaults":
            print("Keywords:", ", ".join(lab.DEFAULT_KEYWORDS))
            return list(lab.DEFAULT_KEYWORDS)
        if choice == "none":
            return []
        print("Enter one keyword at a time. Press Enter on an empty line to finish.")
        keywords = []
        while True:
            keyword = input(f"Keyword {len(keywords) + 1}: ")
            if not keyword.strip():
                return keywords
            keywords = lab.normalise_keywords(keywords + [keyword])


def read_integer(prompt, default, maximum):
    while True:
        value = input(f"{prompt} (1-{maximum}; Enter uses {default}): ").strip()
        try:
            return lab.positive_integer(int(value) if value else default, prompt, maximum)
        except ValueError:
            print(f"Enter a whole number from 1 to {maximum}.")


def settings_menu(state):
    while True:
        choice = menu("Obfuscation settings", [
            ("chunk", f"Characters per chunk (current: {state['chunk_size']})"),
            ("noise", f"Noise characters added per character (current: {state['noise_count']})"),
        ])
        if choice is None:
            return
        if choice == "chunk":
            state["chunk_size"] = read_integer("Characters per chunk", state["chunk_size"], 1000)
        else:
            state["noise_count"] = read_integer("Noise characters", state["noise_count"], 10)


def run_transform(state, methods):
    text = read_text_input()
    if text is None:
        return False
    key = read_key(methods)
    report = lab.build_report(
        text, [methods], key, keywords=[],
        chunk_size=state["chunk_size"], noise_count=state["noise_count"],
    )
    remember_experiment(state, report)
    show_result(report)
    return True


def transform_menu(state, obfuscation=False):
    methods = ["insert", "split", "escape", "reverse"] if obfuscation else ["base64", "xor", "rot13"]
    options = [(method, lab.METHODS[method]) for method in methods]
    if obfuscation:
        options.append(("settings", "Change chunk size / insertion settings"))
    while True:
        choice = menu("String obfuscation" if obfuscation else "Encode", options)
        if choice is None:
            return
        try:
            if choice == "settings":
                settings_menu(state)
            else:
                run_transform(state, [choice])
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not complete this action: {error}")


def restore_saved_bundle(state=None):
    while True:
        source = menu("Restore saved bundle", [
            ("browse", "Choose from saved bundles"),
            ("path", "Enter a bundle file path"),
        ])
        if source is None:
            return None
        try:
            if source == "browse":
                path = browse_saved_bundles()
                if path is None:
                    continue
            else:
                path = input("Enter bundle JSON path (Enter to go back): ").strip()
                if not path:
                    continue
            bundle = lab.read_bundle_file(path)
            uses_xor = any(layer["method"] == "xor" for layer in bundle["layers"])
            while True:
                key = read_key(["xor"] if uses_xor else [])
                try:
                    restored = lab.restore_bundle(bundle, key)
                except (ValueError, RecursionError) as error:
                    print(f"Could not restore bundle: {error}")
                    if uses_xor:
                        retry = menu("Restore options", [
                            ("key", "Try another XOR key"),
                            ("bundle", "Choose another bundle"),
                        ])
                        if retry == "key":
                            continue
                    break
                print("Restored text:", restored)
                print("Source checksum matched: True")
                print("You can save this text using Reports > Export text.")
                if state is not None:
                    state["decoded_text"] = restored
                return restored
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not restore bundle: {error}")


def decode_menu(state=None):
    options = [
        (method, lab.METHODS[method])
        for method in ["base64", "xor", "rot13", "split", "escape", "reverse"]
    ] + [("bundle", "Restore a saved bundle (including inserted characters)")]
    while True:
        method = menu("Decode", options)
        if method is None:
            return
        try:
            if method == "bundle":
                restore_saved_bundle(state)
                continue
            text = read_text_input(lab.MAX_OUTPUT_CHARS, "Enter encoded text: ")
            if text is None:
                continue
            if method in {"base64", "xor", "split", "escape"}:
                text = text.strip()
            key = read_key([method])
            restored = lab.reverse_layer(text, method, key=key)
            lab.check_text(restored)
            restored.encode("utf-8")
            print("Decoded text:", restored)
            print("You can save this text using Reports > Export text.")
            if method == "xor":
                print("Use a saved bundle to verify that the key restores the original exactly.")
            if state is not None:
                state["decoded_text"] = restored
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not decode: {error}")


def advanced_menu(state):
    while True:
        choice = menu("Advanced tools", [
            ("layers", "Apply multiple layers"),
            ("compare", "Compare methods with keyword detection"),
            ("sample", "Run sample comparison"),
            ("settings", "Change obfuscation settings"),
            ("self_test", "Toolkit self-test"),
        ])
        if choice is None:
            return
        try:
            if choice == "layers":
                draft = []
                while True:
                    methods = choose_methods(multiple=True, initial_methods=draft)
                    if methods is None:
                        break
                    draft = methods
                    if run_transform(state, methods):
                        break
            elif choice == "settings":
                settings_menu(state)
            elif choice == "self_test":
                self_test_menu(state)
            elif choice == "sample":
                print("Sample text:", lab.SAMPLE_TEXT)
                print("Sample XOR key: lab-key")
                report = lab.build_report(lab.SAMPLE_TEXT, lab.comparison_pipelines(), "lab-key")
                remember_experiment(state, report)
                show_report(report)
            else:
                text = read_text_input()
                if text is None:
                    continue
                key = read_key(["xor"])
                keywords = read_keywords()
                if keywords is None:
                    continue
                report = lab.build_report(
                    text, lab.comparison_pipelines(), key, keywords,
                    state["chunk_size"], state["noise_count"],
                )
                remember_experiment(state, report)
                show_report(report)
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not complete this action: {error}")


def choose_variant(report):
    if len(report["results"]) == 1:
        return 0
    return menu("Choose result", [
        (index, " -> ".join(result["methods"]))
        for index, result in enumerate(report["results"])
    ])


def save_data(data, prefix, file_format="json", writer=None):
    writers = {
        "json": lab.write_json, "html": lab.write_html_report,
        "txt": lab.write_text_output, "csv": lab.write_csv_report,
        "bin": lab.write_binary_output, "svg": lab.write_diagram_svg,
    }
    if not isinstance(file_format, str) or file_format not in writers:
        raise ValueError("Choose JSON, HTML, TXT, CSV, BIN, or SVG output.")
    writer = writers[file_format] if writer is None else writer
    if not callable(writer):
        raise ValueError("Choose a supported output writer.")
    while True:
        location = menu("Save location", [
            ("default", "Save in the project's reports folder"),
            ("custom", "Enter a different file path"),
        ])
        if location is None:
            return False
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        if location == "default":
            path = config.REPORTS_DIR / f"{prefix}_{stamp}.{file_format}"
        else:
            entered = input(f"Enter output {file_format.upper()} file path: ").strip()
            if not entered:
                print("Please enter a file path.")
                continue
            path = Path(entered).expanduser()
        try:
            print("Saved:", writer(data, path))
            return True
        except FileExistsError:
            print("That file already exists. Choose another file name.")
        except (ValueError, OSError) as error:
            print(f"Could not save: {error}")


def export_text_menu(state):
    while True:
        report = state.get("report")
        options = []
        if report is not None:
            options.extend([
                ("encoded", "Encoded / obfuscated output"),
                ("source", "Original input text"),
            ])
        if state.get("decoded_text") is not None:
            options.append(("decoded", "Last decoded / restored text (this run)"))
        if not options:
            print("Encode or decode some text first.")
            return
        choice = menu("Export text", options)
        if choice is None:
            return
        if choice == "encoded":
            while True:
                index = choose_variant(report)
                if index is None:
                    break
                text = report["results"][index]["output"]
                if save_data(text, "encoded", file_format="txt"):
                    return
                if len(report["results"]) == 1:
                    break
        else:
            text = report["original"] if choice == "source" else state["decoded_text"]
            prefix = "source" if choice == "source" else "decoded"
            if save_data(text, prefix, file_format="txt"):
                return


def reports_menu(state):
    while True:
        choice = menu("Reports", [
            ("summary", "Show experiment summary"),
            ("result", "Show a result / encoded output"),
            ("report", "Save full JSON report"),
            ("bundle", "Save a restorable JSON bundle"),
            ("html", "Save HTML comparison report"),
            ("history", "Open previous experiment"),
            ("text", "Export text to a .txt file"),
            ("csv", "Save CSV comparison table"),
        ])
        if choice is None:
            return
        if choice == "history":
            history_menu(state)
            continue
        if choice == "text":
            export_text_menu(state)
            continue
        report = state["report"]
        if report is None:
            print("Run an experiment first, or choose 6 to open history.")
            continue
        if choice == "summary":
            show_report(report)
        elif choice == "report":
            save_data(report, "report")
        elif choice == "html":
            save_data(report, "report", file_format="html")
        elif choice == "csv":
            save_data(report, "comparison", file_format="csv")
        else:
            while True:
                index = choose_variant(report)
                if index is None:
                    break
                if choice == "result":
                    show_result(report, index)
                    break
                saved = save_data(report["results"][index]["bundle"], "bundle")
                if saved or len(report["results"]) == 1:
                    break


def show_binary_result(state):
    """Show encoded text and a hex preview, without treating bytes as a script."""
    bundle = state.get("binary_bundle")
    if bundle is None:
        raise ValueError("Encode a binary file or restore a binary bundle first.")
    lab.validate_binary_bundle(bundle)
    print("\n--- Binary result ---")
    print("Source filename:", bundle["source_name"])
    print("Method:", bundle["method"])
    print("Source bytes:", bundle["source_bytes"])
    print("Source SHA-256:", bundle["source_sha256"])
    print("Encoded output:", preview(bundle["output"]))
    restored = state.get("binary_restored")
    if restored is not None:
        print("Exact byte restoration verified: True")
        print(lab.binary_preview(restored))


def browse_binary_bundles():
    """Choose a saved binary bundle by number without requesting any keys."""
    entries = lab.list_binary_bundles()
    if not entries:
        print("No binary bundles found. Save one first, or enter its path.")
        return None
    page, page_size = 0, 10
    while True:
        current = entries[page * page_size:(page + 1) * page_size]
        options = []
        for entry in current:
            name = entry["path"].name.encode("utf-8", errors="backslashreplace").decode("utf-8")
            options.append((entry["path"], f"{name} | {entry['method']}"))
        if (page + 1) * page_size < len(entries):
            options.append(("next", "Next page"))
        if page:
            options.append(("previous", "Previous page"))
        selected = menu(f"Binary bundles - page {page + 1}", options)
        if selected is None:
            return None
        if selected == "next":
            page += 1
        elif selected == "previous":
            page -= 1
        else:
            return selected


def encode_binary_cli(state):
    method = menu("Binary encoding method", [("base64", "Base64"), ("xor", "XOR with a text key; hex output")])
    if method is None:
        return
    entered = input("Binary file path (Enter to go back): ").strip()
    if not entered:
        return
    path = Path(entered).expanduser()
    original = lab.read_binary_file(path)
    key = read_key([method])
    bundle = lab.encode_binary(original, method, key, path.name)
    restored = lab.restore_binary_bundle(bundle, key)
    if restored != original:
        raise ValueError("The restored bytes did not match the input.")
    state["binary_bundle"], state["binary_restored"] = bundle, restored
    show_binary_result(state)


def restore_binary_cli(state):
    while True:
        source = menu("Restore binary bundle", [
            ("browse", "Choose from saved binary bundles"),
            ("path", "Enter a binary bundle path"),
        ])
        if source is None:
            return
        try:
            if source == "browse":
                path = browse_binary_bundles()
                if path is None:
                    continue
            else:
                entered = input("Binary bundle JSON path (Enter to go back): ").strip()
                if not entered:
                    continue
                path = Path(entered).expanduser()
            bundle = lab.read_binary_bundle(path)
            uses_xor = bundle["method"] == "xor"
            while True:
                key = read_key(["xor"] if uses_xor else [])
                try:
                    restored = lab.restore_binary_bundle(bundle, key)
                except (ValueError, RecursionError) as error:
                    print(f"Could not restore binary bytes: {error}")
                    if uses_xor and menu("Restore options", [("retry", "Try another XOR key")]) == "retry":
                        continue
                    break
                state["binary_bundle"], state["binary_restored"] = bundle, restored
                show_binary_result(state)
                return
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not read the binary bundle: {error}")


def binary_files_menu(state):
    while True:
        choice = menu("Binary files", [
            ("encode", "Encode a binary file"),
            ("restore", "Restore a saved binary bundle"),
            ("show", "Show last binary result"),
            ("bundle", "Save binary bundle as JSON"),
            ("output", "Save encoded output as TXT"),
            ("bytes", "Save restored bytes as BIN"),
        ])
        if choice is None:
            return
        try:
            if choice == "encode":
                encode_binary_cli(state)
            elif choice == "restore":
                restore_binary_cli(state)
            elif choice == "bytes":
                data = state.get("binary_restored")
                if data is None:
                    raise ValueError("Encode or restore a binary file first.")
                save_data(data, "restored_binary", file_format="bin")
            elif choice == "show":
                show_binary_result(state)
            else:
                bundle = state.get("binary_bundle")
                if bundle is None:
                    raise ValueError("Encode or restore a binary file first.")
                if choice == "bundle":
                    save_data(bundle, "binary_bundle")
                else:
                    save_data(bundle["output"], "binary_encoded", file_format="txt")
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not complete binary action: {error}")


def show_behavior_result(report):
    """Display observations from the approved fixed examples only."""
    lab.validate_behavior_report(report)
    summary = report["summary"]
    print("\n--- Fixed demo behavior comparison ---")
    print("Demo:", report["demo_label"])
    print("Layers:", " -> ".join(report["methods"]))
    for field, label in [
        ("source_restored_exactly", "Source restored exactly"),
        ("both_completed", "Both runs completed"),
        ("both_succeeded", "Both runs succeeded"),
        ("stdout_equal", "Standard output equal"),
        ("stderr_equal", "Error output equal"),
        ("returncode_equal", "Exit status equal"),
        ("observed_outputs_equal", "Observed results equal"),
    ]:
        print(f"{label}: {summary[field]}")
    for field, label in [("original_run", "Original"), ("restored_run", "Restored")]:
        run = report[field]
        print(f"\n{label} standard output:\n{preview(run['stdout']) or '(empty)'}")
        print(f"{label} error output:\n{preview(run['stderr']) or '(empty)'}")
        print(f"{label} exit status: {run['returncode']}")
    print(report["scope"])


def behavior_demos_menu(state):
    while True:
        choice = menu("Fixed harmless behavior demos", [
            ("run", "Run a built-in example through chosen layers"),
            ("show", "Show last behavior comparison"),
            ("json", "Save behavior comparison as JSON"),
            ("html", "Save behavior comparison as HTML"),
        ])
        if choice is None:
            return
        try:
            if choice == "run":
                demo_id = menu("Choose a fixed example", lab.behavior_demo_options())
                if demo_id is None:
                    continue
                methods = choose_methods(multiple=True)
                if methods is None:
                    continue
                key = read_key(methods)
                chunk = state.get("chunk_size", 3)
                noise = state.get("noise_count", 1)
                report = lab.compare_demo_behavior(demo_id, methods, key, chunk, noise)
                state["behavior_report"] = report
                show_behavior_result(report)
                continue
            report = state.get("behavior_report")
            if report is None:
                print("Run a fixed demo comparison first.")
            elif choice == "show":
                show_behavior_result(report)
            elif choice == "json":
                save_data(report, "behavior_report")
            else:
                save_data(report, "behavior_report", file_format="html", writer=lab.write_behavior_html)
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not complete the fixed demo: {error}")


def project_diagrams_menu():
    while True:
        kind = menu("Project diagrams", [("workflow", "Workflow"), ("architecture", "Architecture")])
        if kind is None:
            return
        while True:
            print("\n" + lab.diagram_spec(kind)["title"])
            choice = menu("Save diagram", [("svg", "SVG diagram"), ("html", "Printable HTML diagram")])
            if choice is None:
                break
            writer = lab.write_diagram_svg if choice == "svg" else lab.write_diagram_html
            save_data(kind, f"{kind}_diagram", file_format=choice, writer=writer)


def show_executable_strings_cli(report):
    """Show a bounded preview; file content is treated only as static data."""
    print("\n--- PE / ELF string extraction ---")
    print("File:", report["source_name"])
    print("Format:", report["file_type"])
    print("Source bytes:", report["source_bytes"])
    strings = report["strings"]
    print("Stored strings:", len(strings))
    print("\nOffset       Encoding     Section             Text")
    print("-" * 82)
    for item in strings[:30]:
        section = repr(str(item.get("section") or "(unmapped)"))
        value = item["text"]
        shown = repr(value[:100])
        if len(value) > 100 or item.get("truncated"):
            shown += " ..."
        print(f"0x{item['offset']:08x}   {item['encoding']:<12} {section[:19]:<19} {shown}")
    if len(strings) > 30:
        print(f"\nShowing 30 of {len(strings)} stored strings. Save the report to keep the full stored list.")
    if report.get("truncated"):
        print("Extraction limits were reached; the saved report records truncation.")
    if not strings:
        print("(No strings matched the selected minimum length and encodings.)")
    print("Static extraction only. The input file was not executed.")


def executable_strings_menu(state):
    while True:
        choice = menu("PE / ELF strings", [
            ("inspect", "Inspect a PE or ELF file"),
            ("show", "Show last string-extraction result"),
            ("json", "Save extraction report as JSON"),
            ("csv", "Save strings table as CSV"),
            ("txt", "Save extracted strings as TXT"),
        ])
        if choice is None:
            return
        try:
            if choice == "inspect":
                entered = input("PE / ELF file path (Enter to go back): ").strip()
                if not entered:
                    continue
                while True:
                    raw = input("Minimum string length (3-64; Enter uses 4): ").strip()
                    try:
                        minimum = int(raw) if raw else 4
                        if not 3 <= minimum <= 64:
                            raise ValueError
                        break
                    except ValueError:
                        print("Enter a whole number from 3 to 64.")
                encoding = menu("String encodings", [
                    ("all", "All supported encodings"),
                    ("ascii", "ASCII only"),
                    ("utf-16le", "UTF-16 little endian only"),
                    ("utf-16be", "UTF-16 big endian only"),
                ])
                if encoding is None:
                    continue
                encodings = None if encoding == "all" else [encoding]
                report = lab.inspect_executable_file(
                    Path(entered).expanduser(), min_length=minimum, encodings=encodings,
                )
                state["strings_report"] = report
                show_executable_strings_cli(report)
                continue
            report = state.get("strings_report")
            if report is None:
                print("Inspect a PE or ELF file first.")
            elif choice == "show":
                show_executable_strings_cli(report)
            elif choice == "json":
                save_data(report, "executable_strings")
            elif choice == "csv":
                save_data(report, "executable_strings", file_format="csv", writer=lab.write_strings_csv)
            else:
                save_data(report, "executable_strings", file_format="txt", writer=lab.write_strings_text)
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not complete string extraction: {error}")


def show_yara_status_cli():
    status = lab.yara_status()
    if status["available"]:
        print("YARA is available.", f"Version: {status['version']}" if status.get("version") else "")
    else:
        print("YARA is not available in this project.")
    if status.get("detail"):
        print(status["detail"])
    return status["available"]


def choose_yara_rules_cli():
    while True:
        choice = menu("YARA rules", [
            ("sample", "Use the built-in harmless sample rule"),
            ("file", "Load a UTF-8 .yar / .yara rule file"),
        ])
        if choice is None:
            return None
        if choice == "sample":
            return lab.SAMPLE_YARA_RULE
        entered = input("YARA rule file path (Enter to go back): ").strip()
        if not entered:
            continue
        try:
            return lab.read_yara_rules(Path(entered).expanduser())
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not read rule file: {error}")


def show_yara_result_cli(report):
    """Report static rule matches without treating a no-match as a safety verdict."""
    print("\n--- YARA static rule result ---")
    print("Source:", report.get("source_name", "Typed text"))
    print("Result:", "MATCH" if report["matched"] else "NO MATCH")
    matches = report["matches"]
    summary = report.get("summary", {})
    print("Rules matched:", summary.get("rules_matched", len(matches)))
    print("Stored string instances:", summary.get("stored_instances", sum(len(item.get("strings", [])) for item in matches)))
    for item in matches[:20]:
        print("\nRule:", item["rule"])
        print("Namespace:", item.get("namespace", "default"))
        print("Tags:", ", ".join(item.get("tags", [])) or "none")
        instances = item.get("strings", [])
        for instance in instances[:5]:
            print(
                f"  {instance['identifier']} at 0x{instance['offset']:08x}"
                f" ({instance['length']} bytes): {instance.get('preview_text', '')!r}"
            )
        if len(instances) > 5:
            print(f"  Showing 5 of {len(instances)} stored instances for this rule.")
    if len(matches) > 20:
        print(f"\nShowing 20 of {len(matches)} matched rules.")
    if summary.get("truncated"):
        print("Stored match details were limited; the report records truncation.")
    print("A match or no-match is a static rule result, not a safe/malicious verdict.")
    print("The scanned input was not executed.")


def yara_static_rules_menu(state):
    while True:
        choice = menu("YARA static rules", [
            ("text", "Scan typed text"),
            ("file", "Scan a selected file"),
            ("show", "Show last YARA result"),
            ("json", "Save YARA result as JSON"),
            ("status", "Show YARA availability and version"),
        ])
        if choice is None:
            return
        try:
            if choice == "status":
                show_yara_status_cli()
                continue
            if choice in {"text", "file"}:
                if not show_yara_status_cli():
                    continue
                if choice == "text":
                    value = input("Enter text to scan (empty text is allowed): ")
                    lab.check_text(value, lab.MAX_INPUT_CHARS)
                else:
                    entered = input("File to scan (Enter to go back): ").strip()
                    if not entered:
                        continue
                    value = Path(entered).expanduser()
                rules = choose_yara_rules_cli()
                if rules is None:
                    continue
                if choice == "text":
                    report = lab.scan_yara_bytes(value.encode("utf-8"), rules, source_name="Typed text")
                else:
                    report = lab.scan_yara_file(value, rules)
                state["yara_report"] = report
                show_yara_result_cli(report)
                continue
            report = state.get("yara_report")
            if report is None:
                print("Run a static YARA scan first.")
            elif choice == "show":
                show_yara_result_cli(report)
            else:
                save_data(report, "yara_static_report")
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not complete the YARA scan: {error}")


def project_tools_menu(state):
    while True:
        choice = menu("Project tools", [
            ("binary", "Binary files: encode, restore and save"),
            ("behavior", "Fixed harmless behavior demonstrations"),
            ("evidence", "Generate demo screenshots and evidence (opens demo GUI)"),
            ("diagrams", "Workflow and architecture diagrams"),
            ("strings", "PE / ELF string extraction"),
            ("yara", "YARA static rules"),
            ("extras", "Batch and performance tools"),
        ])
        if choice is None:
            return
        try:
            if choice == "binary":
                binary_files_menu(state)
            elif choice == "behavior":
                behavior_demos_menu(state)
            elif choice == "diagrams":
                project_diagrams_menu()
            elif choice == "strings":
                executable_strings_menu(state)
            elif choice == "yara":
                yara_static_rules_menu(state)
            elif choice == "extras":
                from advanced.cli import advanced_tools_menu
                advanced_tools_menu(lab, state)
            else:
                print("Opening the project's fixed demo window and collecting its screenshots...")
                evidence = lab.launch_demo_evidence()
                state["evidence_directory"] = evidence["directory"]
                state["evidence_manifest_path"] = evidence["manifest_path"]
                print("Demo screenshots completed.")
                print("Evidence folder:", evidence["directory"])
                print("Manifest:", evidence["manifest_path"])
        except (ValueError, OSError, RecursionError) as error:
            print(f"Could not complete this project tool: {error}")


def main():
    print("Custom Payload Encoder & Obfuscation Framework")
    print("Choose one number at each step. Use 0 in a menu to go back.")
    state = initial_state()
    try:
        while True:
            choice = menu("Main menu", [
                ("encode", "Encode"),
                ("decode", "Decode"),
                ("obfuscate", "String obfuscation"),
                ("advanced", "Advanced tools"),
                ("reports", "Reports"),
                ("project", "Project tools"),
            ], back_label="Exit")
            if choice is None:
                print("Goodbye!")
                return
            if choice == "encode":
                transform_menu(state)
            elif choice == "decode":
                decode_menu(state)
            elif choice == "obfuscate":
                transform_menu(state, obfuscation=True)
            elif choice == "advanced":
                advanced_menu(state)
            elif choice == "project":
                project_tools_menu(state)
            else:
                reports_menu(state)
    except (EOFError, KeyboardInterrupt):
        print("\nGoodbye!")
