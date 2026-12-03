"""Mock-up renderer: draws every page from the same specification the report is generated from, with real numbers.

It is an APPROXIMATION of what Power BI draws (fonts, spacing and chart internals differ); it exists to check layout,
colour, text fit and numbers before the file is opened in Power BI Desktop.

    python3 preview.py <gold_parquet_dir> <out_dir> [page_key ...]
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import measures_py as MP
import pages as P
import theme as T
from pbir import MEASURES, Vis
from simulate import Model

S = 1.5
ASSETS = Path(__file__).resolve().parent.parent / "assets_out"
FONTS = "/usr/share/fonts/opentype/inter/Inter-{}.otf"
PX_PER_PT = 2.0                      # 1pt = 1.333px at 96 dpi, times S=1.5

ORDERS = {"Weekday": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
          "Seniority": ["Junior", "Mid", "Senior", "Supervisor", "Manager", "Unspecified"],
          "Skills Band": ["No skills listed", "1-3 skills", "4-6 skills", "7-10 skills", "11+ skills"]}


def rgb(h: str, a: int = 255):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


_font_cache: dict = {}


def font(pt: float, weight: str = "Regular") -> ImageFont.FreeTypeFont:
    key = (round(pt * 4), weight)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(FONTS.format(weight), max(8, int(round(pt * PX_PER_PT))))
    return _font_cache[key]


def tw(d: ImageDraw.ImageDraw, s: str, f) -> float:
    return d.textlength(s, font=f)


def trunc(d, s: str, f, maxw: float) -> str:
    if tw(d, s, f) <= maxw:
        return s
    while len(s) > 1 and tw(d, s + "…", f) > maxw:
        s = s[:-1]
    return s + "…"


def wrap(d, s: str, f, maxw: float) -> list[str]:
    words, lines, cur = s.split(" "), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if tw(d, t, f) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


AR = re.compile("[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
_ar_fonts: dict = {}


class SmartDraw(ImageDraw.ImageDraw):
    """ImageDraw that switches to a font with Arabic glyphs (DejaVu Sans) when the text contains Arabic."""

    @staticmethod
    def _f(text, font):
        if font is not None and AR.search(str(text)):
            size = font.size
            if size not in _ar_fonts:
                _ar_fonts[size] = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size)
            return _ar_fonts[size]
        return font

    def text(self, xy, text, fill=None, font=None, anchor=None, **kw):
        return super().text(xy, text, fill=fill, font=self._f(text, font), anchor=anchor, **kw)

    def textlength(self, text, font=None, **kw):
        return super().textlength(text, font=self._f(text, font), **kw)


class Canvas:
    def __init__(self, bg: Image.Image) -> None:
        self.img = bg.convert("RGBA")
        self.d = SmartDraw(self.img)

    def overlay(self, fn) -> None:
        layer = Image.new("RGBA", self.img.size, (0, 0, 0, 0))
        fn(ImageDraw.Draw(layer))
        self.img.alpha_composite(layer)
        self.d = SmartDraw(self.img)

    def rrect(self, box, radius, fill=None, outline=None, width=1) -> None:
        self.overlay(lambda d: d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width))


def sc(v: float) -> float:
    return v * S


def box_of(v: Vis):
    return sc(v.x), sc(v.y), sc(v.x + v.w), sc(v.y + v.h)


# ------------------------------------------------------------------------------------------------ chrome of a visual
def draw_panel(c: Canvas, v: Vis) -> float:
    """Panel + title (+ subtitle); returns the y (px) where the plot area starts."""
    x0, y0, x1, y1 = box_of(v)
    if v.panel:
        c.rrect((x0, y0, x1, y1), sc(14), fill=rgb(T.PANEL, int(255 * (1 - v.panel_transparency / 100))), outline=rgb(T.BORDER), width=max(1, int(S)))
    y = y0 + sc(9)
    if v.title and v.kind != "card":
        c.d.text((x0 + sc(14), y), v.title, font=font(11, "SemiBold"), fill=rgb(T.TEXT))
        y += sc(19)
        if v.subtitle:
            c.d.text((x0 + sc(14), y - sc(1)), v.subtitle, font=font(9), fill=rgb(T.TEXT2))
            y += sc(15)
    return y + sc(4)


def fmt_cat(k) -> str:
    if isinstance(k, pd.Timestamp):
        return k.strftime("%d %b")
    return str(k)


def order_df(df: pd.DataFrame, v: Vis, cat_col: str, measure: str) -> pd.DataFrame:
    if df.empty:
        return df
    if cat_col in ORDERS:
        rank = {k: i for i, k in enumerate(ORDERS[cat_col])}
        return df.assign(_o=df["key"].map(rank).fillna(99)).sort_values("_o").drop(columns="_o")
    if cat_col == "Month Label":
        return df.assign(_o=pd.to_datetime(df["key"], format="%b %y")).sort_values("_o").drop(columns="_o")
    if v.sort and v.sort[0] == "c":
        return df.sort_values("key", ascending=v.sort[3] == "Ascending")
    return df.sort_values(measure, ascending=False, na_position="last")


# ------------------------------------------------------------------------------------------------ visual drawers
class Renderer:
    def __init__(self, ev: MP.Ev) -> None:
        self.ev = ev
        self.cache: dict = {}

    def table(self, ctx, cat, vals, key=None):
        k = (id(ctx[0]), cat, tuple(vals))
        if k not in self.cache:
            self.cache[k] = self.ev.table(ctx[0], ctx[1], cat, vals, parent=ctx)
        return self.cache[k]

    # --- card
    def card(self, c: Canvas, v: Vis, ctx) -> None:
        x0, y0, x1, y1 = box_of(v)
        if v.panel:
            c.rrect((x0, y0, x1, y1), sc(14), fill=rgb(T.PANEL, int(255 * 0.75)), outline=rgb(T.BORDER), width=max(1, int(S)))
        m = v.vals[0]
        val = self.ev.val(m, ctx[0], ctx[1], parent=ctx)
        s = MP.fmt_value(m, val) or "–"
        size = v.opts.get("size", 22)
        col = v.opts.get("value_color", T.TEXT)
        f = font(size, "Bold" if v.opts.get("bold", True) else "SemiBold")
        pad = sc(14)
        if v.opts.get("accent", True) and v.panel:
            c.overlay(lambda d: d.rounded_rectangle((x0 + sc(2), y0 + sc(12), x0 + sc(5.5), y1 - sc(12)), radius=sc(2), fill=rgb(v.color or T.GOLD)))
        ty = y0 + sc(9)
        if v.title:
            c.d.text((x0 + pad, ty), v.title, font=font(v.opts.get("title_size", 9), "SemiBold"), fill=rgb(v.opts.get("title_color", T.TEXT2)))
            ty += sc(v.opts.get("title_size", 9) * 1.333 + 6)
        if v.opts.get("wrap"):
            lines = wrap(c.d, s, f, x1 - x0 - 2 * pad)[:3]
            if not v.title:                                      # title-less card: centre the text block vertically
                ty = (y0 + y1) / 2 - len(lines) * f.size * 1.2 / 2
            for i, ln in enumerate(lines):
                c.d.text((x0 + pad, ty + i * f.size * 1.2), ln, font=f, fill=rgb(col))
        else:
            s = trunc(c.d, s, f, x1 - x0 - 2 * pad)
            if v.opts.get("align") == "right":
                c.d.text((x1 - sc(6), (y0 + y1) / 2), s, font=f, fill=rgb(col), anchor="rm")
            elif v.title:
                c.d.text((x0 + pad, ty), s, font=f, fill=rgb(col))
            else:
                c.d.text((x0 + (pad if v.panel else 0), (y0 + y1) / 2), s, font=f, fill=rgb(col), anchor="lm")

    # --- text box
    def text(self, c: Canvas, v: Vis, ctx) -> None:
        x0, y0, x1, y1 = box_of(v)
        y = draw_panel(c, v) if v.panel else y0
        y = y0 + sc(10) if (v.panel and not v.title) else y
        pad = sc(14) if v.panel else sc(4)
        for p in (v.paragraphs or []):
            runs = p["runs"] if isinstance(p, dict) else p
            sizes = [float(r["textStyle"]["fontSize"].replace("pt", "")) for r in runs if "textStyle" in r] or [10]
            x = x0 + pad
            line_h = max(sizes) * PX_PER_PT * 1.3
            maxw = (x1 - x0) - 2 * pad
            if len(runs) == 1 and tw(c.d, runs[0]["value"], font(sizes[0], "Regular")) > maxw:      # wrap long single-run paragraphs
                st = runs[0].get("textStyle", {})
                f = font(sizes[0], "Bold" if st.get("fontWeight") == "bold" else "Regular")
                for ln in wrap(c.d, runs[0]["value"], f, maxw):
                    c.d.text((x, y), ln, font=f, fill=rgb(st.get("color", T.TEXT)))
                    y += line_h
                continue
            for r in runs:
                st = r.get("textStyle", {})
                pt = float(st.get("fontSize", "10pt").replace("pt", ""))
                f = font(pt, "Bold" if st.get("fontWeight") == "bold" else "Regular")
                c.d.text((x, y), r["value"], font=f, fill=rgb(st.get("color", T.TEXT)))
                x += tw(c.d, r["value"], f)
            y += line_h

    # --- image
    def image(self, c: Canvas, v: Vis, ctx) -> None:
        x0, y0, x1, y1 = box_of(v)
        im = Image.open(ASSETS / v.image).convert("RGBA")
        w, h = int(x1 - x0), int(y1 - y0)
        if v.opts.get("scaling") == "Fit":
            r = min(w / im.width, h / im.height)
            nw, nh = int(im.width * r), int(im.height * r)
            ox, oy = int(x0 + (w - nw) / 2), int(y0 + (h - nh) / 2)
        else:
            nw, nh, ox, oy = w, h, int(x0), int(y0)
        im = im.resize((nw, nh), Image.LANCZOS)
        c.img.alpha_composite(im, (ox, oy))
        c.d = SmartDraw(c.img)

    # --- navigator
    def nav(self, c: Canvas, v: Vis, ctx, page: P.Page) -> None:
        x0, y0, x1, y1 = box_of(v)
        n = len(P.TABS)
        cw = (x1 - x0) / n
        for i, (key, title) in enumerate(P.TABS):
            cx = x0 + cw * (i + 0.5)
            sel = key == page.key
            f = font(10, "Bold" if sel else "Regular")
            if sel:
                c.rrect((x0 + cw * i + sc(4), y0 + sc(2), x0 + cw * (i + 1) - sc(4), y1 - sc(2)), sc(8), fill=rgb(T.PANEL2, int(255 * 0.7)))
                c.overlay(lambda d: d.rounded_rectangle((cx - cw * 0.3, y1 - sc(5), cx + cw * 0.3, y1 - sc(2.5)), radius=sc(1.5), fill=rgb(T.GOLD)))
            c.d.text((cx, (y0 + y1) / 2 - sc(1)), title, font=f, fill=rgb(T.GOLD if sel else T.TEXT2), anchor="mm")

    # --- slicer
    def slicer(self, c: Canvas, v: Vis, ctx) -> None:
        x0, y0, x1, y1 = box_of(v)
        c.rrect((x0, y0, x1, y1), sc(10), fill=rgb(T.PANEL, int(255 * 0.75)), outline=rgb(T.BORDER), width=max(1, int(S)))
        c.d.text((x0 + sc(10), y0 + sc(6)), v.title or "", font=font(9, "SemiBold"), fill=rgb(T.GOLD_LIGHT))
        by0 = y0 + sc(22)
        c.rrect((x0 + sc(8), by0, x1 - sc(8), y1 - sc(6)), sc(6), fill=rgb(T.PANEL2), outline=rgb(T.GRID))
        c.d.text((x0 + sc(16), (by0 + y1 - sc(6)) / 2), "All", font=font(10), fill=rgb(T.TEXT), anchor="lm")
        cx, cy = x1 - sc(20), (by0 + y1 - sc(6)) / 2
        c.d.line([(cx - sc(4), cy - sc(2)), (cx, cy + sc(2)), (cx + sc(4), cy - sc(2))], fill=rgb(T.TEXT2), width=max(1, int(sc(1.4))))

    # --- bar (horizontal)
    def bar(self, c: Canvas, v: Vis, ctx) -> None:
        top = draw_panel(c, v)
        x0, y0, x1, y1 = box_of(v)
        df = order_df(self.table(ctx, v.cat, v.vals), v, v.cat[1], v.vals[0]).dropna(subset=[v.vals[0]])
        if df.empty:
            return
        avail = y1 - top - sc(8)
        n = max(1, min(len(df), int(avail // sc(17))))
        df = df.head(n)
        rh = avail / n
        labw = min(max(tw(c.d, trunc(c.d, str(k), font(9), (x1 - x0) * 0.42), font(9)) for k in df["key"]), (x1 - x0) * 0.42)
        px0 = x0 + sc(14) + labw + sc(8)
        px1 = x1 - sc(48)
        vmax = df[v.vals[0]].max()
        col = rgb(v.color or T.GOLD)
        for i, (_, r) in enumerate(df.iterrows()):
            cy = top + rh * (i + 0.5)
            c.d.text((x0 + sc(14) + labw, cy), trunc(c.d, str(r["key"]), font(9), (x1 - x0) * 0.42), font=font(9), fill=rgb(T.TEXT2), anchor="rm")
            bw = max(sc(2), (px1 - px0) * r[v.vals[0]] / vmax)
            bh = min(rh * 0.62, sc(18))
            c.overlay(lambda d, cy=cy, bw=bw, bh=bh: d.rounded_rectangle((px0, cy - bh / 2, px0 + bw, cy + bh / 2), radius=sc(3), fill=col))
            c.d.text((px0 + bw + sc(5), cy), MP.fmt_value(v.vals[0], r[v.vals[0]]), font=font(9), fill=rgb(T.TEXT), anchor="lm")

    # --- column / stacked column
    def column(self, c: Canvas, v: Vis, ctx) -> None:
        top = draw_panel(c, v)
        x0, y0, x1, y1 = box_of(v)
        px0, px1, py0, py1 = x0 + sc(16), x1 - sc(12), top + sc(14), y1 - sc(24)
        if v.series:                                           # stacked
            cats = order_df(self.table(ctx, v.cat, v.vals), v, v.cat[1], v.vals[0])
            if cats.empty:
                return
            series_keys = sorted({k for _, Fg, Pg in [(None, f, p) for _, f, p in self.ev.groups(ctx[0], ctx[1], v.series)] for k in [Fg["Source"].iloc[0]]})
            stacks = []
            for key in cats["key"]:
                Fc = ctx[0][ctx[0][v.cat[1]] == key]
                stacks.append({s: len(Fc[Fc[v.series[1]] == s]) for s in series_keys})
            vmax = max(sum(s.values()) for s in stacks) or 1
            cw = (px1 - px0) / len(stacks)
            for i, (key, st) in enumerate(zip(cats["key"], stacks)):
                yb = py1
                for j, s in enumerate(series_keys):
                    hh = (py1 - py0) * st[s] / vmax
                    c.d.rectangle((px0 + cw * i + cw * 0.18, yb - hh, px0 + cw * (i + 1) - cw * 0.18, yb), fill=rgb(T.DATA_COLORS[j % 12]))
                    yb -= hh
                c.d.text((px0 + cw * (i + 0.5), py1 + sc(4)), str(key), font=font(v.opts.get("cat_size", 8)), fill=rgb(T.TEXT2), anchor="mt")
            lx = x1 - sc(14) - sum(tw(c.d, s, font(9)) + sc(26) for s in series_keys)
            for j, s in enumerate(series_keys):
                c.d.rectangle((lx, y0 + sc(12), lx + sc(8), y0 + sc(20)), fill=rgb(T.DATA_COLORS[j % 12]))
                c.d.text((lx + sc(11), y0 + sc(10)), s, font=font(9), fill=rgb(T.TEXT2))
                lx += tw(c.d, s, font(9)) + sc(26)
            return
        df = order_df(self.table(ctx, v.cat, v.vals), v, v.cat[1], v.vals[0]).dropna(subset=[v.vals[0]])
        if df.empty:
            return
        vmax = df[v.vals[0]].max()
        cw = (px1 - px0) / len(df)
        for i, (_, r) in enumerate(df.iterrows()):
            hh = (py1 - py0) * r[v.vals[0]] / vmax
            c.overlay(lambda d, i=i, hh=hh: d.rounded_rectangle((px0 + cw * i + cw * 0.15, py1 - hh, px0 + cw * (i + 1) - cw * 0.15, py1), radius=sc(3), fill=rgb(v.color or T.GOLD)))
            c.d.text((px0 + cw * (i + 0.5), py1 - hh - sc(3)), MP.fmt_value(v.vals[0], r[v.vals[0]]), font=font(9), fill=rgb(T.TEXT), anchor="ms")
            lab = trunc(c.d, fmt_cat(r["key"]), font(v.opts.get("cat_size", 9)), cw * 1.05)
            c.d.text((px0 + cw * (i + 0.5), py1 + sc(4)), lab, font=font(v.opts.get("cat_size", 9)), fill=rgb(T.TEXT2), anchor="mt")

    # --- line / area / combo
    def timeseries(self, c: Canvas, v: Vis, ctx) -> None:
        top = draw_panel(c, v)
        x0, y0, x1, y1 = box_of(v)
        px0, px1, py0, py1 = x0 + sc(40), x1 - sc(16), top + sc(10), y1 - sc(24)
        F = ctx[0]
        if v.cat == P.DATE:
            days = pd.date_range(self.ev.anchor - pd.Timedelta(days=59), self.ev.anchor)
            ex = F[F["Date Precision"] == "Exact date"]
            daily = ex.groupby("Posted Date").size().reindex(days, fill_value=0)
            avg = pd.Series([len(ex[(ex["Posted Date"] > d - pd.Timedelta(days=7)) & (ex["Posted Date"] <= d)]) / 7 for d in days], index=days)
            keys = list(days)
            series = [(v.vals[0], daily.values.astype(float), "col", v.colors.get(v.vals[0], T.ROSE)),
                      (v.vals2[0], avg.values, "line", v.colors.get(v.vals2[0], T.GOLD_LIGHT))]
        else:
            df = self.table(ctx, v.cat, v.vals).sort_values("key")
            keys = list(df["key"])
            series = [(v.vals[0], df[v.vals[0]].fillna(0).values.astype(float), "area", v.color or T.VIOLET)]
        vmax = max(s[1].max() for s in series) * 1.1 or 1
        for g in range(5):
            yy = py1 - (py1 - py0) * g / 4
            c.d.line([(px0, yy), (px1, yy)], fill=rgb(T.GRID), width=1)
            c.d.text((px0 - sc(6), yy), f"{vmax * g / 4:.0f}", font=font(8), fill=rgb(T.TEXT3), anchor="rm")
        n = len(keys)
        cw = (px1 - px0) / max(1, n)
        for name, vals, kind, col in series:
            pts = [(px0 + cw * (i + 0.5), py1 - (py1 - py0) * val / vmax) for i, val in enumerate(vals)]
            if kind == "col":
                for i, (px, py) in enumerate(pts):
                    c.d.rectangle((px - cw * 0.35, py, px + cw * 0.35, py1), fill=rgb(col, 200))
            elif kind == "area":
                poly = [(pts[0][0], py1)] + pts + [(pts[-1][0], py1)]
                c.overlay(lambda d, poly=poly, col=col: d.polygon(poly, fill=rgb(col, 90)))
                c.d.line(pts, fill=rgb(col), width=int(sc(2.5)), joint="curve")
            else:
                c.d.line(pts, fill=rgb(col), width=int(sc(2.5)), joint="curve")
        step = max(1, n // 7)
        for i in range(0, n, step):
            c.d.text((px0 + cw * (i + 0.5), py1 + sc(4)), fmt_cat(keys[i]), font=font(8), fill=rgb(T.TEXT2), anchor="mt")
        if len(series) > 1:
            lx = x1 - sc(14) - sum(tw(c.d, n_[0], font(9)) + sc(26) for n_ in series)
            for name, _, kind, col in series:
                c.d.rectangle((lx, y0 + sc(12), lx + sc(8), y0 + sc(20)), fill=rgb(col))
                c.d.text((lx + sc(11), y0 + sc(10)), name, font=font(9), fill=rgb(T.TEXT2))
                lx += tw(c.d, name, font(9)) + sc(26)

    # --- donut
    def donut(self, c: Canvas, v: Vis, ctx) -> None:
        top = draw_panel(c, v)
        x0, y0, x1, y1 = box_of(v)
        df = self.table(ctx, v.cat, v.vals).dropna(subset=[v.vals[0]]).sort_values(v.vals[0], ascending=False)
        if df.empty:
            return
        tot = df[v.vals[0]].sum()
        legend_right = v.opts.get("legend_pos", "Right") == "Right"
        area = (x0 + sc(10), top, x1 - sc(10), y1 - sc(8))
        if legend_right:
            dia = min(area[3] - area[1], (area[2] - area[0]) * 0.55)
            cx, cy = area[0] + dia / 2 + sc(6), (area[1] + area[3]) / 2
        else:
            dia = min(area[3] - area[1] - sc(34), area[2] - area[0])
            cx, cy = (area[0] + area[2]) / 2, area[1] + dia / 2
        SS = 3
        layer = Image.new("RGBA", (int(dia * SS) + 4, int(dia * SS) + 4), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        a0 = -90
        for j, (_, r) in enumerate(df.iterrows()):
            a1 = a0 + 360 * r[v.vals[0]] / tot
            ld.pieslice((2, 2, dia * SS + 2, dia * SS + 2), a0, a1, fill=rgb(T.DATA_COLORS[j % 12]), outline=rgb(T.PANEL), width=3)
            a0 = a1
        r_in = dia * SS * 0.30
        ld.ellipse((dia * SS / 2 + 2 - r_in, dia * SS / 2 + 2 - r_in, dia * SS / 2 + 2 + r_in, dia * SS / 2 + 2 + r_in), fill=(0, 0, 0, 0))
        layer = layer.resize((int(dia) + 2, int(dia) + 2), Image.LANCZOS)
        # punch the hole properly (alpha) and paste
        c.img.alpha_composite(layer, (int(cx - dia / 2), int(cy - dia / 2)))
        c.d = SmartDraw(c.img)
        a0 = -90
        for j, (_, r) in enumerate(df.iterrows()):
            share = r[v.vals[0]] / tot
            if share >= 0.05:
                am = math.radians(a0 + 360 * share / 2)
                rr = dia * 0.40
                c.d.text((cx + rr * math.cos(am), cy + rr * math.sin(am)), f"{share * 100:.0f}%", font=font(8, "SemiBold"), fill=rgb("#0A0F24"), anchor="mm")
            a0 += 360 * share
        lx, ly = (cx + dia / 2 + sc(14), area[1] + sc(4)) if legend_right else (area[0] + sc(4), cy + dia / 2 + sc(8))
        for j, (_, r) in enumerate(df.iterrows()):
            if legend_right:
                if ly + sc(15) > y1 - sc(6):
                    break
                c.d.rectangle((lx, ly + sc(3), lx + sc(8), ly + sc(11)), fill=rgb(T.DATA_COLORS[j % 12]))
                c.d.text((lx + sc(13), ly), trunc(c.d, str(r["key"]), font(9), x1 - lx - sc(24)), font=font(9), fill=rgb(T.TEXT2))
                ly += sc(16)
            else:
                lab = str(r["key"])
                wlab = tw(c.d, lab, font(9)) + sc(26)
                if lx + wlab > x1 - sc(8):
                    lx, ly = area[0] + sc(4), ly + sc(15)
                c.d.rectangle((lx, ly + sc(3), lx + sc(8), ly + sc(11)), fill=rgb(T.DATA_COLORS[j % 12]))
                c.d.text((lx + sc(13), ly), lab, font=font(9), fill=rgb(T.TEXT2))
                lx += wlab

    # --- treemap
    def treemap(self, c: Canvas, v: Vis, ctx) -> None:
        top = draw_panel(c, v)
        x0, y0, x1, y1 = box_of(v)
        df = self.table(ctx, v.cat, v.vals).dropna(subset=[v.vals[0]]).sort_values(v.vals[0], ascending=False)
        rects = squarify(list(df[v.vals[0]]), x0 + sc(12), top, x1 - x0 - sc(24), y1 - top - sc(10))
        for j, ((rx, ry, rw, rh), (_, r)) in enumerate(zip(rects, df.iterrows())):
            c.d.rectangle((rx + 1, ry + 1, rx + rw - 1, ry + rh - 1), fill=rgb(T.DATA_COLORS[j % 12]))
            if rw > sc(60) and rh > sc(24):
                c.d.text((rx + sc(6), ry + sc(4)), trunc(c.d, str(r["key"]), font(9, "SemiBold"), rw - sc(10)), font=font(9, "SemiBold"), fill=rgb("#0A0F24"))
                c.d.text((rx + sc(6), ry + sc(18)), MP.fmt_value(v.vals[0], r[v.vals[0]]), font=font(8), fill=rgb("#0A0F24"))

    # --- bubble map
    def scatter(self, c: Canvas, v: Vis, ctx) -> None:
        df = self.table(ctx, v.cat, [v.x_m, v.y_m, v.size_m]).dropna()
        lon0, lon1, lat0, lat1 = v.opts["x_min"], v.opts["x_max"], v.opts["y_min"], v.opts["y_max"]
        x0, y0, x1, y1 = box_of(v)
        smax = df[v.size_m].max()
        rmax = sc(22)
        for _, r in df.sort_values(v.size_m, ascending=False).iterrows():
            px = x0 + (r[v.x_m] - lon0) / (lon1 - lon0) * (x1 - x0)
            py = y0 + (lat1 - r[v.y_m]) / (lat1 - lat0) * (y1 - y0)
            rr = max(sc(3), rmax * math.sqrt(r[v.size_m] / smax))
            c.overlay(lambda d, px=px, py=py, rr=rr: d.ellipse((px - rr, py - rr, px + rr, py + rr), fill=rgb(T.GOLD, 150), outline=rgb(T.GOLD_LIGHT, 230), width=max(1, int(S))))

    # --- table
    def tablevis(self, c: Canvas, v: Vis, ctx) -> None:
        top = draw_panel(c, v)
        x0, y0, x1, y1 = box_of(v)
        cols = v.cols
        measures = [cc[2] for cc in cols if cc[0] == "m"]
        cat_cols = [cc for cc in cols if cc[0] == "c"]
        if len(cat_cols) == 1:
            df = self.table(ctx, (cat_cols[0][1], cat_cols[0][2]), measures)
            if v.sort and v.sort[0] == "m":
                df = df.sort_values(v.sort[2], ascending=v.sort[3] == "Ascending", na_position="last")
            rows = [[r["key"]] + [r[m] for m in measures] for _, r in df.iterrows()]
            order = [0] + list(range(1, 1 + len(measures)))
            hdr = [cat_cols[0][3]] + [cc[3] for cc in cols if cc[0] == "m"]
            names = [cat_cols[0][2]] + measures
            widths = [cat_cols[0][4]] + [cc[4] for cc in cols if cc[0] == "m"]
        else:                                                   # detail table (explorer): plain rows of the flat frame
            F = ctx[0].sort_values("Posted Date", ascending=False)
            rows = [[r[cc[2]] for cc in cols] for _, r in F.head(60).iterrows()]
            hdr = [cc[3] for cc in cols]
            names = [cc[2] for cc in cols]
            widths = [cc[4] for cc in cols]
        total_w = sum(widths)
        avail = (x1 - x0) - sc(24)
        k = min(1.0, avail / sc(total_w))
        rh = sc(20 if v.opts.get("row_padding", 2) < 3 else 21)
        hy = top
        c.rrect((x0 + sc(10), hy, x1 - sc(10), hy + rh), sc(4), fill=rgb(T.PANEL2))
        xx = x0 + sc(16)
        for h_, w_ in zip(hdr, widths):
            c.d.text((xx, hy + rh / 2), trunc(c.d, h_, font(9, "SemiBold"), sc(w_) * k - sc(6)), font=font(9, "SemiBold"), fill=rgb(T.GOLD), anchor="lm")
            xx += sc(w_) * k
        y = hy + rh
        i = 0
        while y + rh <= y1 - sc(8) and i < len(rows):
            if i % 2 == 1:
                c.d.rectangle((x0 + sc(10), y, x1 - sc(10), y + rh), fill=rgb("#0D1330", 200))
            xx = x0 + sc(16)
            for val, nm, w_ in zip(rows[i], names, widths):
                s = MP.fmt_value(nm, val) if nm in MP.FMT else ("" if MP.isnan(val) else (val.strftime("%d %b %Y") if isinstance(val, pd.Timestamp) else str(val)))
                c.d.text((xx, y + rh / 2), trunc(c.d, s, font(9), sc(w_) * k - sc(6)), font=font(9), fill=rgb(T.TEXT), anchor="lm")
                xx += sc(w_) * k
            y += rh
            i += 1

    # --- matrix (heat map)
    def matrix(self, c: Canvas, v: Vis, ctx) -> None:
        top = draw_panel(c, v)
        x0, y0, x1, y1 = box_of(v)
        F = ctx[0]
        F = F[F["Seniority"] != "Unspecified"]
        pivot = F.pivot_table(index=v.cat[1], columns=v.series[1], values="Job ID", aggfunc="count", fill_value=0)
        cols = [k for k in ORDERS["Seniority"] if k in pivot.columns]
        pivot = pivot[cols].loc[pivot.sum(axis=1).sort_values(ascending=False).index]
        rowh = min(sc(20), (y1 - top - sc(30)) / (len(pivot) + 1))
        lw = sc(140)
        cw = (x1 - x0 - lw - sc(24)) / len(cols)
        vmax = pivot.values.max() or 1
        yy = top
        for j, cn in enumerate(cols):
            c.d.text((x0 + sc(12) + lw + cw * (j + 0.5), yy + rowh / 2), cn, font=font(9, "SemiBold"), fill=rgb(T.GOLD), anchor="mm")
        yy += rowh
        lo, hi = rgb(T.PANEL), rgb(T.HEAT_MAX)
        for rn, r in pivot.iterrows():
            c.d.text((x0 + sc(12), yy + rowh / 2), trunc(c.d, str(rn), font(9), lw - sc(6)), font=font(9), fill=rgb(T.TEXT), anchor="lm")
            for j, cn in enumerate(cols):
                t = r[cn] / vmax
                colr = tuple(int(lo[k] + (hi[k] - lo[k]) * t) for k in range(3)) + (255,)
                c.d.rectangle((x0 + sc(12) + lw + cw * j, yy + 1, x0 + sc(12) + lw + cw * (j + 1) - 1, yy + rowh - 1), fill=colr)
                c.d.text((x0 + sc(12) + lw + cw * (j + 0.5), yy + rowh / 2), f"{int(r[cn])}" if r[cn] else "", font=font(8), fill=rgb(T.TEXT), anchor="mm")
            yy += rowh


def squarify(values: list[float], x: float, y: float, w: float, h: float):
    """Squarified treemap layout -> list of (x, y, w, h)."""
    tot = sum(values)
    areas = [v / tot * w * h for v in values]
    rects: list[tuple[float, float, float, float]] = []
    i = 0
    while i < len(areas):
        short = min(w, h)
        row = [areas[i]]
        j = i + 1

        def worst(r):
            s = sum(r)
            return max(max(short * short * a / (s * s), s * s / (short * short * a)) for a in r)
        while j < len(areas) and worst(row + [areas[j]]) <= worst(row):
            row.append(areas[j])
            j += 1
        s = sum(row)
        if w >= h:                                   # lay the row as a column on the left
            cw = s / h
            yy = y
            for a in row:
                rects.append((x, yy, cw, a / cw))
                yy += a / cw
            x, w = x + cw, w - cw
        else:
            rh = s / w
            xx = x
            for a in row:
                rects.append((xx, y, a / rh, rh))
                xx += a / rh
            y, h = y + rh, h - rh
        i = j
    return rects


def render_page(page: P.Page, rd: Renderer) -> Image.Image:
    bg = Image.open(ASSETS / page.bg).convert("RGBA").resize((int(P.W * S), int(P.H * S)), Image.LANCZOS)
    c = Canvas(bg)
    seg = "Tech & Data" if page.key == "tech" else None
    ctx = rd.ev.root(seg)
    for v in page.visuals[1:] if page.visuals[0].name == "bg" else page.visuals:
        k = v.kind
        if k == "card":
            rd.card(c, v, ctx)
        elif k == "text":
            rd.text(c, v, ctx)
        elif k == "image":
            rd.image(c, v, ctx)
        elif k == "nav":
            rd.nav(c, v, ctx, page)
        elif k == "slicer":
            rd.slicer(c, v, ctx)
        elif k == "bar":
            rd.bar(c, v, ctx)
        elif k in ("column", "stackedcolumn"):
            rd.column(c, v, ctx)
        elif k in ("line", "area", "combo"):
            rd.timeseries(c, v, ctx)
        elif k == "donut":
            rd.donut(c, v, ctx)
        elif k == "treemap":
            rd.treemap(c, v, ctx)
        elif k == "scatter":
            rd.scatter(c, v, ctx)
        elif k == "table":
            rd.tablevis(c, v, ctx)
        elif k == "matrix":
            rd.matrix(c, v, ctx)
    return c.img.convert("RGB")


def main(gold: Path, out: Path, only: list[str]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    ev = MP.Ev(Model(gold))
    rd = Renderer(ev)
    for pg in P.build_pages():
        if only and pg.key not in only:
            continue
        im = render_page(pg, rd)
        f = out / f"{P.TABS.index((pg.key, pg.title)) + 1:02d}_{pg.key}.png"
        im.save(f)
        print("wrote", f)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:])
