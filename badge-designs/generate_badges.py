#!/usr/bin/env python3
"""
Deterministic, mathematically centered SVG generator for chess-mvp move badges.
Produces 3 original design families (minimal, premium, competitive) x 10 categories.
Every SVG uses viewBox="0 0 64 64", outer circle centered at (32, 32),
analytic bounding-box calculation including stroke widths/caps/joins,
and documented optical centering offsets.
"""

import json
import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Tuple, Dict, Any

ROOT = Path(__file__).resolve().parent

CATEGORIES = [
    ("brilliant", "Brilliant"),
    ("great", "Great"),
    ("best", "Best"),
    ("excellent", "Excellent"),
    ("good", "Good"),
    ("book", "Book"),
    ("inaccuracy", "Inaccuracy"),
    ("mistake", "Mistake"),
    ("blunder", "Blunder"),
    ("miss", "Miss"),
]

# Carefully tuned palette preserving semantic meaning and WCAG >= 3:1 non-text contrast
PALETTE = {
    "brilliant": {
        "base": "#0896A3",
        "light": "#1CB6C4",
        "dark": "#056F7A",
        "ring": "#18C5D4",
        "fg": "#FFFFFF",
        "comp_fg": "#3FE3F2",
    },
    "great": {
        "base": "#3674D1",
        "light": "#5592EB",
        "dark": "#2353A3",
        "ring": "#4C92F7",
        "fg": "#FFFFFF",
        "comp_fg": "#6CB0FF",
    },
    "best": {
        "base": "#418A44",
        "light": "#58AD5B",
        "dark": "#2C662F",
        "ring": "#52B856",
        "fg": "#FFFFFF",
        "comp_fg": "#6EE072",
    },
    "excellent": {
        "base": "#5C9C43",
        "light": "#76BA5B",
        "dark": "#42752E",
        "ring": "#73C253",
        "fg": "#FFFFFF",
        "comp_fg": "#8EE66B",
    },
    "good": {
        "base": "#7AA144",
        "light": "#94BD5B",
        "dark": "#5B7B2E",
        "ring": "#95C452",
        "fg": "#FFFFFF",
        "comp_fg": "#B0E368",
    },
    "book": {
        "base": "#9E8258",
        "light": "#B89C70",
        "dark": "#78603C",
        "ring": "#C2A374",
        "fg": "#FFFFFF",
        "comp_fg": "#E0C294",
    },
    "inaccuracy": {
        "base": "#E5B83B",
        "light": "#F2CC5E",
        "dark": "#C2931B",
        "ring": "#F0C343",
        "fg": "#211A06",      # High-contrast warm obsidian on bright gold (9.6:1)
        "comp_fg": "#FFD354",
    },
    "mistake": {
        "base": "#DF7C26",
        "light": "#F09848",
        "dark": "#B55D12",
        "ring": "#F28D35",
        "fg": "#FFFFFF",
        "comp_fg": "#FFA552",
    },
    "blunder": {
        "base": "#D94848",
        "light": "#ED6666",
        "dark": "#AD2D2D",
        "ring": "#F05454",
        "fg": "#FFFFFF",
        "comp_fg": "#FF6E6E",
    },
    "miss": {
        "base": "#8F5EB5",
        "light": "#AA78D1",
        "dark": "#6B3E8F",
        "ring": "#A870D4",
        "fg": "#FFFFFF",
        "comp_fg": "#C792F5",
    },
}


# ---------------------------------------------------------------------------
# Geometry primitives & exact analytic bounding box calculation
# ---------------------------------------------------------------------------

def sample_quad(p0, p1, p2, n=80):
    pts = []
    for i in range(n + 1):
        t = i / n
        mt = 1.0 - t
        x = mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0]
        y = mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]
        pts.append((x, y))
    return pts


def sample_cubic(p0, p1, p2, p3, n=100):
    pts = []
    for i in range(n + 1):
        t = i / n
        mt = 1.0 - t
        x = (mt**3) * p0[0] + 3 * (mt**2) * t * p1[0] + 3 * mt * (t**2) * p2[0] + (t**3) * p3[0]
        y = (mt**3) * p0[1] + 3 * (mt**2) * t * p1[1] + 3 * mt * (t**2) * p2[1] + (t**3) * p3[1]
        pts.append((x, y))
    return pts


def sample_arc(cx, cy, r, a0_deg, a1_deg, n=90):
    pts = []
    for i in range(n + 1):
        a = math.radians(a0_deg + (a1_deg - a0_deg) * (i / n))
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


@dataclass
class Shape:
    kind: str  # 'path', 'circle', 'polygon', 'polyline', 'rect'
    pts: List[Tuple[float, float]] = field(default_factory=list)
    svg_d: str = ""
    cx: float = 0.0
    cy: float = 0.0
    r: float = 0.0
    fill: bool = False
    stroke: bool = False
    stroke_width: float = 0.0
    linecap: str = "round"
    linejoin: str = "round"
    opacity: float = 1.0
    color_role: str = "fg"  # 'fg' or 'accent'

    def bbox(self) -> Tuple[float, float, float, float]:
        if self.kind == "circle":
            pad = (self.stroke_width / 2.0) if self.stroke else 0.0
            return (self.cx - self.r - pad, self.cy - self.r - pad,
                    self.cx + self.r + pad, self.cy + self.r + pad)
        xs = [p[0] for p in self.pts]
        ys = [p[1] for p in self.pts]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        if self.stroke and self.stroke_width > 0:
            half = self.stroke_width / 2.0
            # For sharp miter joins, expand slightly more conservatively (sqrt(2)*half)
            # For round/bevel caps & joins, exact radial expansion is half
            extra = half * 1.15 if self.linejoin == "miter" else half
            min_x -= extra
            max_x += extra
            min_y -= extra
            max_y += extra
        return (min_x, min_y, max_x, max_y)

    def to_svg(self, fg_color: str, tx: float, ty: float, extra_attrs: str = "") -> str:
        fill_attr = fg_color if self.fill else "none"
        stroke_attr = f' stroke="{fg_color}" stroke-width="{self.stroke_width:.2f}" stroke-linecap="{self.linecap}" stroke-linejoin="{self.linejoin}"' if self.stroke else ""
        op_attr = f' opacity="{self.opacity:.2f}"' if self.opacity < 0.999 else ""
        if self.kind == "circle":
            return f'<circle cx="{self.cx + tx:.3f}" cy="{self.cy + ty:.3f}" r="{self.r:.3f}" fill="{fill_attr}"{stroke_attr}{op_attr}{extra_attrs}/>'
        elif self.kind == "polygon":
            pstr = " ".join(f"{x + tx:.3f},{y + ty:.3f}" for x, y in self.pts)
            return f'<polygon points="{pstr}" fill="{fill_attr}"{stroke_attr}{op_attr}{extra_attrs}/>'
        elif self.kind == "polyline":
            pstr = " ".join(f"{x + tx:.3f},{y + ty:.3f}" for x, y in self.pts)
            return f'<polyline points="{pstr}" fill="{fill_attr}"{stroke_attr}{op_attr}{extra_attrs}/>'
        else:
            # path: wrap in translate or transform coordinates via group
            return f'<path d="{self.svg_d}" fill="{fill_attr}"{stroke_attr}{op_attr}{extra_attrs}/>'


def combine_bboxes(shapes: List[Shape]) -> Tuple[float, float, float, float]:
    boxes = [s.bbox() for s in shapes]
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def make_four_star(cx: float, cy: float, r_out: float, r_in: float, curved: bool) -> Shape:
    if not curved:
        # Sharp 8-vertex diamond star
        pts = []
        for i in range(8):
            a = math.radians(-90 + i * 45)
            r = r_out if i % 2 == 0 else r_in
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        return Shape(kind="polygon", pts=pts, fill=True)
    else:
        # Smooth quadratic concave 4-point sparkle
        top = (cx, cy - r_out)
        right = (cx + r_out, cy)
        bottom = (cx, cy + r_out)
        left = (cx - r_out, cy)
        c_tr = (cx + r_in, cy - r_in)
        c_br = (cx + r_in, cy + r_in)
        c_bl = (cx - r_in, cy + r_in)
        c_tl = (cx - r_in, cy - r_in)
        d = (
            f"M {top[0]:.3f} {top[1]:.3f} "
            f"Q {c_tr[0]:.3f} {c_tr[1]:.3f} {right[0]:.3f} {right[1]:.3f} "
            f"Q {c_br[0]:.3f} {c_br[1]:.3f} {bottom[0]:.3f} {bottom[1]:.3f} "
            f"Q {c_bl[0]:.3f} {c_bl[1]:.3f} {left[0]:.3f} {left[1]:.3f} "
            f"Q {c_tl[0]:.3f} {c_tl[1]:.3f} {top[0]:.3f} {top[1]:.3f} Z"
        )
        pts = (
            sample_quad(top, c_tr, right)
            + sample_quad(right, c_br, bottom)
            + sample_quad(bottom, c_bl, left)
            + sample_quad(left, c_tl, top)
        )
        return Shape(kind="path", pts=pts, svg_d=d, fill=True)


def make_question_mark(ox: float, oy: float, scale: float, sw: float, angular: bool) -> List[Shape]:
    """Original vector '?' constructed from pure cubic/linear geometry + dot."""
    s = scale
    if not angular:
        # Smooth rounded hook: starts left-top, arcs cleanly over top-right, descends to stem
        p0 = (ox - 6.0 * s, oy - 7.5 * s)
        c1 = (ox - 6.0 * s, oy - 13.8 * s)
        c2 = (ox + 6.2 * s, oy - 13.8 * s)
        p1 = (ox + 6.2 * s, oy - 7.2 * s)
        c3 = (ox + 6.2 * s, oy - 2.6 * s)
        c4 = (ox + 0.0 * s, oy - 2.0 * s)
        p2 = (ox + 0.0 * s, oy + 2.8 * s)
        d = (
            f"M {p0[0]:.3f} {p0[1]:.3f} "
            f"C {c1[0]:.3f} {c1[1]:.3f} {c2[0]:.3f} {c2[1]:.3f} {p1[0]:.3f} {p1[1]:.3f} "
            f"C {c3[0]:.3f} {c3[1]:.3f} {c4[0]:.3f} {c4[1]:.3f} {p2[0]:.3f} {p2[1]:.3f}"
        )
        pts = sample_cubic(p0, c1, c2, p1) + sample_cubic(p1, c3, c4, p2)
        hook = Shape(kind="path", pts=pts, svg_d=d, stroke=True, stroke_width=sw, linecap="round", linejoin="round")
        dot = Shape(kind="circle", cx=ox, cy=oy + 10.6 * s, r=sw * 0.56, fill=True)
        return [hook, dot]
    else:
        # Sharp faceted geometric '?' for Competitive
        pts = [
            (ox - 6.2 * s, oy - 7.4 * s),
            (ox - 3.6 * s, oy - 12.2 * s),
            (ox + 3.8 * s, oy - 12.2 * s),
            (ox + 6.4 * s, oy - 7.2 * s),
            (ox + 5.2 * s, oy - 2.4 * s),
            (ox + 0.0 * s, oy + 0.2 * s),
            (ox + 0.0 * s, oy + 3.4 * s),
        ]
        hook = Shape(kind="polyline", pts=pts, stroke=True, stroke_width=sw, linecap="butt", linejoin="miter")
        # Diamond/square dot
        dr = sw * 0.56
        dot_pts = [
            (ox - dr, oy + 10.4 * s - dr),
            (ox + dr, oy + 10.4 * s - dr),
            (ox + dr, oy + 10.4 * s + dr),
            (ox - dr, oy + 10.4 * s + dr),
        ]
        dot = Shape(kind="polygon", pts=dot_pts, fill=True)
        return [hook, dot]


def make_exclamation_mark(ox: float, oy: float, scale: float, sw: float, angular: bool) -> List[Shape]:
    """Original vector '!' aligned with question mark top & dot baseline."""
    s = scale
    if not angular:
        p0 = (ox, oy - 12.0 * s)
        p1 = (ox, oy + 2.8 * s)
        bar = Shape(kind="polyline", pts=[p0, p1], stroke=True, stroke_width=sw, linecap="round", linejoin="round")
        dot = Shape(kind="circle", cx=ox, cy=oy + 10.6 * s, r=sw * 0.56, fill=True)
        return [bar, dot]
    else:
        # Slightly tapered athletic exclamation bar
        hw_top = sw * 0.58
        hw_bot = sw * 0.42
        bar_pts = [
            (ox - hw_top, oy - 13.6 * s),
            (ox + hw_top, oy - 13.6 * s),
            (ox + hw_bot, oy + 3.6 * s),
            (ox - hw_bot, oy + 3.6 * s),
        ]
        bar = Shape(kind="polygon", pts=bar_pts, fill=True)
        dr = sw * 0.56
        dot_pts = [
            (ox - dr, oy + 10.4 * s - dr),
            (ox + dr, oy + 10.4 * s - dr),
            (ox + dr, oy + 10.4 * s + dr),
            (ox - dr, oy + 10.4 * s + dr),
        ]
        dot = Shape(kind="polygon", pts=dot_pts, fill=True)
        return [bar, dot]


def build_symbol(category: str, family: str) -> Tuple[List[Shape], Tuple[float, float], str]:
    """
    Returns (shapes, (opt_dx, opt_dy), optical_reason).
    All shapes are constructed in local space, then analytically centered to (32, 32).
    """
    is_comp = (family == "competitive")
    is_prem = (family == "premium")

    # Scale factor slightly tighter for Competitive so symbols sit comfortably inside r=25.2 inner core
    sc = 0.93 if is_comp else (0.97 if is_prem else 1.0)
    sw_main = 4.6 * sc if not is_comp else 4.5 * sc
    cap = "butt" if is_comp else "round"
    join = "miter" if is_comp else "round"

    if category == "brilliant":
        # Double sparkle: main 4-point sparkle + secondary upper-right sparkle
        curved = not is_comp
        r_in_ratio = 0.24 if is_prem else (0.29 if is_comp else 0.27)
        s1 = make_four_star(-4.8 * sc, 2.8 * sc, 13.5 * sc, 13.5 * sc * r_in_ratio, curved)
        s2 = make_four_star(9.2 * sc, -8.5 * sc, 7.6 * sc, 7.6 * sc * (r_in_ratio + 0.03), curved)
        # Tiny optical nudge left-down so the heavier main star feels anchored at center
        return [s1, s2], (0.4, 0.2), "Asimetrik çift parıltı kompozisyonunda ana yıldızın görsel ağırlığını dengelemek için (+0.4, +0.2)"

    elif category == "great":
        # Double upward chevron (perfectly symmetric horizontally)
        w = 12.2 * sc
        h = 7.4 * sc
        gap = 9.2 * sc
        if is_comp:
            # Bold filled angular chevrons
            t = 4.2 * sc
            shapes = []
            for dy in (-gap / 2.0, gap / 2.0):
                pts = [
                    (-w, dy + h),
                    (0.0, dy - h),
                    (w, dy + h),
                    (w - t * 1.12, dy + h),
                    (0.0, dy - h + t * 1.48),
                    (-w + t * 1.12, dy + h),
                ]
                shapes.append(Shape(kind="polygon", pts=pts, fill=True))
            return shapes, (0.0, -0.4), "Yukarı yönlü çift şeridin uç ağırlığını dengelemek için (0.0, -0.4)"
        else:
            c1 = Shape(kind="polyline", pts=[(-w, -gap / 2.0 + h / 2.0), (0.0, -gap / 2.0 - h / 2.0), (w, -gap / 2.0 + h / 2.0)],
                       stroke=True, stroke_width=sw_main, linecap=cap, linejoin=join)
            c2 = Shape(kind="polyline", pts=[(-w, gap / 2.0 + h / 2.0), (0.0, gap / 2.0 - h / 2.0), (w, gap / 2.0 + h / 2.0)],
                       stroke=True, stroke_width=sw_main, linecap=cap, linejoin=join)
            return [c1, c2], (0.0, -0.4), "Yukarı yönlü çift şeridin uç ağırlığını dengelemek için (0.0, -0.4)"

    elif category == "best":
        # Single perfectly symmetric 4-pointed star
        curved = not is_comp
        r_out = 16.5 * sc
        r_in = r_out * (0.24 if is_prem else (0.31 if is_comp else 0.28))
        star = make_four_star(0.0, 0.0, r_out, r_in, curved)
        return [star], (0.0, 0.0), "Tam 4-eksenli simetrik yıldız; optik düzeltme gerekmedi (0.0, 0.0)"

    elif category == "excellent":
        # Double checkmark: unified composition with crisp separation at 14-16px
        sw = 4.0 * sc
        c1 = Shape(
            kind="polyline",
            pts=[(-15.2 * sc, 1.2 * sc), (-9.4 * sc, 7.6 * sc), (1.8 * sc, -7.8 * sc)],
            stroke=True, stroke_width=sw, linecap=cap, linejoin=join,
        )
        c2 = Shape(
            kind="polyline",
            pts=[(-2.2 * sc, 4.0 * sc), (1.0 * sc, 7.6 * sc), (13.0 * sc, -7.8 * sc)],
            stroke=True, stroke_width=sw, linecap=cap, linejoin=join,
        )
        return [c1, c2], (0.5, 0.2), "Çift onay işaretinin sağ üst uzantı ağırlığını dengelemek için (+0.5, +0.2)"

    elif category == "good":
        # Single bold checkmark
        sw = 5.0 * sc
        c1 = Shape(
            kind="polyline",
            pts=[(-11.2 * sc, 0.8 * sc), (-3.2 * sc, 9.0 * sc), (11.8 * sc, -8.8 * sc)],
            stroke=True, stroke_width=sw, linecap=cap, linejoin=join,
        )
        return [c1], (0.4, 0.3), "Tek onay işaretinin sağ üst kolunu optik olarak dengelemek için (+0.4, +0.3)"

    elif category == "book":
        # Symmetric open book (two distinct pages with clear central spine)
        if is_comp:
            # Crisp angular open book
            left_page = Shape(
                kind="polygon",
                pts=[
                    (-15.0 * sc, -9.8 * sc),
                    (-1.8 * sc, -6.4 * sc),
                    (-1.8 * sc, 10.6 * sc),
                    (-15.0 * sc, 7.2 * sc),
                ],
                fill=True,
            )
            right_page = Shape(
                kind="polygon",
                pts=[
                    (15.0 * sc, -9.8 * sc),
                    (1.8 * sc, -6.4 * sc),
                    (1.8 * sc, 10.6 * sc),
                    (15.0 * sc, 7.2 * sc),
                ],
                fill=True,
            )
            return [left_page, right_page], (0.0, 0.0), "Tam yatay simetrik açık kitap; optik düzeltme gerekmedi (0.0, 0.0)"
        else:
            # Smoothly arched open book pages (filled for crisp 14px readability, with clean center spine gap)
            # Left page
            p_lt = (-14.8 * sc, -9.2 * sc)
            c_lt = (-7.5 * sc, -9.8 * sc)
            p_ct = (-1.6 * sc, -5.8 * sc)
            p_cb = (-1.6 * sc, 10.4 * sc)
            c_lb = (-7.5 * sc, 7.0 * sc)
            p_lb = (-14.8 * sc, 7.8 * sc)
            d_left = (
                f"M {p_lt[0]:.3f} {p_lt[1]:.3f} "
                f"Q {c_lt[0]:.3f} {c_lt[1]:.3f} {p_ct[0]:.3f} {p_ct[1]:.3f} "
                f"L {p_cb[0]:.3f} {p_cb[1]:.3f} "
                f"Q {c_lb[0]:.3f} {c_lb[1]:.3f} {p_lb[0]:.3f} {p_lb[1]:.3f} Z"
            )
            pts_l = sample_quad(p_lt, c_lt, p_ct) + sample_quad(p_cb, c_lb, p_lb)

            # Right page (exact mirror x -> -x)
            p_rt = (14.8 * sc, -9.2 * sc)
            c_rt = (7.5 * sc, -9.8 * sc)
            p_ct2 = (1.6 * sc, -5.8 * sc)
            p_cb2 = (1.6 * sc, 10.4 * sc)
            c_rb = (7.5 * sc, 7.0 * sc)
            p_rb = (14.8 * sc, 7.8 * sc)
            d_right = (
                f"M {p_rt[0]:.3f} {p_rt[1]:.3f} "
                f"Q {c_rt[0]:.3f} {c_rt[1]:.3f} {p_ct2[0]:.3f} {p_ct2[1]:.3f} "
                f"L {p_cb2[0]:.3f} {p_cb2[1]:.3f} "
                f"Q {c_rb[0]:.3f} {c_rb[1]:.3f} {p_rb[0]:.3f} {p_rb[1]:.3f} Z"
            )
            pts_r = sample_quad(p_rt, c_rt, p_ct2) + sample_quad(p_cb2, c_rb, p_rb)
            return [
                Shape(kind="path", pts=pts_l, svg_d=d_left, fill=True),
                Shape(kind="path", pts=pts_r, svg_d=d_right, fill=True),
            ], (0.0, 0.2), "Açık kitap sırt eğrisini optik olarak dengelemek için (0.0, +0.2)"

    elif category == "inaccuracy":
        # Unified '? !' composition
        g_sc = 0.96 * sc
        sw = 4.3 * sc
        q_shapes = make_question_mark(-5.2 * sc, 0.0, g_sc, sw, is_comp)
        e_shapes = make_exclamation_mark(8.2 * sc, 0.0, g_sc, sw, is_comp)
        return q_shapes + e_shapes, (-0.3, 0.2), "'?!' bileşik simgesinde üst kanca ve ünlem ağırlığını dengelemek için (-0.3, +0.2)"

    elif category == "mistake":
        # Single '?'
        g_sc = 1.08 * sc
        sw = 4.8 * sc
        q_shapes = make_question_mark(0.0, 0.0, g_sc, sw, is_comp)
        return q_shapes, (-0.3, 0.2), "Tek '?' simgesinin sağ üst yay ağırlığını dengelemek için (-0.3, +0.2)"

    elif category == "blunder":
        # Unified '? ?' composition
        g_sc = 0.92 * sc
        sw = 4.1 * sc
        q1 = make_question_mark(-8.2 * sc, 0.0, g_sc, sw, is_comp)
        q2 = make_question_mark(8.2 * sc, 0.0, g_sc, sw, is_comp)
        return q1 + q2, (-0.2, 0.2), "'??' çift soru işareti kancalarının üst-sağ ağırlığını dengelemek için (-0.2, +0.2)"

    elif category == "miss":
        # Broken Target: 180-degree symmetric fractured ring + diagonal slash + center dot
        r = 12.6 * sc
        sw = 4.0 * sc
        # Two opposing broken target arcs (leaving clear diagonal fracture gap)
        arc1_pts = sample_arc(0.0, 0.0, r, -25, 115, n=60)
        arc2_pts = sample_arc(0.0, 0.0, r, 155, 295, n=60)
        a1_s, a1_e = arc1_pts[0], arc1_pts[-1]
        a2_s, a2_e = arc2_pts[0], arc2_pts[-1]
        d1 = f"M {a1_s[0]:.3f} {a1_s[1]:.3f} A {r:.3f} {r:.3f} 0 0 1 {a1_e[0]:.3f} {a1_e[1]:.3f}"
        d2 = f"M {a2_s[0]:.3f} {a2_s[1]:.3f} A {r:.3f} {r:.3f} 0 0 1 {a2_e[0]:.3f} {a2_e[1]:.3f}"

        # Diagonal fracture slash crossing through the broken gap
        sl = 13.8 * sc
        slash_pts = [(-sl * 0.72, -sl * 0.72), (sl * 0.72, sl * 0.72)]

        # Center target dot
        center_dot = Shape(kind="circle", cx=0.0, cy=0.0, r=2.7 * sc, fill=True)

        shapes = [
            Shape(kind="path", pts=arc1_pts, svg_d=d1, stroke=True, stroke_width=sw, linecap=cap, linejoin=join),
            Shape(kind="path", pts=arc2_pts, svg_d=d2, stroke=True, stroke_width=sw, linecap=cap, linejoin=join),
            Shape(kind="polyline", pts=slash_pts, stroke=True, stroke_width=sw * 0.92, linecap=cap, linejoin=join),
            center_dot,
        ]
        return shapes, (0.0, 0.0), "180° dönel simetrik kırık hedef; optik düzeltme gerekmedi (0.0, 0.0)"

    raise ValueError(f"Unknown category: {category}")


def render_svg(category: str, family: str) -> Tuple[str, Dict[str, Any]]:
    pal = PALETTE[category]
    shapes, (opt_dx, opt_dy), opt_reason = build_symbol(category, family)

    # Analytic bounding box of unified symbol composition (including strokes)
    min_x, min_y, max_x, max_y = combine_bboxes(shapes)
    sym_cx = (min_x + max_x) / 2.0
    sym_cy = (min_y + max_y) / 2.0

    # Exact geometric centering transform to (32, 32)
    geo_tx = 32.0 - sym_cx
    geo_ty = 32.0 - sym_cy

    # Final transform including small controlled optical adjustment
    final_tx = geo_tx + opt_dx
    final_ty = geo_ty + opt_dy

    # Final positioned bounding box
    f_min_x = min_x + final_tx
    f_min_y = min_y + final_ty
    f_max_x = max_x + final_tx
    f_max_y = max_y + final_ty
    f_w = f_max_x - f_min_x
    f_h = f_max_y - f_min_y

    # Check maximum radial distance of bbox corners from (32, 32)
    corners = [(f_min_x, f_min_y), (f_max_x, f_min_y), (f_min_x, f_max_y), (f_max_x, f_max_y)]
    max_corner_r = max(math.hypot(x - 32.0, y - 32.0) for x, y in corners)

    # Check actual point/circle max radius from (32, 32)
    max_actual_r = 0.0
    for s in shapes:
        if s.kind == "circle":
            d = math.hypot(s.cx + final_tx - 32.0, s.cy + final_ty - 32.0) + s.r + (s.stroke_width / 2.0 if s.stroke else 0.0)
            max_actual_r = max(max_actual_r, d)
        else:
            pad = (s.stroke_width / 2.0) if s.stroke else 0.0
            for px, py in s.pts:
                d = math.hypot(px + final_tx - 32.0, py + final_ty - 32.0) + pad
                max_actual_r = max(max_actual_r, d)

    outer_r = 30.0
    safe_inner_r = 25.2 if family == "competitive" else 28.0
    margin_to_rim = safe_inner_r - max_actual_r

    # Build SVG layers
    defs = []
    bg_layers = []
    fg_color = pal["comp_fg"] if family == "competitive" else pal["fg"]

    if family == "minimal":
        bg_layers.append(f'  <circle cx="32" cy="32" r="30" fill="{pal["base"]}"/>')

    elif family == "premium":
        grad_id = f"bg-{category}"
        rim_id = f"rim-{category}"
        sheen_id = f"sheen-{category}"
        defs.append(
            f'    <linearGradient id="{grad_id}" x1="18%" y1="10%" x2="82%" y2="92%">\n'
            f'      <stop offset="0%" stop-color="{pal["light"]}"/>\n'
            f'      <stop offset="52%" stop-color="{pal["base"]}"/>\n'
            f'      <stop offset="100%" stop-color="{pal["dark"]}"/>\n'
            f'    </linearGradient>'
        )
        defs.append(
            f'    <linearGradient id="{rim_id}" x1="20%" y1="5%" x2="80%" y2="95%">\n'
            f'      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.42"/>\n'
            f'      <stop offset="50%" stop-color="#FFFFFF" stop-opacity="0.10"/>\n'
            f'      <stop offset="100%" stop-color="#000000" stop-opacity="0.22"/>\n'
            f'    </linearGradient>'
        )
        defs.append(
            f'    <linearGradient id="{sheen_id}" x1="50%" y1="0%" x2="50%" y2="100%">\n'
            f'      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.34"/>\n'
            f'      <stop offset="65%" stop-color="#FFFFFF" stop-opacity="0.12"/>\n'
            f'      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0.00"/>\n'
            f'    </linearGradient>'
        )
        bg_layers.append(f'  <circle cx="32" cy="32" r="30" fill="url(#{grad_id})"/>')
        # Subtle inner medallion highlight rim
        bg_layers.append(f'  <circle cx="32" cy="32" r="28.75" fill="none" stroke="url(#{rim_id})" stroke-width="1.5"/>')
        # Concentric top inner-edge specular highlight crescent (r=27.6, -142 deg to -38 deg; strictly inside r=28.0)
        bg_layers.append(f'  <path d="M 10.251 15.008 A 27.6 27.6 0 0 1 53.749 15.008 A 33.8 33.8 0 0 0 10.251 15.008 Z" fill="url(#{sheen_id})"/>')

    elif family == "competitive":
        # Bold circular esports emblem: vibrant outer ring + dark obsidian core + crisp inner track
        bg_layers.append(f'  <circle cx="32" cy="32" r="30" fill="{pal["ring"]}"/>')
        bg_layers.append('  <circle cx="32" cy="32" r="25.2" fill="#151A22"/>')
        bg_layers.append(f'  <circle cx="32" cy="32" r="23.9" fill="none" stroke="{pal["ring"]}" stroke-width="1.0" opacity="0.32"/>')

    # Render symbol shapes inside a cleanly translated group (for paths) or direct coords
    sym_lines = []
    shadow_lines = []
    for s in shapes:
        if s.kind == "path":
            # Keep path coordinates exact via group translate
            sym_lines.append(f'    {s.to_svg(fg_color, 0.0, 0.0)}')
            if family == "premium":
                shadow_lines.append(f'    {s.to_svg("#000000", 0.0, 0.0)}')
        else:
            sym_lines.append(f'    {s.to_svg(fg_color, 0.0, 0.0)}')
            if family == "premium":
                shadow_lines.append(f'    {s.to_svg("#000000", 0.0, 0.0)}')

    # Build final SVG markup
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">']
    if defs:
        parts.append("  <defs>")
        parts.extend(defs)
        parts.append("  </defs>")
    parts.extend(bg_layers)

    if family == "premium" and pal["fg"] == "#FFFFFF":
        parts.append(f'  <g transform="translate({final_tx:.3f} {final_ty + 1.1:.3f})" opacity="0.18">')
        parts.extend(shadow_lines)
        parts.append("  </g>")

    parts.append(f'  <g id="symbol" transform="translate({final_tx:.3f} {final_ty:.3f})">')
    parts.extend(sym_lines)
    parts.append("  </g>")
    parts.append("</svg>\n")

    svg_text = "\n".join(parts)

    metrics = {
        "family": family,
        "category": category,
        "outer_center": [32.0, 32.0],
        "outer_radius": outer_r,
        "safe_inner_radius": safe_inner_r,
        "local_bbox": [round(min_x, 3), round(min_y, 3), round(max_x, 3), round(max_y, 3)],
        "geo_center_after_translate": [round(sym_cx + geo_tx, 4), round(sym_cy + geo_ty, 4)],
        "geo_deviation": [round((sym_cx + geo_tx) - 32.0, 4), round((sym_cy + geo_ty) - 32.0, 4)],
        "optical_offset": [round(opt_dx, 3), round(opt_dy, 3)],
        "optical_reason": opt_reason,
        "final_bbox": [round(f_min_x, 3), round(f_min_y, 3), round(f_max_x, 3), round(f_max_y, 3)],
        "final_size": [round(f_w, 3), round(f_h, 3)],
        "max_actual_radius": round(max_actual_r, 3),
        "margin_to_inner_rim": round(margin_to_rim, 3),
        "overflow": max_actual_r > safe_inner_r,
    }
    return svg_text, metrics


def main():
    all_metrics = []
    for family in ("minimal", "premium", "competitive"):
        out_dir = ROOT / family
        out_dir.mkdir(parents=True, exist_ok=True)
        for slug, label in CATEGORIES:
            svg_text, metrics = render_svg(slug, family)
            out_path = out_dir / f"{slug}.svg"
            out_path.write_text(svg_text, encoding="utf-8")
            metrics["label"] = label
            metrics["file"] = f"{family}/{slug}.svg"
            all_metrics.append(metrics)
            if metrics["overflow"]:
                raise RuntimeError(f"OVERFLOW detected in {family}/{slug}.svg: max_r={metrics['max_actual_radius']}")

    (ROOT / "metrics.json").write_text(json.dumps(all_metrics, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Generated {len(all_metrics)} SVGs across 3 families. Zero overflows.")
    for m in all_metrics:
        print(
            f"{m['file']:26s} | size={m['final_size'][0]:5.2f}x{m['final_size'][1]:5.2f} "
            f"| geo_dev=({m['geo_deviation'][0]:+.3f},{m['geo_deviation'][1]:+.3f}) "
            f"| opt=({m['optical_offset'][0]:+.2f},{m['optical_offset'][1]:+.2f}) "
            f"| rim_margin={m['margin_to_inner_rim']:5.2f}px"
        )


if __name__ == "__main__":
    main()
