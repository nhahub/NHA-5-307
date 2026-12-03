"""Prepare the images the report uses (backgrounds + partner logos).

Input : the original PNG files in assets_src/ (backgrounds and the two logos, exactly as supplied).
Output: StaticResources/RegisteredResources/*  (smaller JPEG backgrounds, cropped logos, white rounded "badges").
Run   : python make_assets.py <out_dir>
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

SRC = Path(__file__).resolve().parent / "assets_src"
GOLD = (227, 179, 65)

BACKGROUNDS = {            # source file -> output name (JPEG keeps the report light; the smooth navy one stays PNG to avoid banding)
    "powerbi_background_aurora_1920x1080.png": ("bg_aurora.jpg", "JPEG"),
    "powerbi_background_gold_1920x1080.png": ("bg_gold.jpg", "JPEG"),
    "powerbi_background_multicolor_1920x1080.png": ("bg_multicolor.jpg", "JPEG"),
    "powerbi_background_solar_glass_1920x1080.png": ("bg_solar.jpg", "JPEG"),
    "powerbi_background_empty_1920x1080.png": ("bg_navy.png", "PNG"),
}


def crop_content(im: Image.Image, margin: int = 24, threshold: int = 740) -> Image.Image:
    a = np.asarray(im.convert("RGB")).astype(int)
    ys, xs = np.where(a.sum(axis=2) < threshold)          # anything that is not (nearly) white
    box = (max(xs.min() - margin, 0), max(ys.min() - margin, 0),
           min(xs.max() + margin, im.width), min(ys.max() + margin, im.height))
    return im.convert("RGB").crop(box)


def fit_height(im: Image.Image, h: int) -> Image.Image:
    return im.resize((round(im.width * h / im.height), h), Image.LANCZOS)


def rounded_badge(logos: list, height: int = 240, pad: int = 26, gap: int = 30, radius: int = 34) -> Image.Image:
    """White rounded card with a thin gold border holding one or more logos side by side."""
    inner = height - 2 * pad
    parts = [fit_height(l, inner) for l in logos]
    width = 2 * pad + sum(p.width for p in parts) + (len(parts) - 1) * (gap * 2 + 2)
    ss = 3                                                        # supersample for smooth anti-aliased corners
    big = Image.new("RGBA", (width * ss, height * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    d.rounded_rectangle([0, 0, width * ss - 1, height * ss - 1], radius=radius * ss, fill=(255, 255, 255, 255))
    d.rounded_rectangle([1 * ss, 1 * ss, width * ss - 1 - ss, height * ss - 1 - ss], radius=radius * ss,
                        outline=GOLD + (255,), width=3 * ss)
    card = big.resize((width, height), Image.LANCZOS)
    x = pad
    for i, p in enumerate(parts):
        card.paste(p, (x, (height - p.height) // 2))
        x += p.width
        if i < len(parts) - 1:
            x += gap
            ImageDraw.Draw(card).rectangle([x, pad + 8, x + 1, height - pad - 8], fill=(214, 206, 188, 255))
            x += 2 + gap
    return card


# ---- partner / source / technology tiles. A real logo dropped in assets_src/logos/<key>.png is used as it is (on a white tile);
# until then the tile shows the name in plain type (no imitation of anybody's logo).
LOGO_DIR = SRC / "logos"
TILES = {      # key -> (display name, output prefix)
    "wuzzuf": ("Wuzzuf", "src"), "jooble": ("Jooble", "src"), "forasna": ("Forasna", "src"), "bayt": ("Bayt", "src"),
    "python": ("Python", "tech"), "docker": ("Docker", "tech"), "minio": ("MinIO", "tech"), "sqlserver": ("SQL Server", "tech"),
    "powerbi": ("Power BI", "tech"), "airflow": ("Airflow", "tech"),
}
TILE_W, TILE_H = 480, 150


def load_font(size: int):
    for candidate in ("/usr/share/fonts/opentype/inter/Inter-Bold.otf", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf",
                      "/System/Library/Fonts/Helvetica.ttc", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def tile(name: str, logo: Image.Image | None) -> Image.Image:
    ss = 2
    big = Image.new("RGBA", (TILE_W * ss, TILE_H * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    fill = (255, 255, 255, 255)
    d.rounded_rectangle([0, 0, TILE_W * ss - 1, TILE_H * ss - 1], radius=30 * ss, fill=fill, outline=GOLD + (200,), width=2 * ss)
    card = big.resize((TILE_W, TILE_H), Image.LANCZOS)
    if logo is not None:
        box = (TILE_W - 90, TILE_H - 44)
        scale = min(box[0] / logo.width, box[1] / logo.height)
        lg = logo.convert("RGBA").resize((max(1, round(logo.width * scale)), max(1, round(logo.height * scale))), Image.LANCZOS)
        card.alpha_composite(lg, ((TILE_W - lg.width) // 2, (TILE_H - lg.height) // 2))
    else:
        size = 58
        font = load_font(size)
        while ImageDraw.Draw(card).textlength(name, font=font) > TILE_W - 70 and size > 20:
            size -= 4
            font = load_font(size)
        ImageDraw.Draw(card).text((TILE_W / 2, TILE_H / 2), name, font=font, fill=(11, 21, 48, 255), anchor="mm")
    return card


def make_tiles(out: Path) -> None:
    for key, (name, prefix) in TILES.items():
        logo = None
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            f = LOGO_DIR / f"{key}{ext}"
            if f.exists():
                logo = Image.open(f)
                break
        tile(name, logo).save(out / f"{prefix}_{key}.png", optimize=True)


# ---- luxury cover: background in the colours of the two logos (Rowad Misr Digital: emerald + azure, MCIT: black + gold) ----
NAVY_DEEP, NAVY = (4, 9, 26), (9, 20, 48)
EMERALD, AZURE = (12, 180, 132), (60, 140, 208)


def glow(size, center, radius, color, strength):
    w, h = size
    y, x = np.mgrid[0:h, 0:w]
    d = np.sqrt(((x - center[0]) / radius[0]) ** 2 + ((y - center[1]) / radius[1]) ** 2)
    a = np.clip(1 - d, 0, 1) ** 2.2 * strength
    return a[..., None] * np.array(color, dtype=float)[None, None, :]


def circuit_layer(size, seed=7, circuit_palette=(EMERALD, AZURE)):
    """Thin right-angle / 45-degree traces that end in small rings: the circuit motif of the Rowad Misr Digital mark."""
    rng = np.random.default_rng(seed)
    w, h = size
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    step = 54
    dirs = [(1, 0), (0, 1), (-1, 0), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
    for i in range(40):
        zone = rng.integers(0, 2)                                # right edge or bottom edge only: the text side stays calm
        if zone == 0:
            x, y = w - int(rng.integers(0, 10)) * step, int(rng.integers(0, h // step)) * step
        else:
            x, y = int(rng.integers((w // 2) // step, w // step)) * step, h - int(rng.integers(0, 5)) * step
        col = tuple(circuit_palette[int(rng.integers(0, len(circuit_palette)))]) + (int(rng.integers(40, 90)),)
        pts = [(x, y)]
        dx, dy = dirs[int(rng.integers(0, 4))]
        for _ in range(int(rng.integers(3, 8))):
            run = int(rng.integers(1, 4))
            x, y = x + dx * step * run, y + dy * step * run
            pts.append((x, y))
            if rng.random() < 0.55:
                dx, dy = dirs[int(rng.integers(0, 4))] if rng.random() < 0.8 else dirs[int(rng.integers(4, 8))]
        d.line(pts, fill=col, width=2, joint="curve")
        for px_, py_ in (pts[0], pts[-1]):
            d.ellipse([px_ - 7, py_ - 7, px_ + 7, py_ + 7], outline=col[:3] + (min(255, col[3] + 70),), width=2)
    keep = np.ones((h, w), dtype=float)                        # no lines behind the title block
    keep[80:660, 40:1010] = 0
    arr = np.asarray(layer).copy()
    arr[..., 3] = (arr[..., 3] * keep).astype('uint8')
    return Image.fromarray(arr, 'RGBA')


def logo_palette(n: int = 5) -> list[tuple[int, int, int]]:
    """The strongest, well separated brand colours found in the logos of the project (partners and tools)."""
    import colorsys
    files = [SRC / "logo_rowad_misr_digital.png", SRC / "logo_mcit.png"] + sorted(LOGO_DIR.glob("*.png"))
    bins: dict[int, list] = {}
    for f in files:
        im = Image.open(f).convert("RGBA")
        im.thumbnail((220, 220))
        a = np.asarray(im).reshape(-1, 4).astype(float) / 255
        a = a[a[:, 3] > 0.8]
        for r, g, b, _ in a[:: max(1, len(a) // 4000)]:
            h, s_, v = colorsys.rgb_to_hsv(r, g, b)
            if s_ > 0.45 and v > 0.4:
                k = int(h * 24) % 24
                e = bins.setdefault(k, [0.0, np.zeros(3)])
                e[0] += 1
                e[1] += (r, g, b)
    ranked = sorted(bins.items(), key=lambda kv: -kv[1][0])
    out_colors, used = [], []
    for k, (cnt, tot) in ranked:
        if any(min(abs(k - u), 24 - abs(k - u)) < 2 for u in used):
            continue
        c = tot / cnt * 255
        out_colors.append(tuple(int(x) for x in c))
        used.append(k)
        if len(out_colors) == n:
            break
    return out_colors


def make_cover_bg(out: Path) -> None:
    W, H = 1920, 1080
    y = np.linspace(0, 1, H)[:, None, None]
    base = np.array(NAVY_DEEP, float)[None, None, :] * (1 - y) + np.array(NAVY, float)[None, None, :] * y
    img = np.broadcast_to(base, (H, W, 3)).copy()
    pal = logo_palette(5) or [AZURE, EMERALD, GOLD]
    spots = [((0.86, 0.12), (0.55, 0.75), 0.55), ((0.10, 0.98), (0.60, 0.70), 0.50), ((0.78, 0.30), (0.30, 0.42), 0.20),
             ((0.95, 0.95), (0.40, 0.45), 0.28), ((0.30, 0.20), (0.35, 0.35), 0.12)]
    for i, ((cx, cy), (rx, ry), strength) in enumerate(spots):
        img += glow((W, H), (W * cx, H * cy), (W * rx, H * ry), pal[i % len(pal)], strength)
    rng = np.random.default_rng(3)
    img += rng.normal(0, 1.6, (H, W, 1))                       # fine grain, avoids banding
    vy, vx = np.mgrid[0:H, 0:W]
    vig = 1 - 0.38 * np.clip(np.sqrt(((vx - W / 2) / (W * 0.75)) ** 2 + ((vy - H / 2) / (H * 0.8)) ** 2), 0, 1) ** 2
    img *= vig[..., None]
    base_im = Image.fromarray(np.clip(img, 0, 255).astype("uint8")).convert("RGBA")
    base_im.alpha_composite(circuit_layer((W, H), circuit_palette=pal))
    d = ImageDraw.Draw(base_im)
    g = GOLD + (210,)
    inset, ln = 30, 90                                           # gold corner brackets
    for cx, cy, sx, sy in ((inset, inset, 1, 1), (W - inset, inset, -1, 1), (inset, H - inset, 1, -1), (W - inset, H - inset, -1, -1)):
        d.line([(cx, cy + sy * ln), (cx, cy), (cx + sx * ln, cy)], fill=g, width=3)
    fx = Image.new("RGBA", (W, H), (0, 0, 0, 0))                 # gold hairlines that fade out (hero rule, divider, sources rule)
    fd = ImageDraw.Draw(fx)
    for x0, x1, yy in ((72, 1002, 468), (72, 1848, 642)):
        for i in range(x1 - x0):
            fd.line([(x0 + i, yy), (x0 + i, yy + 1)], fill=GOLD + (int(230 * (1 - i / (x1 - x0)) ** 1.3),))
    for j in range(474):
        fd.point((1026, 126 + j), fill=GOLD + (int(210 * np.sin(np.pi * j / 474)),))
        fd.point((1027, 126 + j), fill=GOLD + (int(110 * np.sin(np.pi * j / 474)),))
    base_im.alpha_composite(fx)
    base_im.convert("RGB").save(out / "bg_cover.jpg", "JPEG", quality=92, subsampling=0, optimize=True, progressive=True)


def halo_plate(logo: Image.Image, height: int = 300) -> Image.Image:
    """The rounded white logo plate with a soft gold-and-emerald halo around it (transparent PNG)."""
    plate = rounded_badge([logo], height=height, pad=34, radius=44)
    m = 70
    canvas = Image.new("RGBA", (plate.width + 2 * m, plate.height + 2 * m), (0, 0, 0, 0))
    alpha = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(alpha).rounded_rectangle([m - 6, m - 6, m + plate.width + 6, m + plate.height + 6], radius=52, fill=255)
    from PIL import ImageFilter
    halo = Image.new("RGBA", canvas.size, GOLD + (0,))
    halo.putalpha(alpha.filter(ImageFilter.GaussianBlur(30)).point(lambda v: int(v * 0.55)))
    canvas.alpha_composite(halo)
    green = Image.new("RGBA", canvas.size, EMERALD + (0,))
    green.putalpha(alpha.filter(ImageFilter.GaussianBlur(60)).point(lambda v: int(v * 0.30)))
    canvas.alpha_composite(green)
    canvas.alpha_composite(plate, (m, m))
    return canvas


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for src, (name, fmt) in BACKGROUNDS.items():
        im = Image.open(SRC / src).convert("RGB").resize((1920, 1080), Image.LANCZOS)
        if fmt == "JPEG":
            im.save(out / name, "JPEG", quality=90, subsampling=0, optimize=True, progressive=True)
        else:
            im.save(out / name, "PNG", optimize=True)
    rowad = crop_content(Image.open(SRC / "logo_rowad_misr_digital.png"), margin=6)
    mcit = crop_content(Image.open(SRC / "logo_mcit.png"), margin=30)
    rowad.save(out / "logo_rowad.png", optimize=True)
    mcit.save(out / "logo_mcit.png", optimize=True)
    rounded_badge([mcit, rowad]).save(out / "badge_partners.png", optimize=True)
    rounded_badge([rowad], height=200).save(out / "badge_rowad.png", optimize=True)
    rounded_badge([mcit], height=200).save(out / "badge_mcit.png", optimize=True)
    make_tiles(out)
    make_cover_bg(out)
    halo_plate(mcit).save(out / 'cover_mcit.png', optimize=True)
    halo_plate(rowad).save(out / 'cover_rowad.png', optimize=True)
    for f in sorted(out.iterdir()):
        print(f"{f.name:22s} {f.stat().st_size / 1024:8.0f} KB")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
