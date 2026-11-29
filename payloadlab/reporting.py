"""Static HTML and CSV experiment reports."""

from pathlib import Path
import csv
import html
from .experiments import (
    validate_report,
)


def render_html_report(report):
    """Render a static report; restoration status is recorded, not rerun."""
    validate_report(report)

    def escaped(value):
        return html.escape(str(value), quote=True)

    def percentage(value):
        return "N/A" if value is None else f"{value:.1f}%"

    def matches_text(scan):
        return ", ".join(scan["matches"]) or "None"

    summary = report["summary"]
    parts = ["""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'none'; style-src 'unsafe-inline'; img-src 'none'; font-src 'none'; connect-src 'none'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'">
  <meta name="referrer" content="no-referrer">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Text Transformation Comparison Report</title>
  <style>
    :root { color-scheme: light; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; color: #172034; background: #f4f7fa; }
    * { box-sizing: border-box; }
    body { margin: 0; font-size: 16px; line-height: 1.6; }
    main { max-width: 1140px; margin: 0 auto; padding: 36px 24px 56px; }
    h1, h2, h3 { color: #142438; line-height: 1.25; }
    h1 { margin: 6px 0 12px; font-size: clamp(1.9rem, 4vw, 2.8rem); }
    h2 { margin: 0 0 18px; font-size: 1.45rem; }
    h3 { margin: 0 0 16px; font-size: 1.15rem; }
    p { margin: 0 0 14px; }
    a { color: #075e65; text-decoration: underline; text-underline-offset: 3px; }
    a:focus-visible, pre:focus-visible { outline: 3px solid #0e7490; outline-offset: 4px; }
    .eyebrow { color: #075e65; font-weight: 750; font-size: .78rem; letter-spacing: .09em; }
    .muted { color: #48576a; }
    .panel, .result { margin-top: 24px; background: #fff; border: 1px solid #d8e0e9; border-radius: 12px; padding: 24px; }
    .notice { margin-top: 24px; padding: 20px 24px; background: #eaf7f5; border-left: 5px solid #0b756c; border-radius: 4px; color: #173f3b; }
    .notice h2 { color: #173f3b; font-size: 1.1rem; margin-bottom: 10px; }
    .notice p:last-child { margin-bottom: 0; }
    .metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; margin-top: 24px; }
    .metric { background: #fff; border: 1px solid #d8e0e9; border-radius: 12px; padding: 20px; }
    .metric strong { display: block; font-size: 2rem; line-height: 1.2; color: #075e65; font-variant-numeric: tabular-nums; }
    .metric span { display: block; margin-top: 8px; color: #34445a; }
    .metric small { display: block; margin-top: 7px; color: #48576a; }
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: .91rem; }
    caption { text-align: left; color: #48576a; margin-bottom: 14px; }
    th, td { text-align: left; vertical-align: top; padding: 12px 10px; border-bottom: 1px solid #dde5ed; overflow-wrap: anywhere; }
    thead th { background: #edf3f8; color: #263950; font-weight: 700; }
    tbody th { min-width: 140px; font-weight: 650; }
    .number { font-variant-numeric: tabular-nums; }
    .tags { list-style: none; padding: 0; margin: 8px 0 18px; display: flex; flex-wrap: wrap; gap: 8px; }
    .tags li { max-width: 100%; padding: 4px 10px; background: #edf3f8; border: 1px solid #d6e0eb; border-radius: 6px; overflow-wrap: anywhere; }
    .facts { display: grid; grid-template-columns: minmax(160px, 230px) 1fr; gap: 7px 16px; margin: 0 0 18px; }
    .facts dt { font-weight: 650; }
    .facts dd { margin: 0; overflow-wrap: anywhere; }
    pre { margin: 14px 0 0; padding: 16px; border: 1px solid #d8e0e9; border-radius: 7px; background: #f6f8fb; color: #172034; font-family: Consolas, "Liberation Mono", monospace; font-size: .86rem; line-height: 1.55; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 30rem; overflow: auto; tab-size: 4; }
    pre code { font: inherit; }
    .checksum { font-family: Consolas, "Liberation Mono", monospace; font-size: .84rem; }
    footer { margin-top: 28px; color: #48576a; font-size: .86rem; }
    @media (max-width: 600px) { main { padding: 24px 14px; } .panel, .result { padding: 18px; } .facts { grid-template-columns: 1fr; gap: 2px; } .facts dd { margin-bottom: 9px; } }
    @page { size: A4; margin: 14mm; }
    @media print {
      :root, body { background: #fff; color: #000; font-size: 10pt; }
      main { max-width: none; padding: 0; }
      h1 { font-size: 23pt; } h2 { font-size: 15pt; } h3 { font-size: 12pt; }
      h1, h2, h3 { break-after: avoid-page; }
      .panel, .result, .notice, .metric { border-radius: 0; box-shadow: none; }
      .panel, .result { padding: 12pt; margin-top: 14pt; }
      .metric, .notice { break-inside: avoid; }
      .table-wrap { overflow: visible; } table { font-size: 8pt; table-layout: fixed; }
      th, td { padding: 7pt 5pt; } tbody th { min-width: 0; }
      thead { display: table-header-group; } tr { break-inside: avoid; }
      pre { max-height: none; overflow: visible; font-size: 8.5pt; }
      a { color: #000; text-decoration: none; }
    }
  </style>
</head>
<body>
<main>
  <header>
    <p class="eyebrow">EDUCATIONAL TEXT TRANSFORMATION LAB</p>
    <h1>Transformation comparison report</h1>
"""]
    parts.append(f'    <p class="muted">Experiment recorded (UTC): {escaped(report["created_utc"])}</p>\n')
    parts.append("""  </header>
  <aside class="notice" aria-labelledby="interpretation-title">
    <h2 id="interpretation-title">How to read this report</h2>
    <p>These are simulated, case-insensitive literal keyword checks on text. Inputs are never executed. A missing keyword match does not establish an antivirus or EDR bypass.</p>
    <p><strong>Recorded exact restoration</strong> is the experiment's saved result. Exporting or reopening this report does not rerun transformations or verify an XOR key. Exact text restoration does not establish equivalent runtime behavior.</p>
  </aside>
  <section class="metrics" aria-label="Recorded experiment metrics">
""")
    cards = [
        (summary["variants_tested"], "Variants tested", "Saved experiment results"),
        (f'{summary["exact_restorations"]}/{summary["variants_tested"]}', "Recorded exact restorations", "Original text restored during the experiment"),
        (summary["variants_without_literal_matches"], "Variants with no literal match", "Against the configured keywords"),
        (percentage(summary["no_match_variant_percent"]), "No-match variant rate", "N/A when the original has no keyword matches"),
    ]
    for value, label, description in cards:
        parts.append(
            f'    <div class="metric"><strong>{escaped(value)}</strong>'
            f'<span>{escaped(label)}</span><small>{escaped(description)}</small></div>\n'
        )
    parts.append("""  </section>
  <section class="panel" aria-labelledby="comparison-title">
    <h2 id="comparison-title">Method comparison</h2>
    <div class="table-wrap">
      <table>
        <caption>Recorded results for each transformation. Percentages compare only keywords that matched the original input.</caption>
        <thead><tr><th scope="col">Method / layers</th><th scope="col">Output characters</th><th scope="col">Literal matches</th><th scope="col">Baseline keywords absent</th><th scope="col">Recorded exact restoration</th></tr></thead>
        <tbody>
""")
    for index, result in enumerate(report["results"], 1):
        methods = " → ".join(result["methods"])
        restored = "Yes" if result["round_trip_ok"] else "No"
        parts.append(
            f'          <tr><th scope="row"><a href="#result-{index}">{escaped(methods)}</a></th>'
            f'<td class="number">{escaped(result["output_characters"])}</td>'
            f'<td>{escaped(matches_text(result["transformed_scan"]))}</td>'
            f'<td class="number">{escaped(percentage(result["baseline_keywords_absent_percent"]))}</td>'
            f'<td>{restored}</td></tr>\n'
        )
    parts.append("""        </tbody>
      </table>
    </div>
  </section>
  <section class="panel" aria-labelledby="source-title">
    <h2 id="source-title">Source input and keywords</h2>
    <dl class="facts">
""")
    parts.append(f'      <dt>Source characters</dt><dd>{escaped(report["original_characters"])}</dd>\n')
    parts.append(f'      <dt>Original literal matches</dt><dd>{escaped(matches_text(report["original_scan"]))}</dd>\n')
    parts.append(f'      <dt>Source SHA-256</dt><dd class="checksum">{escaped(report["results"][0]["bundle"]["source_sha256"])}</dd>\n')
    parts.append("    </dl>\n    <h3>Configured keywords</h3>\n")
    if report["keywords"]:
        parts.append('    <ul class="tags">\n')
        for keyword in report["keywords"]:
            parts.append(f'      <li>{escaped(keyword)}</li>\n')
        parts.append("    </ul>\n")
    else:
        parts.append('    <p class="muted">No keywords configured.</p>\n')
    parts.append('    <h3>Original text</h3>\n')
    parts.append(f'    <pre tabindex="0" aria-label="Original source text"><code>{escaped(report["original"])}</code></pre>\n')
    parts.append("  </section>\n")
    for index, result in enumerate(report["results"], 1):
        methods = " → ".join(result["methods"])
        restored = "Yes" if result["round_trip_ok"] else "No"
        parts.append(f'  <section class="result" id="result-{index}" aria-labelledby="result-title-{index}">\n')
        parts.append(f'    <h2 id="result-title-{index}">Result {index}: {escaped(methods)}</h2>\n')
        parts.append('    <dl class="facts">\n')
        facts = [
            ("Output characters", result["output_characters"]),
            ("Literal matches", matches_text(result["transformed_scan"])),
            ("Baseline keywords absent", percentage(result["baseline_keywords_absent_percent"])),
            ("Recorded exact restoration", restored),
            ("Recorded restored-text matches", matches_text(result["restored_scan"])),
        ]
        for label, value in facts:
            parts.append(f'      <dt>{escaped(label)}</dt><dd>{escaped(value)}</dd>\n')
        parts.append("    </dl>\n")
        parts.append(f'    <pre tabindex="0" aria-label="Encoded output for result {index}"><code>{escaped(result["output"])}</code></pre>\n')
        parts.append("  </section>\n")
    parts.append("""  <footer>
    <p>Static report generated by the Custom Payload Encoder &amp; Obfuscation Framework. No scripts, remote resources, or XOR keys are included. The source text and transformed outputs are included in this document.</p>
  </footer>
</main>
</body>
</html>
""")
    return "".join(parts)


def write_html_report(report, path):
    """Write a standalone HTML report without overwriting an existing file."""
    document = render_html_report(report)
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(document)
    return destination.resolve()


def write_csv_report(report, path):
    """Write one comparison row per variant without overwriting a file.

    Spreadsheet-sensitive text cells receive a leading apostrophe. CSV quoting
    alone does not prevent spreadsheet formula interpretation. The saved report
    is not modified, and counts and percentages remain numeric CSV fields.
    """
    validate_report(report)

    def spreadsheet_text(value):
        text = str(value)
        index = 0
        while index < len(text):
            character = text[index]
            if character.isspace() or ord(character) < 32 or ord(character) == 127 or character == "\ufeff":
                index += 1
            else:
                break
        first_content = text[index:index + 1]
        leading_control = bool(text) and (ord(text[0]) < 32 or ord(text[0]) == 127)
        if leading_control or first_content in ("=", "+", "-", "@"):
            return "'" + text
        return text

    def keyword_cell(values):
        return spreadsheet_text(" | ".join(values))

    columns = [
        "experiment_created_utc",
        "variant_number",
        "methods_in_order",
        "original_characters",
        "output_characters",
        "output_to_input_ratio",
        "configured_keywords",
        "original_literal_matches",
        "transformed_literal_matches",
        "restored_literal_matches_recorded",
        "baseline_keywords_absent",
        "baseline_keywords_absent_percent",
        "transformed_has_literal_match",
        "recorded_exact_restoration",
    ]
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for index, result in enumerate(report["results"], 1):
            original_length = report["original_characters"]
            ratio = result["output_characters"] / original_length if original_length else "N/A"
            absent_percentage = result["baseline_keywords_absent_percent"]
            writer.writerow([
                spreadsheet_text(report["created_utc"]),
                index,
                spreadsheet_text(" -> ".join(result["methods"])),
                original_length,
                result["output_characters"],
                ratio,
                keyword_cell(report["keywords"]),
                keyword_cell(report["original_scan"]["matches"]),
                keyword_cell(result["transformed_scan"]["matches"]),
                keyword_cell(result["restored_scan"]["matches"]),
                keyword_cell(result["baseline_keywords_absent"]),
                "N/A" if absent_percentage is None else absent_percentage,
                "Yes" if result["transformed_scan"]["matched"] else "No",
                "Yes" if result["round_trip_ok"] else "No",
            ])
    return destination.resolve()
