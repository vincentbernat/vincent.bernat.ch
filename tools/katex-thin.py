"""Make KaTeX fonts thinner, keeping advance widths.

Run with `fontforge -lang=py -script` inside the KaTeX font directory.
"""

import glob

import fontforge

# With more than 10 units, some glyphs break.
DELTA = -10

for path in glob.glob("KaTeX_*.ttf"):
    font = fontforge.open(path)
    font.is_quadratic = False
    for glyph in font.glyphs():
        if glyph.foreground.isEmpty():
            continue
        # KaTeX has its own copy of the metrics
        width = glyph.width
        glyph.changeWeight(DELTA, "auto", 0, 0, "squish")
        glyph.width = width
    base = path.removesuffix(".ttf")
    for ext in ("ttf", "woff", "woff2"):
        font.generate(f"{base}.{ext}")
