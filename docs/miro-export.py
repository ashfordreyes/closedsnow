#!/usr/bin/env python3
"""Render the Miro stack diagram to docs/miro-board.png (ADR-0056), shown in README.md.

Input: the output of the Miro MCP tool `canvas_read_as_svg` for the whole board,
either the saved tool-result JSON file ({"svg": "...", ...}) or the bare SVG.
That "canvas composer" SVG only describes items (text sits in data attributes,
connectors are endpoint ids), so this script draws it as a plain SVG and
screenshots it with headless Chrome/Chromium.

Usage: python3 docs/miro-export.py <canvas_read_as_svg result> [out.png]
"""
import datetime
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

BOARD_URL = "https://miro.com/app/board/uXjVEKyAdio=/"
DEFAULT_OUT = Path(__file__).resolve().parent / "miro-board.png"
PAD = 60
HEADER = 50
FONTS = {"fredoka_one": "'Fredoka One','Fredoka',sans-serif", "open_sans": "'Open Sans',sans-serif"}
STICKY_COLORS = {"light_yellow": "#fff9b1", "light_blue": "#c6dcff", "yellow": "#f5d128",
                 "light_green": "#d5f692", "light_pink": "#ffcee0", "gray": "#e6e6e6"}


def load_svg(path):
    raw = Path(path).read_text()
    if raw.lstrip().startswith("{"):
        data = json.loads(raw)
        if not data.get("success", True):
            sys.exit(f"Miro read failed: {data.get('message')}")
        raw = data["svg"]
    return ET.fromstring(raw)


def plain_text(content):
    """Miro rich text -> plain text; markup is dropped so board text cannot inject HTML."""
    text = re.sub(r"</p>\s*<p>|<br\s*/?>", "\n", content)
    return html.unescape(re.sub(r"<[^>]+>", "", text)).strip()


def text_box(x, y, w, h, text, color, font, size, align, valign, pad=8):
    justify = {"top": "flex-start", "bottom": "flex-end"}.get(valign, "center")
    style = (f"width:{w}px;height:{h}px;box-sizing:border-box;padding:{pad}px;display:flex;"
             f"flex-direction:column;justify-content:{justify};text-align:{align};color:{color};"
             f"font-family:{FONTS.get(font, 'sans-serif')};font-size:{size}px;line-height:1.25;"
             "white-space:pre-wrap;overflow-wrap:anywhere;overflow:hidden")
    return (f'<foreignObject x="{x}" y="{y}" width="{w}" height="{h}">'
            f'<div xmlns="http://www.w3.org/1999/xhtml" style="{style}">{html.escape(text)}</div>'
            "</foreignObject>")


def anchor(box, side, toward):
    x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    if not side:  # Miro picks the side facing the other end
        dx, dy = toward[0] - cx, toward[1] - cy
        side = ("right" if dx > 0 else "left") if abs(dx) * h > abs(dy) * w else ("bottom" if dy > 0 else "top")
    return {"right": ((x + w, cy), (1, 0)), "left": ((x, cy), (-1, 0)),
            "top": ((cx, y), (0, -1)), "bottom": ((cx, y + h), (0, 1))}[side]


def render(root):
    tag = lambda el: el.tag.split("}")[-1]
    boxes, shapes, lines = {}, [], []
    for el in root:
        a = el.attrib
        if tag(el) == "line":
            lines.append(a)
            continue
        box = tuple(float(a[k]) for k in ("x", "y", "width", "height"))
        boxes[a["id"]] = box
        x, y, w, h = box
        if tag(el) == "textArea":
            shapes.append(text_box(x, y, w, h, (el.text or "").strip(), a.get("fill", "#1a1a1a"),
                                   a.get("font-family"), a.get("font-size", "16"),
                                   a.get("text-align", "left"), "top", pad=0))
        elif a.get("data-type") == "sticky":
            fill = STICKY_COLORS.get(a.get("data-color"), "#fff9b1")
            shapes.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" filter="url(#shadow)"/>')
            shapes.append(text_box(x, y, w, h, plain_text(a.get("data-content", "")), "#1a1a1a",
                                   "open_sans", 16, a.get("data-text-align", "center"),
                                   a.get("data-text-align-vertical", "middle"), pad=14))
        else:
            shapes.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{a.get("rx", 0)}" '
                          f'fill="{a.get("fill", "none")}" stroke="{a.get("stroke", "none")}" stroke-width="2"/>')
            shapes.append(text_box(x, y, w, h, plain_text(a.get("data-content", "")),
                                   a.get("data-text-color", "#1a1a1a"), a.get("data-font-family"),
                                   a.get("data-font-size", "16"), a.get("data-text-align", "center"),
                                   a.get("data-text-align-vertical", "middle")))

    markers, paths = {}, []
    for a in lines:
        s, e = boxes.get(a["data-start"]), boxes.get(a["data-end"])
        if not s or not e:
            continue  # endpoint outside the exported area
        center = lambda b: (b[0] + b[2] / 2, b[1] + b[3] / 2)
        (p0, n0) = anchor(s, a.get("data-start-side"), center(e))
        (p1, n1) = anchor(e, a.get("data-end-side"), center(s))
        k = max(40.0, (abs(p1[0] - p0[0]) + abs(p1[1] - p0[1])) / 3)
        c0 = (p0[0] + n0[0] * k, p0[1] + n0[1] * k)
        c1 = (p1[0] + n1[0] * k, p1[1] + n1[1] * k)
        color = a.get("stroke", "#333333")
        mid = markers.setdefault(color, f"arrow{len(markers)}")
        end = f' marker-end="url(#{mid})"' if a.get("data-arrow") in ("end", "both") else ""
        start = f' marker-start="url(#{mid})"' if a.get("data-arrow") in ("start", "both") else ""
        dash = f' stroke-dasharray="{a["stroke-dasharray"]}"' if "stroke-dasharray" in a else ""
        paths.append(f'<path d="M{p0[0]},{p0[1]} C{c0[0]},{c0[1]} {c1[0]},{c1[1]} {p1[0]},{p1[1]}" fill="none" '
                     f'stroke="{color}" stroke-width="{a.get("stroke-width", "2")}"{dash}{start}{end}/>')

    x0 = min(b[0] for b in boxes.values()) - PAD
    y0 = min(b[1] for b in boxes.values()) - PAD - HEADER
    w = max(b[0] + b[2] for b in boxes.values()) + PAD - x0
    h = max(b[1] + b[3] for b in boxes.values()) + PAD - y0
    defs = "".join(
        f'<marker id="{mid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" '
        f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{color}"/></marker>'
        for color, mid in markers.items())
    defs += '<filter id="shadow"><feDropShadow dx="0" dy="2" stdDeviation="3" flood-opacity="0.2"/></filter>'
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    header = text_box(x0 + PAD, y0 + 16, w - 2 * PAD, HEADER, f"Exported {stamp} from {BOARD_URL} "
                      "(docs/miro-export.py, ADR-0056). The Miro board is the source of truth.",
                      "#666666", "open_sans", 16, "left", "top", pad=0)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="{x0} {y0} {w} {h}">'
           f'<defs>{defs}</defs><rect x="{x0}" y="{y0}" width="{w}" height="{h}" fill="#ffffff"/>'
           f'{header}{"".join(paths)}{"".join(shapes)}</svg>')
    return svg, w, h


# Miro shrinks text that does not fit its box; do the same before the screenshot.
FIT_TEXT = """<script>
for (const d of document.querySelectorAll('foreignObject > div')) {
  let size = parseFloat(d.style.fontSize);
  while (d.scrollHeight > d.clientHeight + 1 && size > 6) d.style.fontSize = (size -= 0.5) + 'px';
}
</script>"""


def to_png(svg, w, h, out):
    chrome = next((p for p in map(shutil.which, ("google-chrome", "chromium", "chromium-browser")) if p), None)
    if not chrome:
        sys.exit("Need google-chrome or chromium on PATH to render the PNG.")
    page = (f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>"
            f"html,body{{margin:0}}svg{{display:block}}</style></head><body>{svg}{FIT_TEXT}</body></html>")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp, "board.html")
        src.write_text(page)
        # Own profile dir, so a running Chrome window is not reused.
        subprocess.run([chrome, "--headless", "--disable-gpu", "--hide-scrollbars",
                        f"--window-size={int(w) + 1},{int(h) + 1}", f"--user-data-dir={tmp}/profile",
                        f"--screenshot={out}", src.as_uri()],
                       check=True, capture_output=True, timeout=120)


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    out = Path(sys.argv[2]).resolve() if len(sys.argv) == 3 else DEFAULT_OUT
    svg, w, h = render(load_svg(sys.argv[1]))
    to_png(svg, w, h, out)
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
