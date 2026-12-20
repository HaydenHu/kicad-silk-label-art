"""wxPython GUI for the Silkscreen Label Art plugin (KiCad 11)."""

from __future__ import annotations

import json
import os
import traceback

import wx

from cap_geometry import (
    DIR_AUTO, DIR_BOTTOM, DIR_LEFT, DIR_RIGHT, DIR_TOP,
    KNOCKOUT_CAPS, LAYER_AUTO, LAYER_BACK, LAYER_BOTH, LAYER_FRONT, OUTLINE_CAPS,
    LabelBox, LabelStyle, cap_display_names, cap_reach_mm, knockout_frame,
    knockout_text_rect, outline_perimeter,
)
from silk_ipc import LabelController

PLUGIN_ID = "com.workbuddy.silk-label-art"
TITLE = "丝印标签美化助手 · Silk Label Art"
# Bump this whenever plugin logic changes.  It is shown in the log so you can
# confirm the dialog is running the on-disk version (not a stale cached one).
VERSION = "v2026-12-20k3-buttonsfill"

# Keep dropdown labels short: a Choice's minimum width follows its longest
# option, so verbose labels would force the narrow columns wider again.
MODE_CHOICES = [
    ("knockout", "反显填充"),
    ("outline", "线框轮廓"),
]
DIR_CHOICES = [
    (DIR_AUTO, "自动（外侧）"),
    (DIR_TOP, "上方"),
    (DIR_BOTTOM, "下方"),
    (DIR_LEFT, "左侧"),
    (DIR_RIGHT, "右侧"),
]
LAYER_CHOICES = [
    (LAYER_AUTO, "自动"),
    (LAYER_FRONT, "F.SilkS 正面"),
    (LAYER_BACK, "B.SilkS 背面"),
    (LAYER_BOTH, "两面都放"),
]
EMPTY_CHOICES = [
    ("skip", "跳过"),
    ("pad_number", "焊盘编号"),
    ("NC", "填 NC"),
]
ANGLE_CHOICES = [
    (0.0, "0°"),
    (90.0, "90°"),
    (180.0, "180° 翻转"),
    (270.0, "270°"),
]

# Uniform fixed width for ALL controls (dropdowns, spin fields, text) so the
# two columns stay compact and every field lines up the same length.
CTRL_W = 80


def _choice_index(choices, value):
    for i, (key, _) in enumerate(choices):
        if key == value:
            return i
    return 0


class PreviewCanvas(wx.Panel):
    """Paints a live approximation of the selected labels (silhouette + text)."""

    MAX_ROWS = 6

    ZOOM_MIN = 0.5
    ZOOM_MAX = 10.0
    ZOOM_STEP = 1.15

    def __init__(self, parent):
        super().__init__(parent, size=(-1, 180))
        self.style = LabelStyle()
        self.texts: list[str] = []
        self.source = "示例文字"
        self.zoom = 1.0
        # Pan offset in pixels, applied on top of the auto-centred layout.
        self.pan_x = 0.0
        self.pan_y = 0.0
        self._dragging = False
        self._drag_start = (0, 0)
        self._drag_pan = (0.0, 0.0)
        # Frame installs a callback to grow/shrink this canvas over the params.
        self.on_toggle_expand = None
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_MOUSEWHEEL, self._on_mousewheel)
        self.Bind(wx.EVT_LEFT_DOWN, self._on_left_down)
        self.Bind(wx.EVT_MOTION, self._on_motion)
        self.Bind(wx.EVT_LEFT_UP, self._on_left_up)
        self.Bind(wx.EVT_MIDDLE_DOWN, self._on_reset_view)
        self.Bind(wx.EVT_LEFT_DCLICK, self._on_double_click)

    def _on_mousewheel(self, event):
        """Zoom the preview with the wheel; stop it from scrolling the page."""
        rotation = event.GetWheelRotation()
        if rotation == 0:
            return
        factor = self.ZOOM_STEP if rotation > 0 else 1.0 / self.ZOOM_STEP
        # Honour multiple wheel notches in one event.
        lines = event.GetWheelDelta() or 120
        steps = max(1, int(abs(rotation) / lines))
        factor = factor ** steps
        self.zoom = min(self.ZOOM_MAX, max(self.ZOOM_MIN, self.zoom * factor))
        self.Refresh()
        # Do NOT Skip(): keep the wheel event from scrolling the parent page.

    def _on_left_down(self, event):
        """Begin a drag-pan; do not Skip so the page never scrolls."""
        self._dragging = True
        self._drag_start = (event.GetX(), event.GetY())
        self._drag_pan = (self.pan_x, self.pan_y)
        if not self.HasCapture():
            self.CaptureMouse()

    def _on_motion(self, event):
        if self._dragging and event.Dragging() and event.LeftIsDown():
            self.pan_x = self._drag_pan[0] + (event.GetX() - self._drag_start[0])
            self.pan_y = self._drag_pan[1] + (event.GetY() - self._drag_start[1])
            self.Refresh()

    def _on_left_up(self, event):
        if self._dragging:
            self._dragging = False
            if self.HasCapture():
                self.ReleaseMouse()

    def _on_double_click(self, event):
        """Double-click toggles the expanded preview over the parameter area."""
        if callable(self.on_toggle_expand):
            self.on_toggle_expand()

    def _on_reset_view(self, event):
        """Middle-click restores zoom and pan."""
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.Refresh()

    def set_data(self, style: LabelStyle, texts=None, source: str = "示例文字"):
        self.style = style
        self.texts = [str(t) for t in (texts or []) if str(t).strip()]
        self.source = source
        self.Refresh()

    def set_style(self, style: LabelStyle):
        self.set_data(style, self.texts, self.source)

    def _draw_label(self, dc, text: str, bw: float, bh: float,
                    cx: float, cy: float, scale: float, style: LabelStyle,
                    ink: wx.Colour, board_bg: wx.Colour, font_px: int):
        x0, x1 = cx - bw * scale / 2.0, cx + bw * scale / 2.0
        y0, y1 = cy - bh * scale / 2.0, cy + bh * scale / 2.0

        def to_px(pt):
            return (int(round(cx + pt[0] * scale)), int(round(cy + pt[1] * scale)))

        label = LabelBox(cx=0.0, cy=0.0, width=bw, height=bh, text=text)
        font = wx.Font(font_px, wx.FONTFAMILY_MODERN,
                       wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        dc.SetFont(font)
        tw_px, th_px = dc.GetTextExtent(text)

        if style.mode == "knockout":
            dc.SetPen(wx.Pen(ink, 1))
            dc.SetBrush(wx.Brush(ink))
            frame = knockout_frame(label, style)
            if frame is not None:
                outline, hole = frame
                dc.DrawPolygon([wx.Point(*to_px(p)) for p in outline])
            # Native knockout text box fills its (inset) rectangle with silk
            # ink, so the middle is ink and glyphs are cut out (board colour).
            # Inward caps inset the rect so their cut-out stays visible.
            tx0, ty0, tx1, ty1 = knockout_text_rect(label, style)
            dc.SetPen(wx.Pen(ink, 1))
            dc.SetBrush(wx.Brush(ink))
            r0 = to_px((tx0, ty0))
            r1 = to_px((tx1, ty1))
            dc.DrawRectangle(r0[0], r0[1], r1[0] - r0[0], r1[1] - r0[1])
            # Glyphs are the knock-out: draw them in the board background.
            dc.SetTextForeground(board_bg)
        else:
            poly = outline_perimeter(label, style)
            dc.SetPen(wx.Pen(ink, max(1, int(style.border_width * scale))))
            dc.SetBrush(wx.Brush(board_bg, wx.TRANSPARENT))
            dc.DrawPolygon([wx.Point(*to_px(p)) for p in poly])
            dc.SetTextForeground(ink)
        dc.DrawText(text, int(cx - tw_px / 2), int(cy - th_px / 2))

    def _on_paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        w, h = self.GetClientSize()
        board_bg = wx.Colour(18, 62, 44)
        ink = wx.Colour(238, 240, 228)
        dc.SetBackground(wx.Brush(board_bg))
        dc.Clear()

        style = self.style
        try:
            style.validate()
        except ValueError:
            return

        texts = [t for t in self.texts if t][:self.MAX_ROWS]
        overflow = max(0, len(self.texts) - len(texts))
        source = self.source
        if not texts:
            texts = [style.sample_text or "GPIO_12"]
            source = "示例文字"

        # Approximate KiCad stroke font extents: ~0.72 em per glyph, 1.45 em tall.
        items = []
        for text in texts:
            tw = max(1.0, len(text) * style.text_height * 0.72)
            th = style.text_height * 1.45
            bw = tw + 2 * style.margin_x
            bh = th + 2 * style.margin_y
            left_reach = cap_reach_mm(
                style.cap_left, bh, style.depth_ratio, style.cap_length)
            right_reach = cap_reach_mm(
                style.cap_right, bh, style.depth_ratio, style.cap_length)
            total_w = bw + left_reach + right_reach
            items.append((text, bw, bh, total_w))

        n = len(items)
        top, bottom = 26, 14
        # Base layout fills the canvas; zoom scales both the row spacing and
        # the per-label drawing scale so enlarged labels never overlap.
        row_h = max(24.0, (h - top - bottom) / n) * self.zoom
        max_bh = max(i[2] for i in items)
        max_total_w = max(i[3] for i in items)
        scale = min((w - 60) / max(1.0, max_total_w),
                    (max(24.0, (h - top - bottom) / n) - 6) / max(1.0, max_bh + 2),
                    14.0)
        scale = max(1.8, scale) * self.zoom
        font_px = min(max(7, int(style.text_height * scale)),
                      max(8, int(row_h * 0.85)))
        # Pan offset from drag moves the whole label group; zoom stays centred.
        cx = w / 2.0 + self.pan_x
        # Keep the current wheel-zoom row group vertically centred when it
        # fits, otherwise let it overflow from the top (user can zoom back).
        total_h = row_h * n
        avail_h = h - top - bottom
        start_y = top + (max(0.0, (avail_h - total_h) / 2.0) if total_h <= avail_h else 0.0)
        for idx, (text, bw, bh, _) in enumerate(items):
            cy = start_y + row_h * (idx + 0.5) + self.pan_y
            self._draw_label(dc, text, bw, bh, cx, cy, scale, style,
                             ink, board_bg, font_px)

        dc.SetTextForeground(wx.Colour(180, 210, 195))
        dc.SetFont(wx.Font(8, wx.FONTFAMILY_DEFAULT,
                           wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
        names = ", ".join(t[:16] for t in texts[:3])
        if len(texts) > 3:
            names += " …"
        zoom_txt = f" · 缩放 {int(self.zoom * 100)}%" if abs(self.zoom - 1.0) > 1e-6 else ""
        info = (f"预览来源：{source} · {names}   标签尺寸 ≈ {items[0][1]:.2f} × "
                f"{items[0][2]:.2f} mm{zoom_txt}")
        iw, _ = dc.GetTextExtent(info)
        dc.DrawText(info, max(4, int((w - iw) / 2)), 7)
        # Hint at the bottom-right when not already showing the overflow line.
        if not overflow:
            hint = "拖拽移动 · 滚轮缩放 · 双击放大 · 中键复位"
            hw, _ = dc.GetTextExtent(hint)
            dc.DrawText(hint, max(4, w - hw - 6), h - 13)
        if overflow:
            more = f"… 其余 {overflow} 个标签未绘制"
            mw, _ = dc.GetTextExtent(more)
            dc.DrawText(more, max(4, int((w - mw) / 2)), h - 13)


class SilkLabelFrame(wx.Frame):
    def __init__(self, controller: LabelController, settings: dict | None = None):
        super().__init__(None, title=TITLE, size=(760, 860))
        self.controller = controller
        self.settings = dict(settings or {})
        self.style = LabelStyle()
        self._load_style_from_settings()

        icon_path = self._find_icon()
        if icon_path and os.path.isfile(icon_path):
            self.SetIcons(wx.IconBundle(icon_path))

        self.SetSize((470, 820))
        self.SetMinSize((430, 640))
        panel = self
        outer = wx.BoxSizer(wx.VERTICAL)
        # Single scrolling page: selection status and the live preview span the
        # full width on top, with the two parameter groups side-by-side below.
        page = wx.ScrolledWindow(panel)
        page.SetScrollRate(0, 8)
        outer.Add(page, 1, wx.EXPAND | wx.ALL, 6)
        page_sizer = wx.BoxSizer(wx.VERTICAL)
        columns = wx.BoxSizer(wx.HORIZONTAL)
        left_col = wx.BoxSizer(wx.VERTICAL)
        right_col = wx.BoxSizer(wx.VERTICAL)

        root = page_sizer

        # --- Status bar ---
        status_box = wx.StaticBox(page, label="当前 PCB 选择状态")
        status_sizer = wx.StaticBoxSizer(status_box, wx.VERTICAL)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.status_text = wx.StaticText(status_box, label="正在读取选择…",
                                         style=wx.ST_ELLIPSIZE_END)
        # StaticText defaults its min width to the full label width, so a long
        # selection summary would stretch the row and push the refresh button
        # off-screen.  A 1px min width lets it ellipsize inside the free space.
        self.status_text.SetMinSize((1, -1))
        row.Add(self.status_text, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        btn_refresh = wx.Button(status_box, label="刷新选择")
        btn_refresh.Bind(wx.EVT_BUTTON, self._on_refresh)
        row.Add(btn_refresh, 0)
        status_sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        root.Add(status_sizer, 0, wx.EXPAND | wx.ALL, 6)

        # --- Live preview ---
        self.preview = PreviewCanvas(page)
        self.preview_item = root.Add(
            self.preview, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)
        self.preview.on_toggle_expand = self._toggle_preview_expand
        self.preview_expanded = False

        # --- Style options ---
        style_box = wx.StaticBox(page, label="标签样式（端帽与文字）")
        s = wx.StaticBoxSizer(style_box, wx.VERTICAL)
        grid = wx.FlexGridSizer(cols=2, vgap=4, hgap=8)
        grid.AddGrowableCol(1, 1)  # controls take the remaining width

        self.cb_mode = wx.Choice(style_box, choices=[label for _, label in MODE_CHOICES], size=(CTRL_W, -1))
        self.cb_mode.SetSelection(_choice_index(MODE_CHOICES, self.style.mode))
        self.cb_mode.Bind(wx.EVT_CHOICE, self._on_mode_changed)
        grid.Add(wx.StaticText(style_box, label="渲染模式"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.cb_mode, 0)

        self.cb_left = wx.Choice(style_box, size=(CTRL_W, -1))
        self.cb_right = wx.Choice(style_box, size=(CTRL_W, -1))
        self.cb_left.Bind(wx.EVT_CHOICE, self._on_style_changed)
        self.cb_right.Bind(wx.EVT_CHOICE, self._on_style_changed)
        grid.Add(wx.StaticText(style_box, label="左端帽"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.cb_left, 0)
        grid.Add(wx.StaticText(style_box, label="右端帽"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.cb_right, 0)
        self._populate_caps(preserve=True)

        self.sp_depth = self._spin_float(style_box, 0.2, 2.0, 0.05, self.style.depth_ratio)
        grid.Add(wx.StaticText(style_box, label="端帽深度比"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_depth, 0)

        self.sp_cap_length = self._spin_float(
            style_box, 0.0, 3.0, 0.05, self.style.cap_length)
        grid.Add(wx.StaticText(style_box, label="端帽长度"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_cap_length, 0)

        self.sp_segments = wx.SpinCtrl(style_box, min=6, max=48, initial=self.style.segments, size=(CTRL_W, -1))
        grid.Add(wx.StaticText(style_box, label="半圆分段数"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_segments, 0)

        self.sp_height = self._spin_float(style_box, 0.5, 3.0, 0.05, self.style.text_height)
        grid.Add(wx.StaticText(style_box, label="文字高度"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_height, 0)

        self.sp_stroke = self._spin_float(style_box, 0.05, 0.5, 0.01, self.style.stroke_width)
        grid.Add(wx.StaticText(style_box, label="文字线宽"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_stroke, 0)

        self.sp_margin_x = self._spin_float(style_box, 0.05, 1.5, 0.05, self.style.margin_x)
        grid.Add(wx.StaticText(style_box, label="水平内边距"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_margin_x, 0)

        self.sp_margin_y = self._spin_float(style_box, 0.05, 1.5, 0.05, self.style.margin_y)
        grid.Add(wx.StaticText(style_box, label="垂直内边距"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_margin_y, 0)

        self.sp_border = self._spin_float(style_box, 0.05, 0.5, 0.01, self.style.border_width)
        grid.Add(wx.StaticText(style_box, label="轮廓线宽"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_border, 0)

        self.txt_sample = wx.TextCtrl(style_box, value=self.style.sample_text, size=(CTRL_W, -1))
        grid.Add(wx.StaticText(style_box, label="示例文字"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.txt_sample, 0)

        s.Add(grid, 0, wx.EXPAND | wx.ALL, 8)
        left_col.Add(s, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        for ctrl in (self.sp_depth, self.sp_cap_length, self.sp_segments, self.sp_height,
                     self.sp_stroke, self.sp_margin_x, self.sp_margin_y, self.sp_border,
                     self.txt_sample):
            ctrl.Bind(wx.EVT_SPINCTRL, self._on_style_changed)
            ctrl.Bind(wx.EVT_SPINCTRLDOUBLE, self._on_style_changed)
            ctrl.Bind(wx.EVT_TEXT, self._on_style_changed)

        # --- Auto placement options (second tab) ---
        place_box = wx.StaticBox(page, label="多选焊盘自动生成网络标签")
        p = wx.StaticBoxSizer(place_box, wx.VERTICAL)
        pg = wx.FlexGridSizer(cols=2, vgap=4, hgap=8)
        pg.AddGrowableCol(1, 1)  # controls take the remaining width

        self.cb_dir = wx.Choice(place_box, choices=[label for _, label in DIR_CHOICES], size=(CTRL_W, -1))
        self.cb_dir.SetSelection(_choice_index(DIR_CHOICES, self.style.direction))
        pg.Add(wx.StaticText(place_box, label="放置方向"), 0, wx.ALIGN_CENTER_VERTICAL)
        pg.Add(self.cb_dir, 0)

        self.cb_angle = wx.Choice(place_box, choices=[label for _, label in ANGLE_CHOICES], size=(CTRL_W, -1))
        self.cb_angle.SetSelection(_choice_index(ANGLE_CHOICES, self.style.text_angle))
        pg.Add(wx.StaticText(place_box, label="文本旋转"), 0, wx.ALIGN_CENTER_VERTICAL)
        pg.Add(self.cb_angle, 0)

        self.sp_offset = self._spin_float(place_box, 0.1, 5.0, 0.05, self.style.offset)
        pg.Add(wx.StaticText(place_box, label="距焊盘边缘"), 0, wx.ALIGN_CENTER_VERTICAL)
        pg.Add(self.sp_offset, 0)

        self.sp_gap = self._spin_float(place_box, 0.0, 3.0, 0.05, self.style.label_gap)
        pg.Add(wx.StaticText(place_box, label="标签最小间距"), 0, wx.ALIGN_CENTER_VERTICAL)
        pg.Add(self.sp_gap, 0)

        self.cb_layer = wx.Choice(place_box, choices=[label for _, label in LAYER_CHOICES], size=(CTRL_W, -1))
        self.cb_layer.SetSelection(_choice_index(LAYER_CHOICES, self.style.layer_mode))
        pg.Add(wx.StaticText(place_box, label="丝印层"), 0, wx.ALIGN_CENTER_VERTICAL)
        pg.Add(self.cb_layer, 0)

        self.cb_empty = wx.Choice(place_box, choices=[label for _, label in EMPTY_CHOICES], size=(CTRL_W, -1))
        self.cb_empty.SetSelection(_choice_index(EMPTY_CHOICES, self.style.empty_net))
        pg.Add(wx.StaticText(place_box, label="无网络焊盘"), 0, wx.ALIGN_CENTER_VERTICAL)
        pg.Add(self.cb_empty, 0)

        # Checkboxes span a full row below the grid instead of occupying the
        # label column, otherwise their long captions force the right column
        # (and the whole dialog) wider than the compact layout allows.
        self.chk_rot = wx.CheckBox(place_box, label="纵向标签旋转90°")
        self.chk_rot.SetValue(self.style.rotate_with_row)

        self.chk_group = wx.CheckBox(place_box, label="文本与端帽编组")
        self.chk_group.SetValue(self.style.use_group)

        # Placement controls share the same change handler as the style
        # controls, otherwise editing them and clicking "generate" would still
        # use stale style values (e.g. the direction dropdown would do nothing).
        for ctrl in (self.cb_dir, self.cb_angle, self.cb_layer, self.cb_empty):
            ctrl.Bind(wx.EVT_CHOICE, self._on_style_changed)
        for ctrl in (self.sp_offset, self.sp_gap):
            ctrl.Bind(wx.EVT_SPINCTRL, self._on_style_changed)
            ctrl.Bind(wx.EVT_SPINCTRLDOUBLE, self._on_style_changed)
            ctrl.Bind(wx.EVT_TEXT, self._on_style_changed)
        for ctrl in (self.chk_rot, self.chk_group):
            ctrl.Bind(wx.EVT_CHECKBOX, self._on_style_changed)

        p.Add(pg, 0, wx.EXPAND | wx.ALL, 8)
        p.Add(self.chk_rot, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        p.Add(self.chk_group, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        right_col.Add(p, 0, wx.EXPAND | wx.ALL, 6)

        # --- Shared actions / log at the bottom ---
        actions = wx.BoxSizer(wx.HORIZONTAL)
        btn_decorate = wx.Button(panel, label="美化文本框", size=(-1, 32))
        btn_generate = wx.Button(panel, label="焊盘/封装生成标签", size=(-1, 32))
        btn_clear = wx.Button(panel, label="清除装饰", size=(-1, 32))
        btn_decorate.Bind(wx.EVT_BUTTON, self._on_decorate)
        btn_generate.Bind(wx.EVT_BUTTON, self._on_generate)
        btn_clear.Bind(wx.EVT_BUTTON, self._on_clear)
        # Equal thirds so the three actions fill the full dialog width.
        actions.Add(btn_decorate, 1, wx.EXPAND | wx.RIGHT, 4)
        actions.Add(btn_generate, 1, wx.EXPAND | wx.RIGHT, 4)
        actions.Add(btn_clear, 1, wx.EXPAND)
        outer.Add(actions, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        self.log = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_NO_VSCROLL,
                               size=(-1, 56))
        self.log.SetValue(f"[{VERSION}] 提示：选中反显文本框点「美化」；框选焊盘或选中整个封装，点「从选中焊盘/封装生成标签」。\n"
                          "选中封装时自动对其全部焊盘按网络名放置标签；标签按每个焊盘自身铜层放 F/B.SilkS。")
        outer.Add(self.log, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        columns.Add(left_col, 1, wx.EXPAND | wx.ALL, 6)
        columns.Add(right_col, 1, wx.EXPAND | wx.ALL, 6)
        self.columns_item = page_sizer.Add(columns, 1, wx.EXPAND)
        self.page_sizer = page_sizer
        self.page = page
        page.SetSizer(page_sizer)
        self.SetSizer(outer)
        self.Layout()

        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.Bind(wx.EVT_ACTIVATE, self._on_activate)
        self._sync_style_from_controls()
        self._on_refresh(None)

    def _toggle_preview_expand(self):
        """Double-click: grow preview over the parameter area, or restore it.

        Expanded mode hides the two parameter columns and lets the preview take
        all remaining vertical space.  The page is a ScrolledWindow, so the
        preview can become much taller than its normal 180 px.  A second
        double-click brings the columns back.
        """
        expanded = not self.preview_expanded
        self.preview_expanded = expanded
        # Show/hide the parameter area; give the preview the freed space.
        self.columns_item.Show(not expanded)
        item = self.page_sizer.GetItem(self.preview)
        item.SetProportion(1 if expanded else 0)
        item.SetFlag((wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM) if expanded
                     else (wx.EXPAND | wx.LEFT | wx.RIGHT))
        item.SetBorder(6)
        self.page_sizer.Layout()
        self.page.Layout()
        self.preview.Refresh()
        self.page.Scroll(0, 0)

    @staticmethod
    def _find_icon() -> str:
        here = os.path.dirname(os.path.abspath(__file__))
        for candidate in (
            os.path.join(here, "icons", "icon_light_48.png"),
            os.path.join(here, "icon.png"),
        ):
            if os.path.isfile(candidate):
                return candidate
        return ""

    @staticmethod
    def _spin_float(parent, lo, hi, inc, val):
        return wx.SpinCtrlDouble(parent, min=lo, max=hi, inc=inc,
                                 initial=float(val), size=(CTRL_W, -1))

    def _populate_caps(self, preserve: bool = True):
        """Repopulate cap choices for the active mode, keeping selections.

        Left and right dropdowns show direction glyphs (flat "[ ]", notch "> <")
        appended to the cap name.  They are pure display hints; the selection
        index still maps back to the shared key order.
        """
        caps = KNOCKOUT_CAPS if self.style.mode == "knockout" else OUTLINE_CAPS
        keys = list(caps.keys())
        sides = ((self.cb_left, "left", "cap_left"),
                 (self.cb_right, "right", "cap_right"))
        prev = {}
        if preserve:
            for cb, side, key in sides:
                label = cb.GetStringSelection()
                names = cap_display_names(caps, side)
                if label in names:
                    prev[key] = keys[names.index(label)]
        for cb, side, key in sides:
            cb.Clear()
            cb.Append(cap_display_names(caps, side))
        for cb, side, key in sides:
            wanted = prev.get(key, getattr(self.style, key))
            if wanted not in caps:
                wanted = "triangle" if "triangle" in caps else "flat"
            cb.SetSelection(keys.index(wanted))

    def _load_style_from_settings(self):
        for key, value in self.settings.items():
            if hasattr(self.style, key) and value is not None:
                try:
                    setattr(self.style, key, type(getattr(self.style, key))(value))
                except (TypeError, ValueError):
                    pass
        # Cap names may differ between rendering modes; reset to safe defaults.
        allowed = KNOCKOUT_CAPS if self.style.mode == "knockout" else OUTLINE_CAPS
        if self.style.cap_left not in allowed:
            self.style.cap_left = "triangle"
        if self.style.cap_right not in allowed:
            self.style.cap_right = "triangle"

    def _save_settings(self):
        path = self.controller.session.plugin_settings_path(PLUGIN_ID)
        if not path:
            path = os.path.dirname(os.path.abspath(__file__))
        try:
            os.makedirs(path, exist_ok=True)
            with open(os.path.join(path, "settings.json"), "w", encoding="utf-8") as fh:
                json.dump(self.settings, fh, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _sync_style_from_controls(self):
        s = self.style
        s.mode = MODE_CHOICES[self.cb_mode.GetSelection()][0]
        caps = KNOCKOUT_CAPS if s.mode == "knockout" else OUTLINE_CAPS
        keys = list(caps.keys())
        s.cap_left = keys[self.cb_left.GetSelection()]
        s.cap_right = keys[self.cb_right.GetSelection()]
        s.depth_ratio = self.sp_depth.GetValue()
        s.cap_length = self.sp_cap_length.GetValue()
        s.segments = int(self.sp_segments.GetValue())
        s.text_height = self.sp_height.GetValue()
        s.stroke_width = self.sp_stroke.GetValue()
        s.margin_x = self.sp_margin_x.GetValue()
        s.margin_y = self.sp_margin_y.GetValue()
        s.border_width = self.sp_border.GetValue()
        s.sample_text = self.txt_sample.GetValue()
        s.direction = DIR_CHOICES[self.cb_dir.GetSelection()][0]
        s.text_angle = ANGLE_CHOICES[self.cb_angle.GetSelection()][0]
        s.offset = self.sp_offset.GetValue()
        s.label_gap = self.sp_gap.GetValue()
        s.layer_mode = LAYER_CHOICES[self.cb_layer.GetSelection()][0]
        s.empty_net = EMPTY_CHOICES[self.cb_empty.GetSelection()][0]
        s.rotate_with_row = self.chk_rot.GetValue()
        s.use_group = self.chk_group.GetValue()
        self.settings.update(s.__dict__)
        self._save_settings()

    def _on_mode_changed(self, event):
        self.style.mode = MODE_CHOICES[self.cb_mode.GetSelection()][0]
        self._populate_caps(preserve=True)
        self._on_style_changed(event)

    def _on_style_changed(self, event):
        try:
            self._sync_style_from_controls()
            # Style changes (height, margins, empty-net policy) affect the exact
            # net-label preview generated for selected pads.
            self._on_refresh(None)
        except Exception:
            pass
        if event:
            event.Skip()

    def _set_log(self, text: str):
        self.log.SetValue(text)

    def _on_refresh(self, event):
        label = "文本框:0 · 焊盘:0 · 封装:0 · 图形:0"
        try:
            sel = self.controller.get_selection()
            label = (
                f"文本框:{len(sel.textboxes)} · 焊盘:{len(sel.pads)} · "
                f"封装:{len(sel.footprints)} · 图形:{len(sel.shapes)}"
            )
            self.status_text.SetLabel(label)
        except Exception as exc:
            self.status_text.SetLabel("读取选择失败：" + str(exc))
            self.preview.set_data(self.style, [self.style.sample_text or "GPIO_12"], "示例文字")
            return
        try:
            texts, source = self.controller.preview_texts(self.style)
        except Exception:
            texts, source = [self.style.sample_text or "GPIO_12"], "示例文字"
        if source != "示例文字" and texts:
            names = ", ".join(texts[:4]) + (" …" if len(texts) > 4 else "")
            self.status_text.SetLabel(label + f"   |   标签文本：{names}")
        self.preview.set_data(self.style, texts, source)

    def _on_activate(self, event):
        """Refresh the preview when the user switches back from the PCB editor."""
        if event.GetActive():
            self._on_refresh(None)
        event.Skip()

    def _guard(self, fn):
        try:
            with wx.BusyCursor():
                fn()
        except ValueError as exc:
            wx.MessageBox(str(exc), TITLE, wx.OK | wx.ICON_WARNING)
        except Exception:
            err = traceback.format_exc()
            self._set_log(err)
            wx.MessageBox("操作失败，详情见下方日志：\n\n" + str(err), TITLE,
                          wx.OK | wx.ICON_ERROR)

    def _on_decorate(self, event):
        def _run():
            self._sync_style_from_controls()
            sel = self.controller.get_selection()
            if not sel.textboxes:
                raise ValueError("请先在 PCB 编辑器中选中一个或多个「文本框（Text Box）」。"
                                 "插件会自动将其设为反显（Knockout）并添加整体丝印外轮廓。")
            ok, errors = 0, []
            for tb in sel.textboxes:
                try:
                    ok += self.controller.decorate_textbox(tb, self.style)
                except Exception as exc:
                    errors.append(f"{getattr(tb, 'value', '?')}: {exc}")
            msg = f"已为 {len(sel.textboxes)} 个文本框添加 {ok} 个整体丝印外轮廓图形（文本保持原生可编辑）。"
            if errors:
                msg += "\n未处理：\n" + "\n".join(errors)
            self._set_log(msg)
            self._on_refresh(None)
        self._guard(_run)

    def _on_clear(self, event):
        def _run():
            self._sync_style_from_controls()
            sel = self.controller.get_selection()
            n = self.controller.clear_decorations(sel.textboxes, sel.shapes)
            self._set_log(f"已清除 {n} 个由本插件生成的端帽/轮廓图形。" if n
                          else "当前选择中没有本插件生成的装饰图形。")
            self._on_refresh(None)
        self._guard(_run)

    def _on_generate(self, event):
        def _run():
            self._sync_style_from_controls()
            plan = self.controller.generate_from_pads(self.style)
            skipped = f"\n跳过 {len(plan.skipped)} 个：" + "；".join(plan.skipped[:6])
            if len(plan.skipped) > 6:
                skipped += " …"
            self._set_log(
                f"根据网络生成 {len(plan.labels)} 个丝印标签（{plan.created} 个图元），"
                f"方向：{plan.direction_used}。"
                + (skipped if plan.skipped else "")
                + "\n提示：Ctrl+Z 可一次撤销整批标签。"
            )
            self._on_refresh(None)
        self._guard(_run)

    def _on_close(self, event):
        self._save_settings()
        event.Skip()
