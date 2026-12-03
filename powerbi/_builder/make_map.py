"""Draws the stylised Egypt outline (gold hairline + glowing Nile) that sits behind the bubble map on the Geography page.

The picture is aligned to the scatter axes (longitude / latitude) used by the report, see pages.MAP_* constants.
The outline is a simplified hand-made polygon (about 80 points), good enough for a bubble map, not a survey-grade border.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# (lon, lat) - Egypt, clockwise from Sallum on the Mediterranean coast
EGYPT = [
    (25.15, 31.57), (25.97, 31.62), (26.6, 31.55), (27.24, 31.35), (28.0, 31.05), (28.95, 30.83), (29.5, 30.95), (29.92, 31.20),
    (30.42, 31.45), (30.8, 31.55), (31.1, 31.62), (31.5, 31.52), (31.82, 31.45), (32.1, 31.33), (32.3, 31.26), (32.7, 31.1),
    (33.2, 31.08), (33.8, 31.13), (34.24, 31.29),
    (34.35, 30.9), (34.5, 30.45), (34.62, 30.0), (34.78, 29.75), (34.89, 29.49),                       # Israel border
    (34.66, 29.03), (34.5, 28.5), (34.33, 27.91), (34.25, 27.73),                                        # Gulf of Aqaba
    (33.9, 27.9), (33.62, 28.24), (33.2, 28.9), (33.05, 29.2), (32.9, 29.4), (32.72, 29.59), (32.56, 29.97),   # Sinai side of the Gulf of Suez
    (32.35, 29.6), (32.5, 29.3), (32.66, 29.11), (32.9, 28.7), (33.1, 28.35), (33.45, 27.8), (33.8, 27.26), (33.94, 26.75),
    (34.28, 26.1), (34.6, 25.5), (34.9, 25.06), (35.2, 24.5), (35.48, 23.9), (35.7, 23.5), (35.6, 23.1), (35.8, 22.35),
    (36.65, 22.2), (36.9, 22.0),                                                                          # Red Sea coast
    (31.0, 22.0), (25.0, 22.0),                                                                           # Sudan border
    (25.0, 25.0), (25.0, 29.2), (25.0, 31.3),                                                             # Libya border
]
NILE = [(32.88, 23.97), (32.87, 24.5), (32.87, 24.98), (32.78, 25.4), (32.65, 25.70), (32.72, 26.16), (32.3, 26.35), (31.69, 26.56),
        (31.4, 26.9), (31.18, 27.18), (30.9, 27.7), (30.75, 28.11), (30.9, 28.6), (31.1, 29.07), (31.2, 29.6), (31.23, 30.03), (31.25, 30.2)]
ROSETTA = [(31.25, 30.2), (31.0, 30.6), (30.85, 31.0), (30.5, 31.3), (30.4, 31.45)]
DAMIETTA = [(31.25, 30.2), (31.5, 30.7), (31.7, 31.1), (31.82, 31.42)]
NASSER = [(32.88, 23.97), (32.95, 23.5), (32.85, 23.0), (32.7, 22.6), (32.3, 22.3), (31.9, 22.1), (31.6, 22.0)]
SEAS = [("MEDITERRANEAN SEA", 28.9, 31.62), ("RED SEA", 36.3, 24.6)]

GOLD = (227, 179, 65)
TEAL = (45, 212, 191)
SKY = (96, 165, 250)


def render(width: int, height: int, lon0: float, lon1: float, lat0: float, lat1: float, scale: int = 2) -> Image.Image:
    W, H = width * scale, height * scale

    def px(p):
        return ((p[0] - lon0) / (lon1 - lon0) * W, (lat1 - p[1]) / (lat1 - lat0) * H)

    def line_layer(points, color, w, blur=0, alpha=255):
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(layer).line([px(p) for p in points], fill=color + (alpha,), width=w, joint="curve")
        return layer.filter(ImageFilter.GaussianBlur(blur)) if blur else layer

    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    # faint graticule
    g = ImageDraw.Draw(img)
    for lon in range(26, 38, 2):
        g.line([px((lon, lat0)), px((lon, lat1))], fill=(255, 255, 255, 14), width=1 * scale)
    for lat in range(22, 33, 2):
        g.line([px((lon0, lat)), px((lon1, lat))], fill=(255, 255, 255, 14), width=1 * scale)

    poly = [px(p) for p in EGYPT]
    fill = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fill)
    fd.polygon(poly, fill=(30, 38, 84, 120))
    img.alpha_composite(fill)
    outline = EGYPT + [EGYPT[0]]
    img.alpha_composite(line_layer(outline, GOLD, 7 * scale, blur=6 * scale, alpha=150))     # glow
    img.alpha_composite(line_layer(outline, GOLD, int(1.6 * scale) + 1, alpha=235))          # hairline
    # water
    for pts, w in ((NILE, 2.4), (ROSETTA, 2.0), (DAMIETTA, 2.0)):
        img.alpha_composite(line_layer(pts, TEAL, int(6 * scale), blur=4 * scale, alpha=120))
        img.alpha_composite(line_layer(pts, TEAL, max(2, int(w * scale)), alpha=235))
    img.alpha_composite(line_layer(NASSER, SKY, int(5 * scale), blur=3 * scale, alpha=110))
    img.alpha_composite(line_layer(NASSER, SKY, int(3.4 * scale), alpha=210))

    # sea labels
    font = None
    for candidate in ("/usr/share/fonts/opentype/inter/Inter-Medium.otf", "C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf",
                      "/System/Library/Fonts/Helvetica.ttc", "DejaVuSans.ttf"):
        try:
            font = ImageFont.truetype(candidate, 9 * scale)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()
    d = ImageDraw.Draw(img)
    for text, lon, lat in SEAS:
        x, y = px((lon, lat))
        d.text((x, y), "  ".join(text), font=font, fill=(185, 180, 166, 90), anchor="mm")
    return img


def main(out: Path, width: int, height: int, lon0: float, lon1: float, lat0: float, lat1: float) -> None:
    img = render(width, height, lon0, lon1, lat0, lat1, scale=3)
    img.save(out, optimize=True)
    print("map", out, img.size, out.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    import pages  # noqa: E402  (constants live next to the layout)

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "egypt_map.png")
    main(out, int(pages.MAP_W), int(pages.MAP_H), *pages.MAP_AXES)
