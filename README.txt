PayloadLab — Custom Payload Encoder and Obfuscation Framework

Purpose
Study reversible text transformations and the limitations of simple static
keyword matching. The application can restore its own transformed data and
record the results. It does not establish antivirus or EDR bypass.

Run from this project folder
  python gui.py              Desktop application
  python paymain.py          Terminal application
  python advanced_tools.py   Batch and benchmark terminal tools

Open the desktop in a browser
  https://mybinder.org/v2/gh/diyabhatt0987-crypto/payload/main?urlpath=desktop
  Wait for Binder to start a session. Enter a name on the PayloadLab welcome
  screen and select Continue. Each visitor has a separate temporary desktop.
  To transfer files, duplicate the running desktop tab and replace its final
  /desktop/ path with /lab. Use the JupyterLab file browser to upload inputs
  or download saved reports before the session ends.

The desktop opens with a name-and-Continue welcome screen. The name is used
for the current session's greeting. This is not account authentication.

Requirements
Python with Tkinter is needed for the desktop. The core transformation,
reporting and benchmark features use the Python standard library.
Optional YARA setup for the current interpreter:
  python -m pip install --only-binary=:all: --target .vendor -r requirements.txt
The included .vendor copy was installed for Windows, CPython 3.13, 64-bit.

Project layout
paymain.py                   Small terminal/worker launcher
gui.py                       Main desktop views and actions
welcome.py                   Session-only welcome screen
payloadlab/config.py         Shared formats, limits, methods and storage paths
payloadlab/common.py         Text checks, timestamps and SHA-256 helper
payloadlab/transforms.py     Base64, XOR, ROT13 and reversible string layers
payloadlab/experiments.py    Keyword scans and comparison report validation
payloadlab/storage.py        Bundles, exclusive file writes and history
payloadlab/reporting.py      HTML and CSV experiment exports
payloadlab/binary_tools.py   Raw-byte encoding and exact byte restoration
payloadlab/behavior_demo.py  Fixed harmless examples and output comparisons
payloadlab/executable_strings.py  Static PE/ELF string inspection
payloadlab/yara_scan.py      Optional static YARA scans and timed worker
payloadlab/diagrams.py       Workflow/architecture SVG and HTML exports
payloadlab/screenshots.py    Owned-window PNG capture on Windows
payloadlab/evidence.py       Fixed sample evidence generation
payloadlab/selfchecks.py     Built-in checks
payloadlab/api.py            Shared backend imports used by the interfaces
payloadlab/cli.py            Terminal menus
ui/theme.py                 Shared colors and runtime font selection
ui/widgets.py               Reusable buttons, editors and inline status panel
ui/model.py                 Desktop state and backend calls
ui/evidence.py              Disposable evidence-screen rendering
advanced/                   Batch, performance and their interface modules
tests/                      Regression checks and harmless parser fixtures

Start learning here
1. Read encode_base64, decode_base64 and xor_transform in transforms.py.
2. Follow apply_layer -> transform_text -> restore_bundle with one short input.
3. Read build_report in experiments.py and compare its three keyword scans.
4. Follow storage.py to see how results are saved and restored.
5. Follow ui/model.py, then one Encode action in gui.py.
6. Study the optional analysis, evidence and benchmark modules separately.

Important distinctions to explain
- Base64 is a representation of bytes; it does not require a secret key.
- Repeating-key XOR here is an educational reversible transform, not a claim
  of modern cryptographic protection.
- Obfuscation can change visible patterns without providing confidentiality.
- Restoring identical text is different from demonstrating runtime behavior.
- Behavior comparison is restricted to fixed, harmless built-in examples.
- A keyword miss or YARA no-match describes that check, not file safety.
- Benchmark times are in-memory measurements on the current computer.

Verification
  python -m unittest discover -s tests -v
The desktop and terminal also expose the built-in self-checks.
One hardlink-specific test may be skipped when the filesystem cannot create
hardlinks. The output states skips separately from passes.

More guides and examples
STATIC_ANALYSIS.txt   PE/ELF and YARA usage, limits and official references
ADVANCED_TOOLS.txt    Batch and benchmark usage
LEARNING_WORKSHEET.txt  Explanations to write and demonstrations to practise
submission/          Saved examples, reports, screenshots and validation data

Development note
Substantial implementation, test writing and refactoring used AI assistance.
The learner supplied the project brief and early encoder examples, tried
sample inputs, and directed feature and interface choices during the work.
The presentation should describe those contributions accurately.
