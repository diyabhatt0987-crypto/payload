"""Public backend API used by the desktop, terminal and extension modules."""



from . import config

from .config import (
    BUNDLE_FORMAT,
    REPORT_FORMAT,
    FORMAT_VERSION,
    MAX_LAYERS,
    MAX_INPUT_CHARS,
    MAX_OUTPUT_CHARS,
    MAX_FILE_BYTES,
    MAX_REPORT_FILE_BYTES,
    MAX_REPORT_VARIANTS,
    PROJECT_DIR,
    DEFAULT_KEYWORDS,
    SAMPLE_TEXT,
    METHODS,
)

from .common import (
    utc_now,
    check_text,
    positive_integer,
    text_checksum,
)

from .transforms import (
    ROT13_TABLE,
    NOISE_ALPHABET,
    RANDOM,
    encode_base64,
    decode_base64,
    xor_transform,
    encode_xor,
    decode_xor,
    rot13_transform,
    apply_layer,
    reverse_layer,
    transform_text,
    validate_bundle,
    restore_bundle,
)

from .experiments import (
    normalise_keywords,
    scan_keywords,
    build_report,
    comparison_pipelines,
    validate_report,
)

from .storage import (
    write_json,
    read_bundle_file,
    list_saved_bundles,
    write_text_output,
    read_report_file,
    save_history,
    list_history_files,
    load_latest_experiment,
    history_label,
)

from .reporting import (
    render_html_report,
    write_html_report,
    write_csv_report,
)

from .diagrams import (
    diagram_spec,
    _diagram_wrap,
    _diagram_edge,
    render_diagram_svg,
    write_diagram_svg,
    write_diagram_html,
)

from .screenshots import (
    MAX_SCREENSHOT_PIXELS,
    _png_from_rgb,
    capture_window_png,
)

from .evidence import (
    EVIDENCE_SCREENS,
    create_evidence_directory,
    prepare_demo_evidence,
    launch_demo_evidence,
)

from .selfchecks import (
    run_self_tests,
)

from .binary_tools import (
    BINARY_BUNDLE_FORMAT,
    MAX_BINARY_BYTES,
    BINARY_METHODS,
    _binary_bytes,
    _safe_binary_source_name,
    read_binary_file,
    encode_binary,
    encode_binary_file,
    _binary_encoded_bytes,
    validate_binary_bundle,
    restore_binary_bundle,
    read_binary_bundle,
    write_binary_output,
    list_binary_bundles,
    binary_preview,
)

from .behavior_demo import (
    BEHAVIOR_REPORT_FORMAT,
    BEHAVIOR_REPORT_VERSION,
    BEHAVIOR_DEMOS,
    behavior_demo_options,
    _approved_behavior_demo,
    _run_approved_behavior_demo,
    _behavior_observations,
    compare_demo_behavior,
    validate_behavior_report,
    render_behavior_html,
    write_behavior_html,
)

from .executable_strings import (
    STRINGS_REPORT_FORMAT,
    MAX_EXECUTABLE_BYTES,
    MAX_EXTRACTED_STRINGS,
    MAX_EXTRACTED_STRING_CHARS,
    STATIC_STRING_ENCODINGS,
    _executable_range,
    _executable_unpack,
    _executable_label,
    _parse_pe_sections,
    _parse_elf_sections,
    _ascii_string_candidates,
    _utf16_string_candidates,
    _strings_section_name,
    inspect_executable_bytes,
    inspect_executable_file,
    _checked_strings_report,
    render_strings_text,
    write_strings_text,
    write_strings_csv,
)

from .yara_scan import (
    YARA_REPORT_FORMAT,
    MAX_YARA_FILE_BYTES,
    MAX_YARA_RULE_BYTES,
    MAX_YARA_RULE_MATCHES,
    MAX_YARA_INSTANCES,
    SAMPLE_YARA_RULE,
    _load_yara,
    yara_status,
    _checked_yara_rules,
    read_yara_rules,
    _checked_yara_data,
    _run_yara_engine,
    _yara_worker_main,
    _checked_yara_result,
    scan_yara_bytes,
    scan_yara_file,
)
