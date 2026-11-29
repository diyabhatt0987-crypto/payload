"""Public API for PayloadLab's separate batch and performance modules.

The text codecs live in payloadlab.transforms. Batch processing, benchmarks
and their interfaces are split by purpose and share that backend API.
"""

from advanced.batch_tools import run_batch
from advanced.performance_tools import (
    benchmark_text,
    validate_benchmark_report,
    render_benchmark_svg,
    write_benchmark_json,
    write_benchmark_csv,
    write_benchmark_html,
    write_benchmark_svg,
)

__all__ = [
    "run_batch", "benchmark_text", "render_benchmark_svg",
    "validate_benchmark_report", "write_benchmark_json",
    "write_benchmark_csv", "write_benchmark_html", "write_benchmark_svg",
]


def main():
    """Run only the new tools without opening the original main menu."""
    from payloadlab import api as lab
    from advanced.cli import advanced_tools_menu
    print("PayloadLab — Batch and performance tools")
    try:
        advanced_tools_menu(lab, {"chunk_size": 3, "noise_count": 1})
    except (EOFError, KeyboardInterrupt):
        print("\nGoodbye!")


if __name__ == "__main__":
    import sys
    sys.modules.setdefault("advanced_tools", sys.modules[__name__])
    main()
