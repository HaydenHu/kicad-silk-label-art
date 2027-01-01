"""Pure geometry helpers for editable silkscreen label decoration.

Coordinates are in millimetres using KiCad's board convention (X right, Y down).
Positive rotation angles are counter-clockwise on screen, matching
``kipy.geometry.Vector2.rotate`` (KiCad's EDA_ANGLE convention).

This module intentionally has no wxPython / kipy imports so the geometry and
auto-placement logic can be unit-tested outside KiCad.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

Pt = tuple[float, float]  # (x_mm, y_mm)

# Both rendering modes now share the SAME cap set so the GUI type list is
# consistent.  The former knockout-only "banner" (外扩梯形) has been removed;
# the outline-only notch (燕尾) and chamfer (斜切角) are now available in both.
COMMON_CAPS = {
    "flat": "平头（无端帽）",
    "triangle": "三角箭头",
    "pointed": "长三角 / 尖头",
    "semicircle": "半圆 / 圆头",
    "hexpoint": "六角尖头",
    "notch": "燕尾凹口（内凹）",
    "chamfer": "斜切角",
}

KNOCKOUT_CAPS = dict(COMMON_CAPS)
OUTLINE_CAPS = dict(COMMON_CAPS)
ALL_CAPS = dict(COMMON_CAPS)

# Direction glyphs appended to cap names in the GUI dropdown only.  These are
# visual hints that echo the actual cap geometry; they never affect rendering.
#   flat (平头): a bracket opening inward  -> left "[", right "]"
#   notch (燕尾): an inward V whose tip points into the label
#                 -> left ">" (tip right), right "<" (tip left)
CAP_GLYPH = {
    "flat": ("[", "]"),
    "notch": (">", "<"),
}


def cap_display_names(caps: dict, side: str, lang: str = "zh") -> list[str]:
    """Return dropdown labels for ``caps`` with the direction glyph for ``side``.

    The returned list keeps the same key order as ``caps`` so callers can map a
    selection index straight back to ``list(caps.keys())[index]``.  ``side`` is
    ``"left"`` or ``"right"``; any other value is treated as right.  ``lang``
    selects the display language (``"zh"`` default, ``"en"`` for English).
    """
    idx = 0 if side == "left" else 1
    try:
        from i18n import cap_names
        names = cap_names(lang)
    except ImportError:
        names = {}
    out: list[str] = []
    for key, label in caps.items():
        glyph = CAP_GLYPH.get(key)
        text = names.get(key, label)
        out.append(f"{text} {glyph[idx]}" if glyph else text)
    return out

# Inward-cut caps carve into the box instead of extending outward.  In knockout
# mode the editable text box must be inset on that side or its silk fill would
# cover the cut-out.
INWARD_CAPS = frozenset(("notch", "chamfer"))

LAYER_AUTO = "auto"
LAYER_FRONT = "F.SilkS"
LAYER_BACK = "B.SilkS"
LAYER_BOTH = "both"  # explicit: place a label on F.SilkS and B.SilkS

DIR_AUTO = "auto"
DIR_TOP = "top"
DIR_BOTTOM = "bottom"
DIR_LEFT = "left"
DIR_RIGHT = "right"

# Extra text rotation applied on top of the placement-direction rotation.
# 180 deg visually turns the label upside-down (a common "mirror" request when
# a connector header is flipped between the top/bottom or left/right sides).
TEXT_ANGLES = (0.0, 90.0, 180.0, 270.0)


def _inward_sign(side: str) -> float:
    return 1.0 if side == "left" else -1.0


def _outward_sign(side: str) -> float:
    return -1.0 if side == "left" else 1.0


def _cap_depth(style: str, height: float, depth_ratio: float,
               cap_length: float = 0.0) -> float:
    """Horizontal reach of one end cap, in mm.

    When ``cap_length > 0`` it is the absolute reach of a *triangle* cap and
    every other style scales from it.  This makes "shorten both ends" an
    intuitive, height-independent setting.  When ``cap_length <= 0`` the old
    proportional behaviour (``depth_ratio`` x label height) is preserved.
    """
    if float(cap_length) > 0:
        base = float(cap_length)
        chamfer_cap = base * 0.35
    else:
        r = max(0.05, float(depth_ratio))
        base = height * r
        chamfer_cap = height * min(0.35, r * 0.7)
    return {
        "triangle": base,
        "pointed": base * 2.0,
        "hexpoint": base * 1.6,
        "banner": base * 0.9,
        "notch": base * 0.9,
        "chamfer": chamfer_cap,
        "semicircle": base,  # used only when cap_length > 0; see cap_anchors
    }.get(style, 0.0)


def cap_reach_mm(style: str, height: float, depth_ratio: float,
                 cap_length: float = 0.0) -> float:
    """Public helper: horizontal reach of one cap style, in millimetres."""
    return _cap_depth(style, height, depth_ratio, cap_length)


def cap_anchors(
    x_edge: float,
    y_top: float,
    y_bottom: float,
    style: str,
    side: str,
    depth_ratio: float = 0.5,
    segments: int = 20,
    overlap: float = 0.03,
    cap_length: float = 0.0,
) -> tuple[Pt, Pt, list[Pt]]:
    """Return ``(top_anchor, bottom_anchor, points_top_to_bottom)`` for one end cap.

    ``side`` is ``"left"`` or ``"right"``.  ``points`` starts at the top anchor
    and ends at the bottom anchor, tracing the cap's outer perimeter.  Every
    additive cap starts and ends *exactly* at the box corner
    ``(x_edge, y_top)`` / ``(x_edge, y_bottom)`` so it joins the knockout
    rectangle seamlessly; ``overlap`` only extends two collinear points into
    the box interior to avoid hairline rendering seams, never creating a step.
    """
    if style not in ALL_CAPS:
        raise ValueError(f"Unknown cap style: {style!r}")
    if side not in ("left", "right"):
        raise ValueError(f"Unknown side: {side!r}")

    h = float(y_bottom) - float(y_top)
    if h <= 0:
        raise ValueError("Cap height must be positive")

    cy = (float(y_top) + float(y_bottom)) / 2.0
    sign_out = _outward_sign(side)
    sign_in = -sign_out
    x_edge = float(x_edge)
    d = _cap_depth(style, h, depth_ratio, cap_length)

    if style == "flat":
        pts = [(x_edge, float(y_top)), (x_edge, float(y_bottom))]
        return pts[0], pts[-1], pts

    if style in ("triangle", "pointed"):
        pts = [(x_edge, float(y_top)), (x_edge + sign_out * d, cy),
               (x_edge, float(y_bottom))]
    elif style == "semicircle":
        # Elliptical half-arc: horizontal reach is the configurable cap length,
        # vertical extent always spans the full box height.  When cap_length is
        # not set, fall back to the legacy circular arc (reach == h/2).
        rx = d if float(cap_length) > 0 else h / 2.0
        ry = h / 2.0
        steps = max(6, int(segments))
        pts = [(x_edge, float(y_top))]
        for i in range(1, steps):
            theta = -math.pi / 2.0 + math.pi * i / steps
            px = x_edge + sign_out * rx * math.cos(theta)
            py = cy + ry * math.sin(theta)
            pts.append((px, py))
        pts.append((x_edge, float(y_bottom)))
    elif style == "hexpoint":
        x_shoulder = x_edge + sign_out * d * 0.38
        x_tip = x_edge + sign_out * d
        pts = [(x_edge, float(y_top)), (x_shoulder, float(y_top)),
               (x_tip, cy), (x_shoulder, float(y_bottom)), (x_edge, float(y_bottom))]
    elif style == "banner":
        # Flared ribbon end: shares the box corners, then widens outward.
        flare = h * 0.28
        x_outer = x_edge + sign_out * d
        pts = [(x_edge, float(y_top)),
               (x_outer, float(y_top) - flare),
               (x_outer, float(y_bottom) + flare),
               (x_edge, float(y_bottom))]
    elif style == "notch":
        pts = [(x_edge, float(y_top)), (x_edge + sign_in * d, cy),
               (x_edge, float(y_bottom))]
    elif style == "chamfer":
        c = d
        pts = [(x_edge + sign_in * c, float(y_top)),
               (x_edge, float(y_top) + c),
               (x_edge, float(y_bottom) - c),
               (x_edge + sign_in * c, float(y_bottom))]
    else:  # pragma: no cover
        raise ValueError(f"Unhandled cap style: {style!r}")

    # Extend collinear top/bottom edges inward into the box so overlapping ink
    # hides anti-aliasing seams without shifting the visible outer join.
    extra = max(0.0, float(overlap))
    if (extra > 0 and abs(pts[0][0] - x_edge) < 1e-9
            and abs(pts[-1][0] - x_edge) < 1e-9):
        x_in = x_edge + sign_in * extra
        pts = [(x_in, float(y_top))] + pts + [(x_in, float(y_bottom))]
    return pts[0], pts[-1], pts


def rotate_pt(pt: Pt, angle_deg: float, center: Pt) -> Pt:
    """Rotate ``pt`` around ``center`` by ``angle_deg`` (KiCad screen convention)."""
    angle_deg = float(angle_deg) % 360.0
    px, py = pt[0] - center[0], pt[1] - center[1]
    if angle_deg == 0.0:
        rx, ry = px, py
    elif angle_deg == 90.0:
        rx, ry = py, -px
    elif angle_deg == 180.0:
        rx, ry = -px, -py
    elif angle_deg == 270.0:
        rx, ry = -py, px
    else:
        rad = math.radians(angle_deg)
        s, c = math.sin(rad), math.cos(rad)
        rx, ry = py * s + px * c, py * c - px * s
    return (rx + center[0], ry + center[1])


@dataclass
class LabelStyle:
    """User-configurable style shared by both plugin workflows."""

    mode: str = "knockout"  # "knockout" | "outline"
    cap_left: str = "triangle"
    cap_right: str = "triangle"
    depth_ratio: float = 0.5
    # Absolute end-cap reach in mm for a triangle cap (0 = use depth_ratio).
    # Other styles scale from it.  Defaults to a shorter reach than the old
    # 0.5 x height so both ends look tighter out of the box.
    cap_length: float = 0.5
    segments: int = 20
    overlap: float = 0.03
    text_height: float = 1.0
    stroke_width: float = 0.15
    margin_x: float = 0.30
    margin_y: float = 0.18
    border_width: float = 0.12
    # Auto placement options
    direction: str = DIR_AUTO
    offset: float = 0.55
    label_gap: float = 0.30
    layer_mode: str = LAYER_AUTO
    rotate_with_row: bool = False
    # Extra rotation (degrees) added to the placement direction.  Use 180 to
    # flip labels when switching a connector between opposite sides.
    text_angle: float = 0.0
    empty_net: str = "skip"  # "skip" | "pad_number" | "NC"
    use_group: bool = True
    sample_text: str = "GPIO_12"

    def validate(self) -> None:
        if self.mode not in ("knockout", "outline"):
            raise ValueError(f"Unsupported rendering mode: {self.mode}")
        allowed = KNOCKOUT_CAPS if self.mode == "knockout" else OUTLINE_CAPS
        for name, cap in (("左端帽", self.cap_left), ("右端帽", self.cap_right)):
            if cap not in allowed:
                raise ValueError(f"{name}「{cap}」不支持当前渲染模式")
        for name, val in (("文本高度", self.text_height), ("端帽比例", self.depth_ratio),
                          ("内边距X", self.margin_x), ("偏移", self.offset)):
            if val <= 0:
                raise ValueError(f"{name}必须大于 0")
        if self.cap_length < 0:
            raise ValueError("端帽长度不能为负（0 表示按深度比例计算）")
        if self.direction not in (DIR_AUTO, DIR_TOP, DIR_BOTTOM, DIR_LEFT, DIR_RIGHT):
            raise ValueError(f"未知方向: {self.direction}")
        if self.text_angle not in TEXT_ANGLES:
            raise ValueError(f"文本旋转角度必须是 0/90/180/270 之一: {self.text_angle}")


@dataclass
class LabelBox:
    """An unrotated label rectangle in millimetres."""

    cx: float
    cy: float
    width: float
    height: float
    text: str
    angle: float = 0.0
    layer: str = LAYER_FRONT
    mirrored: bool = False

    @property
    def x0(self) -> float:
        return self.cx - self.width / 2.0

    @property
    def x1(self) -> float:
        return self.cx + self.width / 2.0

    @property
    def y0(self) -> float:
        return self.cy - self.height / 2.0

    @property
    def y1(self) -> float:
        return self.cy + self.height / 2.0

    @property
    def center(self) -> Pt:
        return (self.cx, self.cy)

    def world_corners(self) -> tuple[Pt, Pt, Pt, Pt]:
        """Return rotated ``(TL, TR, BR, BL)`` corners."""
        local = [(self.x0, self.y0), (self.x1, self.y0),
                 (self.x1, self.y1), (self.x0, self.y1)]
        return tuple(rotate_pt(p, self.angle, self.center) for p in local)


def knockout_cap_polygons(box: LabelBox, style: LabelStyle) -> list[list[Pt]]:
    """Return world-coordinate filled cap polygons for a knockout text box."""
    style.validate()
    if style.mode != "knockout":
        raise ValueError("knockout_cap_polygons requires knockout mode")
    result: list[list[Pt]] = []
    for side, cap in (("left", style.cap_left), ("right", style.cap_right)):
        if cap == "flat":
            continue
        _, _, pts = cap_anchors(
            box.x0 if side == "left" else box.x1,
            box.y0, box.y1, cap, side,
            depth_ratio=style.depth_ratio,
            segments=style.segments,
            overlap=style.overlap,
            cap_length=style.cap_length,
        )
        result.append([rotate_pt(p, box.angle, box.center) for p in pts])
    return result


def _cap_outer_points(x_edge: float, y_top: float, y_bottom: float,
                      cap: str, side: str, style: LabelStyle) -> list[Pt]:
    """Cap perimeter between the two box corners, without inward overlap points.

    Request ``overlap=0`` so no collinear overlap vertices are generated; the
    unified frame starts/ends exactly at the painted box corners.  Using
    ``pts[1:-1]`` here would drop real vertices for caps whose endpoints are
    not on ``x_edge`` (e.g. chamfer/bevel), which is why we build without
    overlap instead of trimming.
    """
    if cap == "flat":
        return [(x_edge, y_top), (x_edge, y_bottom)]
    _, _, pts = cap_anchors(
        x_edge, y_top, y_bottom, cap, side,
        depth_ratio=style.depth_ratio, segments=style.segments,
        overlap=0.0, cap_length=style.cap_length,
    )
    return pts


def _clean_closed(points: list[Pt]) -> list[Pt]:
    """Drop consecutive duplicates and the repeated closing vertex."""
    cleaned: list[Pt] = []
    for p in points:
        if (not cleaned or abs(p[0] - cleaned[-1][0]) > 1e-9
                or abs(p[1] - cleaned[-1][1]) > 1e-9):
            cleaned.append(p)
    if (len(cleaned) > 1
            and abs(cleaned[0][0] - cleaned[-1][0]) < 1e-9
            and abs(cleaned[0][1] - cleaned[-1][1]) < 1e-9):
        cleaned.pop()
    return cleaned


def knockout_text_rect(box: LabelBox, style: LabelStyle) -> tuple[float, float, float, float]:
    """Return ``(x0, y0, x1, y1)`` for the editable knockout text box.

    Inward caps (notch/chamfer) cut into the box.  The native knockout box
    fills its whole rectangle, so it must be inset past the cut on that side;
    otherwise its silk fill would cover the notch/bevel and hide it.
    """
    style.validate()
    tx0, ty0, tx1, ty1 = box.x0, box.y0, box.x1, box.y1
    max_inset = max(0.0, box.width / 2.0 - 0.6)
    if style.cap_left in INWARD_CAPS:
        d = cap_reach_mm(style.cap_left, box.height,
                         style.depth_ratio, style.cap_length)
        tx0 += min(d, max_inset)
    if style.cap_right in INWARD_CAPS:
        d = cap_reach_mm(style.cap_right, box.height,
                         style.depth_ratio, style.cap_length)
        tx1 -= min(d, max_inset)
    return (tx0, ty0, tx1, ty1)


def knockout_frame(box: LabelBox, style: LabelStyle) -> tuple[list[Pt], list[Pt]] | None:
    """Return ``(outline, hole)`` for ONE filled frame around the label.

    The single closed outline runs: left cap top->bottom, straight along the
    bottom edge at ``y1``, right cap bottom->top, straight back along the top
    edge at ``y0``.  The borders are inward/flush with the caps, never outside
    them.  The hole leaves the middle of the label empty (board background),
    so editable silk text placed on top stays visible.

    Returns ``None`` when no decoration is needed (both caps flat, or not in
    knockout mode).
    """
    style.validate()
    if style.mode != "knockout":
        return None
    if style.cap_left == "flat" and style.cap_right == "flat":
        return None

    left = _cap_outer_points(box.x0, box.y0, box.y1,
                             style.cap_left, "left", style)
    right = _cap_outer_points(box.x1, box.y0, box.y1,
                              style.cap_right, "right", style)

    # Clockwise on screen: left cap top->bottom, bottom edge, right cap
    # bottom->top, then straight back along the top edge to the left cap's
    # start.  Do NOT insert the raw box corners here: caps such as chamfer
    # cut the corners off, so a box corner lies OUTSIDE the cap and produces
    # a stray thin triangle (a visible line) at the top-left/bottom-left.
    # The cap endpoints already sit on the box edges, so joining left->right
    # directly gives a clean sealed outline for every cap type.
    outline = list(left)
    outline.extend(reversed(right))
    outline.append(left[0])
    outline = _clean_closed(outline)

    # Inner hole: leave the middle empty while keeping a solid border band
    # along the top/bottom (and a thin overlap inside the cap roots).  Its
    # ends follow the inset text box so inward caps (notch/chamfer) stay
    # visible instead of being covered by the knockout text box's silk fill.
    tx0, ty0, tx1, ty1 = knockout_text_rect(box, style)
    band = min(max(0.08, style.border_width + 0.02),
               max(0.06, style.margin_y * 0.8))
    hole = [
        (tx0 + band, ty0 + band),
        (tx1 - band, ty0 + band),
        (tx1 - band, ty1 - band),
        (tx0 + band, ty1 - band),
    ]
    center = box.center
    return ([rotate_pt(p, box.angle, center) for p in outline],
            [rotate_pt(p, box.angle, center) for p in hole])


def outline_perimeter(box: LabelBox, style: LabelStyle) -> list[Pt]:
    """Return the closed world-coordinate perimeter for outline mode."""
    style.validate()
    if style.mode != "outline":
        raise ValueError("outline_perimeter requires outline mode")
    _, _, left_pts = cap_anchors(
        box.x0, box.y0, box.y1, style.cap_left, "left",
        depth_ratio=style.depth_ratio, segments=style.segments, overlap=0.0,
        cap_length=style.cap_length,
    )
    _, _, right_pts = cap_anchors(
        box.x1, box.y0, box.y1, style.cap_right, "right",
        depth_ratio=style.depth_ratio, segments=style.segments, overlap=0.0,
        cap_length=style.cap_length,
    )
    # Trace clockwise on screen: left cap top->bottom, bottom edge, right cap
    # bottom->top, top edge back to the start.
    perimeter = list(left_pts)
    perimeter.extend(reversed(right_pts))
    perimeter.append(left_pts[0])
    # Remove consecutive duplicates (flat caps / shared corners).
    cleaned: list[Pt] = []
    for p in perimeter:
        if not cleaned or abs(p[0] - cleaned[-1][0]) > 1e-9 or abs(p[1] - cleaned[-1][1]) > 1e-9:
            cleaned.append(p)
    if len(cleaned) > 1 and math.hypot(cleaned[0][0] - cleaned[-1][0],
                                       cleaned[0][1] - cleaned[-1][1]) < 1e-9:
        cleaned.pop()
    return [rotate_pt(p, box.angle, box.center) for p in cleaned]


def measure_label_size(
    text: str,
    extents_fn: Callable[[str], tuple[float, float]],
    style: LabelStyle,
) -> tuple[float, float]:
    """Measure text via KiCad's stroke font and add configured padding."""
    tw, th = extents_fn(text or " ")
    return (
        max(1.0, tw + 2.0 * style.margin_x),
        max(0.7, th + 2.0 * style.margin_y),
    )


@dataclass
class PadInfo:
    """Minimal pad description needed for auto placement."""

    x: float
    y: float
    net: str
    number: str = ""
    bbox: tuple[float, float, float, float] | None = None  # (x0, y0, x1, y1) mm
    back_copper: bool = False
    dual_sided: bool = False  # pad has copper on both F.Cu and B.Cu
    footprint_bbox: tuple[float, float, float, float] | None = None
    board_bbox: tuple[float, float, float, float] | None = None


@dataclass
class PlacementResult:
    labels: list[LabelBox] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    direction_used: str = ""
    created: int = 0


def _bbox_center(bbox: tuple[float, float, float, float]) -> Pt:
    return ((bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0)


def _choose_direction(pads: Sequence[PadInfo], axis: str, requested: str) -> str:
    if requested != DIR_AUTO:
        return requested
    if not pads:
        return DIR_TOP if axis == "horizontal" else DIR_RIGHT

    row_x = sum(p.x for p in pads) / len(pads)
    row_y = sum(p.y for p in pads) / len(pads)

    # Prefer pointing away from the parent footprint body (outside of the connector).
    fp_centers = [_bbox_center(p.footprint_bbox) for p in pads if p.footprint_bbox]
    if fp_centers:
        fcx = sum(c[0] for c in fp_centers) / len(fp_centers)
        fcy = sum(c[1] for c in fp_centers) / len(fp_centers)
        if axis == "horizontal":
            return DIR_BOTTOM if row_y >= fcy else DIR_TOP
        return DIR_RIGHT if row_x >= fcx else DIR_LEFT

    # Fallback: point toward the closest board edge.
    bb_list = [p.board_bbox for p in pads if p.board_bbox]
    if bb_list:
        bx0 = min(b[0] for b in bb_list)
        by0 = min(b[1] for b in bb_list)
        bx1 = max(b[2] for b in bb_list)
        by1 = max(b[3] for b in bb_list)
        if axis == "horizontal":
            return DIR_BOTTOM if abs(row_y - by1) <= abs(row_y - by0) else DIR_TOP
        return DIR_RIGHT if abs(row_x - bx1) <= abs(row_x - bx0) else DIR_LEFT

    return DIR_BOTTOM if axis == "horizontal" else DIR_RIGHT


def _resolve_overlaps(labels: list[LabelBox], axis: str, min_gap: float) -> None:
    """Push label boxes apart along the row axis while keeping them centered.

    Labels on different silkscreen layers may overlap freely (they are never
    visible at the same time), so separation is applied independently per
    layer.  This keeps the F.SilkS / B.SilkS pair of a dual-sided label aligned
    at the exact same coordinates.
    """
    if len(labels) < 2:
        return
    by_layer: dict[str, list[LabelBox]] = {}
    for lb in labels:
        by_layer.setdefault(lb.layer, []).append(lb)
    if len(by_layer) <= 1:
        group = labels
        _resolve_overlaps_1layer(group, axis, min_gap)
        return
    for group in by_layer.values():
        _resolve_overlaps_1layer(group, axis, min_gap)


def _resolve_overlaps_1layer(labels: list[LabelBox], axis: str, min_gap: float) -> None:
    if len(labels) < 2:
        return
    if axis == "horizontal":
        labels.sort(key=lambda lb: lb.cx)
        original_mid = (labels[0].cx - labels[0].width / 2 +
                        labels[-1].cx + labels[-1].width / 2) / 2.0
        cursor = -1e18
        for lb in labels:
            left = lb.cx - lb.width / 2
            if left < cursor + min_gap:
                lb.cx += (cursor + min_gap) - left
            cursor = lb.cx + lb.width / 2
        new_mid = (labels[0].cx - labels[0].width / 2 +
                   labels[-1].cx + labels[-1].width / 2) / 2.0
        shift = original_mid - new_mid
        for lb in labels:
            lb.cx += shift
    else:
        labels.sort(key=lambda lb: lb.cy)
        original_mid = (labels[0].cy - labels[0].height / 2 +
                        labels[-1].cy + labels[-1].height / 2) / 2.0
        cursor = -1e18
        for lb in labels:
            top = lb.cy - lb.height / 2
            if top < cursor + min_gap:
                lb.cy += (cursor + min_gap) - top
            cursor = lb.cy + lb.height / 2
        new_mid = (labels[0].cy - labels[0].height / 2 +
                   labels[-1].cy + labels[-1].height / 2) / 2.0
        shift = original_mid - new_mid
        for lb in labels:
            lb.cy += shift


def plan_pad_labels(
    pads: Iterable[PadInfo],
    extents_fn: Callable[[str], tuple[float, float]],
    style: LabelStyle,
) -> PlacementResult:
    """Compute non-overlapping silkscreen label boxes for the selected pads."""
    style.validate()
    result = PlacementResult()
    active: list[PadInfo] = []
    for pad in pads:
        net = (pad.net or "").strip()
        if not net:
            if style.empty_net == "pad_number" and pad.number:
                net = pad.number
            elif style.empty_net == "NC":
                net = "NC"
            else:
                result.skipped.append("未连接网络" + (f" (焊盘 {pad.number})" if pad.number else ""))
                continue
        active.append(PadInfo(
            x=pad.x, y=pad.y, net=net, number=pad.number, bbox=pad.bbox,
            back_copper=pad.back_copper, dual_sided=pad.dual_sided,
            footprint_bbox=pad.footprint_bbox, board_bbox=pad.board_bbox,
        ))
    if not active:
        return result

    xs = [p.x for p in active]
    ys = [p.y for p in active]
    axis = "horizontal" if (max(xs) - min(xs)) >= (max(ys) - min(ys)) else "vertical"
    direction = _choose_direction(active, axis, style.direction)
    result.direction_used = direction
    rot90 = style.rotate_with_row and axis == "vertical" and direction in (DIR_LEFT, DIR_RIGHT)
    # Total rotation = direction-driven 90 deg + user requested extra angle.
    # 90/270 swap the label footprint (width <-> height) for placement.
    base_angle = 90.0 if rot90 else 0.0
    total_angle = (base_angle + float(style.text_angle)) % 360.0
    swapped = total_angle in (90.0, 270.0)

    for pad in active:
        w, h = measure_label_size(pad.net, extents_fn, style)
        pw, ph = (h, w) if swapped else (w, h)  # placed footprint (mm)
        if pad.bbox:
            bx0, by0, bx1, by1 = pad.bbox
        else:
            bx0, bx1 = pad.x - 0.5, pad.x + 0.5
            by0, by1 = pad.y - 0.5, pad.y + 0.5

        if direction == DIR_TOP:
            cx, cy = pad.x, by0 - style.offset - ph / 2.0
        elif direction == DIR_BOTTOM:
            cx, cy = pad.x, by1 + style.offset + ph / 2.0
        elif direction == DIR_LEFT:
            cx, cy = bx0 - style.offset - pw / 2.0, pad.y
        else:  # DIR_RIGHT
            cx, cy = bx1 + style.offset + pw / 2.0, pad.y

        layer = LAYER_BACK if (style.layer_mode == LAYER_AUTO and pad.back_copper) else style.layer_mode
        if layer == LAYER_AUTO:
            layer = LAYER_BACK if pad.back_copper else LAYER_FRONT

        def _make_label(lay: str) -> LabelBox:
            return LabelBox(
                cx=cx, cy=cy, width=w, height=h, text=pad.net,
                angle=total_angle,
                layer=lay,
                mirrored=(lay == LAYER_BACK),
            )

        # Place labels on BOTH silkscreen sides when the user explicitly asks
        # for it (layer_mode == "both"), or when auto-detected as a dual-sided
        # copper pad.  An explicit single-layer choice is respected as-is.
        if style.layer_mode == LAYER_BOTH or (
                pad.dual_sided and style.layer_mode == LAYER_AUTO):
            result.labels.append(_make_label(LAYER_FRONT))
            result.labels.append(_make_label(LAYER_BACK))
        else:
            result.labels.append(_make_label(layer))

    _resolve_overlaps(result.labels, axis, style.label_gap)
    return result
