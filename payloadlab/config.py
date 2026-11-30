
"""Shared formats, limits, method names and project storage paths."""
from pathlib import Path


BUNDLE_FORMAT = "text-transform-bundle"
REPORT_FORMAT = "text-transform-report"
FORMAT_VERSION = 1

MAX_LAYERS = 8
MAX_INPUT_CHARS = 100_000
MAX_OUTPUT_CHARS = 2_000_000
MAX_FILE_BYTES = 100_000_000
MAX_REPORT_FILE_BYTES = 64_000_000
MAX_REPORT_VARIANTS = 50

PROJECT_DIR = Path(__file__).resolve().parent.parent
REPORTS_DIR = PROJECT_DIR / "reports"
HISTORY_DIR = REPORTS_DIR / "history"

DEFAULT_KEYWORDS = ["LAB_MARKER", "demo_command", "test_token"]
SAMPLE_TEXT = "LAB_MARKER: demo_command with test_token"

METHODS = {
    "base64": "Base64",
    "xor": "XOR with a text key; output as hex",
    "rot13": "ROT13",
    "insert": "Random character insertion",
    "split": "Split into JSON string chunks",
    "escape": "UTF-8 byte escape sequences",
    "reverse": "Reverse characters",
}

METHOD_LABELS = {
    "base64": "Base64",
    "xor": "XOR (hex)",
    "rot13": "ROT13",
    "insert": "Random insertion",
    "split": "Split strings",
    "escape": "Byte escapes",
    "reverse": "Reverse characters",
}
