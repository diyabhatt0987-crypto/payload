"""Run PayloadLab's terminal interface; backend code lives in payloadlab/."""
import sys
from pathlib import Path

# The isolated YARA helper still needs this known project package on its path.
project_root = str(Path(__file__).resolve().parent)
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from payloadlab.cli import main
from payloadlab.yara_scan import _yara_worker_main

if __name__ == "__main__":
    if sys.argv[1:] == ["--yara-worker"]:
        raise SystemExit(_yara_worker_main())
    main()
