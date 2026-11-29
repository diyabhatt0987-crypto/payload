"""Workflow and architecture diagram descriptions and SVG exports."""

import html
from .common import (
    utc_now,
)
from .storage import (
    write_text_output,
)


def diagram_spec(kind):
    """Return a fresh, built-in diagram description for Canvas or SVG rendering."""
    if not isinstance(kind, str) or kind not in {"workflow", "architecture"}:
        raise ValueError("Choose the workflow or architecture diagram.")
    if kind == "workflow":
        return {
            "title": "Transformation workflow",
            "subtitle": "Transform data, compare literal matches, verify restoration, and save the evidence.",
            "width": 900,
            "height": 420,
            "nodes": [
                {"id": "input", "x": 24, "y": 82, "width": 260, "height": 100,
                 "label": "1. Choose input", "detail": "Type text or load a file\nChoose a method and its options", "color": "#dfeaff"},
                {"id": "transform", "x": 320, "y": 82, "width": 260, "height": 100,
                 "label": "2. Encode or obfuscate", "detail": "Base64 / XOR / ROT13\nReversible string layers", "color": "#ece2fc"},
                {"id": "detect", "x": 616, "y": 82, "width": 260, "height": 100,
                 "label": "3. Simulated keyword test", "detail": "Compare original and output\nLiteral patterns only", "color": "#ddf3e5"},
                {"id": "verify", "x": 616, "y": 258, "width": 260, "height": 100,
                 "label": "4. Restore and verify", "detail": "Reverse known transformations\nCheck exact restoration / SHA-256", "color": "#ddf3e5"},
                {"id": "report", "x": 320, "y": 258, "width": 260, "height": 100,
                 "label": "5. Build a report", "detail": "Outputs, matches and sizes\nRecord restoration results", "color": "#fff0cc"},
                {"id": "save", "x": 24, "y": 258, "width": 260, "height": 100,
                 "label": "6. Save and revisit", "detail": "JSON / HTML / CSV / TXT\nBundles and experiment history", "color": "#fff0cc"},
            ],
            "edges": [
                {"from": "input", "to": "transform"},
                {"from": "transform", "to": "detect"},
                {"from": "detect", "to": "verify"},
                {"from": "verify", "to": "report"},
                {"from": "report", "to": "save"},
            ],
        }
    return {
        "title": "Framework architecture",
        "subtitle": "One shared engine supports the desktop interface, terminal tools, and saved reports.",
        "width": 900,
        "height": 420,
        "nodes": [
            {"id": "frontends", "x": 24, "y": 100, "width": 190, "height": 106,
             "label": "GUI + CLI", "detail": "Desktop GUI / terminal\nShared application APIs", "color": "#dfeaff"},
            {"id": "core", "x": 246, "y": 100, "width": 190, "height": 106,
             "label": "Transform core", "detail": "Base64 / XOR / ROT13\nReversible text layers", "color": "#ece2fc"},
            {"id": "detector", "x": 468, "y": 76, "width": 190, "height": 106,
             "label": "Simulated detector", "detail": "Literal keyword checks\nOriginal vs output", "color": "#ddf3e5"},
            {"id": "verifier", "x": 468, "y": 244, "width": 190, "height": 106,
             "label": "Checksum verifier", "detail": "Reverse known layers\nCheck source SHA-256", "color": "#ddf3e5"},
            {"id": "reports", "x": 690, "y": 160, "width": 186, "height": 106,
             "label": "Reports + history", "detail": "JSON / HTML / CSV / TXT\nBundles and history", "color": "#fff0cc"},
            {"id": "binary", "x": 24, "y": 276, "width": 190, "height": 88,
             "label": "Binary codec", "detail": "Raw bytes to encoded text\nDecode back to bytes", "color": "#dfeaff"},
            {"id": "demo", "x": 246, "y": 276, "width": 190, "height": 88,
             "label": "Fixed demo runner", "detail": "Fixed harmless examples\nNo arbitrary execution", "color": "#fde8ee"},
        ],
        "edges": [
            {"from": "frontends", "to": "core"},
            {"from": "binary", "to": "core"},
            {"from": "demo", "to": "core"},
            {"from": "core", "to": "detector"},
            {"from": "core", "to": "verifier"},
            {"from": "detector", "to": "reports"},
            {"from": "verifier", "to": "reports"},
        ],
    }


def _diagram_wrap(text, maximum):
    """Wrap built-in labels while keeping rendering independent of GUI fonts."""
    lines = []
    for paragraph in str(text).splitlines() or [""]:
        current = ""
        for word in paragraph.split():
            while len(word) > maximum:
                if current:
                    lines.append(current)
                    current = ""
                lines.append(word[:maximum])
                word = word[maximum:]
            if not word:
                continue
            if current and len(current) + len(word) + 1 > maximum:
                lines.append(current)
                current = word
            else:
                current = f"{current} {word}" if current else word
        lines.append(current)
    return lines


def _diagram_edge(source, destination):
    """Route an orthogonal arrow between the nearest opposing card edges."""
    sx = source["x"] + source["width"] / 2
    sy = source["y"] + source["height"] / 2
    tx = destination["x"] + destination["width"] / 2
    ty = destination["y"] + destination["height"] / 2
    if abs(tx - sx) >= abs(ty - sy):
        direction = 1 if tx >= sx else -1
        sx += direction * source["width"] / 2
        tx -= direction * destination["width"] / 2
        middle = (sx + tx) / 2
        return f"M {sx:g} {sy:g} H {middle:g} V {ty:g} H {tx:g}"
    direction = 1 if ty >= sy else -1
    sy += direction * source["height"] / 2
    ty -= direction * destination["height"] / 2
    middle = (sy + ty) / 2
    return f"M {sx:g} {sy:g} V {middle:g} H {tx:g} V {ty:g}"


def render_diagram_svg(kind):
    """Render an escaped, standalone SVG from a whitelisted built-in diagram."""
    spec = diagram_spec(kind)
    escaped = lambda value: html.escape(str(value), quote=True)
    width, height = spec["width"], spec["height"]
    nodes = {node["id"]: node for node in spec["nodes"]}
    legend = (
        "Literal-pattern checks and exact restoration are not real antivirus / EDR testing."
        if kind == "workflow" else
        "Fixed demos use harmless built-in examples. Arbitrary user payloads are never executed."
    )
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        'role="img" aria-labelledby="diagram-title diagram-description">',
        f'<title id="diagram-title">{escaped(spec["title"])}</title>',
        f'<desc id="diagram-description">{escaped(spec["subtitle"])} {escaped(legend)}</desc>',
        '<defs><marker id="diagram-arrow" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto" markerUnits="strokeWidth">'
        '<path d="M 0 0 L 8 4.5 L 0 9 Z" fill="#60756b"/></marker></defs>',
        f'<rect width="{width}" height="{height}" rx="14" fill="#f6f8f4"/>',
        '<g font-family="Segoe UI,Arial,sans-serif">',
        f'<text x="24" y="30" fill="#26352d" font-size="21" font-weight="700">{escaped(spec["title"])}</text>',
        f'<text x="24" y="53" fill="#5c6d63" font-size="12">{escaped(spec["subtitle"])}</text>',
    ]
    for edge in spec["edges"]:
        path = _diagram_edge(nodes[edge["from"]], nodes[edge["to"]])
        parts.append(
            f'<path d="{escaped(path)}" fill="none" stroke="#60756b" stroke-width="1.8" '
            'stroke-linejoin="round" marker-end="url(#diagram-arrow)"/>'
        )
    for node in spec["nodes"]:
        x, y, card_width, card_height = (node[field] for field in ("x", "y", "width", "height"))
        parts.append(
            f'<g id="node-{escaped(node["id"])}">'
            f'<rect x="{x}" y="{y}" width="{card_width}" height="{card_height}" rx="12" '
            f'fill="{escaped(node.get("color", "#ffffff"))}" stroke="#c7d6cb" stroke-width="1.1"/>'
        )
        label_lines = _diagram_wrap(node["label"], max(12, int((card_width - 32) / 7.3)))
        detail_lines = _diagram_wrap(node["detail"], max(15, int((card_width - 32) / 5.9)))
        for index, line in enumerate(label_lines):
            parts.append(
                f'<text x="{x + 14}" y="{y + 27 + index * 17}" fill="#26352d" '
                f'font-size="14" font-weight="650">{escaped(line)}</text>'
            )
        detail_y = y + 51 + (len(label_lines) - 1) * 17
        for index, line in enumerate(detail_lines):
            parts.append(
                f'<text x="{x + 14}" y="{detail_y + index * 15}" fill="#42574a" '
                f'font-size="11.5">{escaped(line)}</text>'
            )
        parts.append("</g>")
    parts.extend([
        f'<text x="24" y="{height - 24}" fill="#5c6d63" font-size="10.5">{escaped(legend)}</text>',
        "</g></svg>",
    ])
    return "\n".join(parts)


def write_diagram_svg(kind, path):
    """Save SVG as exact UTF-8 with exclusive creation."""
    return write_text_output(render_diagram_svg(kind), path)


def write_diagram_html(kind, path):
    """Save a self-contained, printable HTML page containing the escaped SVG."""
    spec = diagram_spec(kind)
    svg = render_diagram_svg(kind)
    escaped = lambda value: html.escape(str(value), quote=True)
    document = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'none\'; '
        'style-src \'unsafe-inline\'; img-src \'none\'; object-src \'none\'; base-uri \'none\'; form-action \'none\'">'
        f'<title>{escaped(spec["title"])} — PayloadLab</title>'
        '<style>body{margin:0;background:#f6f8f4;color:#26352d;font:15px/1.5 "Segoe UI",Arial,sans-serif}'
        'main{max-width:1100px;margin:28px auto;padding:22px;background:#fff;border:1px solid #d7e1d9;border-radius:14px}'
        '.eyebrow{margin:0 0 16px;color:#17683b;font-weight:700;letter-spacing:.06em;font-size:12px}'
        'svg{display:block;width:100%;height:auto}footer{margin-top:18px;color:#5c6d63;font-size:12px}'
        '@page{size:A4 landscape;margin:12mm}@media print{body{background:#fff}main{margin:0;padding:0;border:0;max-width:none}footer{font-size:9pt}}'
        '</style></head><body><main><p class="eyebrow">PAYLOADLAB · PROJECT DIAGRAM</p>'
        f'{svg}<footer>Generated (UTC): {escaped(utc_now())}. Static diagram; no scripts or remote resources.</footer>'
        '</main></body></html>'
    )
    return write_text_output(document, path)
