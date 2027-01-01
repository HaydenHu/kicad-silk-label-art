"""wxPython GUI for the Silkscreen Label Art plugin (KiCad 11)."""

from __future__ import annotations

import json
import os
import traceback

import wx

import i18n
from cap_geometry import (
    DIR_AUTO, DIR_BOTTOM, DIR_LEFT, DIR_RIGHT, DIR_TOP,
    KNOCKOUT_CAPS, LAYER_AUTO, LAYER_BACK, LAYER_BOTH, LAYER_FRONT, OUTLINE_CAPS,
    LabelBox, LabelStyle, cap_display_names, cap_reach_mm, knockout_frame,
    knockout_text_rect, outline_perimeter,
)
from silk_ipc import LabelController
from version import APP_VERSION, VERSION

PLUGIN_ID = "com.workbuddy.silk-label-art"
TITLE = "丝印标签美化助手 · Silk Label Art"

# Keep dropdown labels short: a Choice's minimum width follows its longest
# option, so verbose labels would force the narrow columns wider again.
MODE_CHOICES = [
    ("knockout", "mode_knockout"),
    ("outline", "mode_outline"),
]
DIR_CHOICES = [
    (DIR_AUTO, "dir_auto"),
    (DIR_TOP, "dir_top"),
    (DIR_BOTTOM, "dir_bottom"),
    (DIR_LEFT, "dir_left"),
    (DIR_RIGHT, "dir_right"),
]
LAYER_CHOICES = [
    (LAYER_AUTO, "layer_auto"),
    (LAYER_FRONT, "layer_front"),
    (LAYER_BACK, "layer_back"),
    (LAYER_BOTH, "layer_both"),
]
EMPTY_CHOICES = [
    ("skip", "empty_skip"),
    ("pad_number", "empty_pad_number"),
    ("NC", "empty_NC"),
]
ANGLE_CHOICES = [
    (0.0, "angle_0"),
    (90.0, "angle_90"),
    (180.0, "angle_180"),
    (270.0, "angle_270"),
]

# Uniform fixed width for ALL controls (dropdowns, spin fields, text) so the
# two columns stay compact and every field lines up the same length.
CTRL_W = 80
# How often (ms) the dialog polls the KiCad selection to auto-refresh the
# preview.  Each poll is one small IPC round trip; 400 ms feels live without
# noticeably loading KiCad.
POLL_INTERVAL_MS = 400


class CompactStaticBox(wx.StaticBox):
    """A StaticBox whose title does not inflate the sizer's minimum width.

    wxWidgets includes the box title in a StaticBox's best size.  English
    titles such as "Auto Net Labels from Selected Pads" are wider than the
    compact two-column layout, which used to push the whole page past the
    dialog width and clip the refresh/settings buttons on the right.
    """

    def DoGetBestSize(self):
        return wx.Size(1, 1)


def _choice_index(choices, value):
    for i, (key, _) in enumerate(choices):
        if key == value:
            return i
    return 0


def _choice_labels(choices, lang):
    return [i18n.tr(key, lang) for _, key in choices]


class PreviewCanvas(wx.Panel):
    """Paints a live approximation of the selected labels (silhouette + text)."""

    MAX_ROWS = 6

    ZOOM_MIN = 0.5
    ZOOM_MAX = 10.0
    ZOOM_STEP = 1.15

    def __init__(self, parent, lang: str | None = None):
        super().__init__(parent, size=(-1, 180))
        self.style = LabelStyle()
        self.texts: list[str] = []
        self.lang = lang or i18n.LANG_ZH
        self.source = i18n.tr("sample_source", self.lang)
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

    def set_data(self, style: LabelStyle, texts=None, source: str | None = None):
        self.style = style
        self.texts = [str(t) for t in (texts or []) if str(t).strip()]
        self.source = source if source is not None else i18n.tr("sample_source", self.lang)
        self.Refresh()

    def set_style(self, style: LabelStyle):
        self.set_data(style, self.texts, self.source)

    def set_language(self, lang: str):
        self.lang = lang
        if self.source == i18n.tr("sample_source", i18n.LANG_ZH) or \
                self.source == i18n.tr("sample_source", i18n.LANG_EN):
            self.source = i18n.tr("sample_source", lang)
        self.Refresh()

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
            source = i18n.tr("sample_source", self.lang)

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
        zoom_txt = (i18n.tr("preview_zoom", self.lang, pct=int(self.zoom * 100))
                    if abs(self.zoom - 1.0) > 1e-6 else "")
        info = i18n.tr("preview_source", self.lang, source=source, names=names,
                       w=items[0][1], h=items[0][2], zoom=zoom_txt)
        iw, _ = dc.GetTextExtent(info)
        dc.DrawText(info, max(4, int((w - iw) / 2)), 7)
        # Hint at the bottom-right when not already showing the overflow line.
        if not overflow:
            hint = i18n.tr("preview_hint", self.lang)
            hw, _ = dc.GetTextExtent(hint)
            dc.DrawText(hint, max(4, w - hw - 6), h - 13)
        if overflow:
            more = i18n.tr("preview_overflow", self.lang, n=overflow)
            mw, _ = dc.GetTextExtent(more)
            dc.DrawText(more, max(4, int((w - mw) / 2)), h - 13)


class SettingsDialog(wx.Dialog):
    """Plugin settings: interface language (default follows the system)."""

    def __init__(self, parent, preference: str, lang: str):
        super().__init__(parent, title=i18n.tr("settings_title", lang), size=(340, -1))
        self.SetIcon(parent.GetIcon())
        box = wx.BoxSizer(wx.VERTICAL)
        detected = i18n.resolve_language(i18n.LANG_AUTO)
        detected_name = i18n.tr(
            "lang_zh_name" if detected == i18n.LANG_ZH else "lang_en_name", lang)
        box.Add(wx.StaticText(self, label=i18n.tr("settings_system", lang,
                                                  detected=detected_name)),
                0, wx.ALL, 10)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(self, label=i18n.tr("settings_language", lang)),
                0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.cb_lang = wx.Choice(self, choices=[lbl for _, lbl in i18n.LANG_CHOICES])
        self.cb_lang.SetSelection(_choice_index(
            [(k, k) for k, _ in i18n.LANG_CHOICES], preference))
        row.Add(self.cb_lang, 1, wx.EXPAND)
        box.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        box.Add(wx.StaticText(self, label=i18n.tr("settings_note", lang)),
                0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)
        box.Add(self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL),
                0, wx.EXPAND | wx.ALL, 10)
        self.SetSizer(box)
        self.Fit()

    def get_preference(self) -> str:
        return i18n.LANG_CHOICES[self.cb_lang.GetSelection()][0]


def _win32_api():
    """user32 with 64-bit-safe prototypes for the calls this plugin makes.

    Plain ``ctypes.windll.user32.X`` returns/accepts 32-bit ints, which
    truncates 64-bit HWNDs above 0x7FFFFFFF.  A truncated handle used as a
    window *owner* attaches the dialog to a bogus window — when that window
    changes state the dialog can be hidden or destroyed (seen as "the plugin
    window disappears when I select a footprint").  Correct prototypes fix it.
    """
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.windll.user32
    if getattr(u32, "_silk_proto_done", False):
        return u32
    vp = ctypes.c_void_p
    u32.GetForegroundWindow.restype = vp
    u32.GetForegroundWindow.argtypes = []
    u32.IsWindow.argtypes = [vp]
    u32.IsWindowVisible.argtypes = [vp]
    u32.GetWindowThreadProcessId.argtypes = [vp, ctypes.POINTER(wintypes.DWORD)]
    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    if ctypes.sizeof(vp) == 8 and hasattr(u32, "GetWindowLongPtrW"):
        u32.GetWindowLongPtrW.argtypes = [vp, ctypes.c_int]
        u32.GetWindowLongPtrW.restype = vp
        u32.SetWindowLongPtrW.argtypes = [vp, ctypes.c_int, vp]
        u32.SetWindowLongPtrW.restype = vp
    u32.SetWindowPos.argtypes = [vp, vp, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    u32.SetWindowPos.restype = wintypes.BOOL
    u32._silk_proto_done = True
    return u32


GWL_HWNDPARENT = -8
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
SWP_NOOWNERZORDER = 0x0200


def _same_process_hwnd(hwnd) -> bool:
    """True when ``hwnd`` is a window of the process running this plugin."""
    try:
        if not hwnd:
            return False
        import ctypes
        from ctypes import wintypes
        u32 = _win32_api()
        pid = wintypes.DWORD(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value == ctypes.windll.kernel32.GetCurrentProcessId()
    except Exception:
        return False


def _capture_owner_hwnd() -> int:
    """HWND of the KiCad window that launched the plugin (foreground at start).

    The plugin is started from the PCB editor, so the editor frame is the
    foreground window when this runs.  Making that window the dialog's *owner*
    (Win32 GWL_HWNDPARENT) keeps the dialog floating above the editor — so the
    user can still click pads/footprints behind it — while normal applications
    are free to cover it, unlike a global wx.STAY_ON_TOP.
    """
    try:
        u32 = _win32_api()
        hwnd = u32.GetForegroundWindow()
        # The owner must be a real, visible, top-level window of this process.
        if hwnd and u32.IsWindow(hwnd) and u32.IsWindowVisible(hwnd) \
                and _same_process_hwnd(hwnd) \
                and u32.GetWindowLongPtrW(hwnd, GWL_HWNDPARENT) is None:
            return hwnd
    except Exception:
        pass
    return 0


class SilkLabelFrame(wx.Frame):
    def __init__(self, controller: LabelController, settings: dict | None = None):
        self.settings = dict(settings or {})
        self.lang_pref = self.settings.get("language", i18n.LANG_AUTO)
        self.lang = i18n.resolve_language(self.lang_pref)
        # Capture the owner before anything of ours can take focus.
        self._owner_hwnd = _capture_owner_hwnd()
        # Not globally topmost: the dialog is owned by the KiCad PCB editor
        # window (see _attach_owner), so it floats above the editor — where the
        # user keeps clicking pads/footprints — but normal applications can
        # still cover it.
        super().__init__(None, title=f"{i18n.tr('app_title', self.lang)} v{APP_VERSION}",
                         size=(760, 860),
                         style=wx.DEFAULT_FRAME_STYLE)
        self.controller = controller
        self.style = LabelStyle()
        self._load_style_from_settings()

        icon_path = self._find_icon()
        if icon_path and os.path.isfile(icon_path):
            self.SetIcons(wx.IconBundle(icon_path))

        self._i18n_widgets = []   # (widget, translation key)
        self._i18n_choices = []   # (choice, [(value, key), ...])
        self._i18n_tooltips = []  # (icon button, translation key)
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
        self.status_box = CompactStaticBox(page, label=self.t("status_box"))
        self._i18n_widgets.append((self.status_box, "status_box"))
        status_sizer = wx.StaticBoxSizer(self.status_box, wx.VERTICAL)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.status_text = wx.StaticText(self.status_box, label=self.t("status_loading"),
                                         style=wx.ST_ELLIPSIZE_END)
        # StaticText defaults its min width to the full label width, so a long
        # selection summary would stretch the row and push the refresh button
        # off-screen.  A 1px min width lets it ellipsize inside the free space.
        self.status_text.SetMinSize((1, -1))
        row.Add(self.status_text, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.btn_refresh = self._icon_btn(self.status_box, "refresh", "btn_refresh")
        self.btn_refresh.Bind(wx.EVT_BUTTON, self._on_refresh)
        row.Add(self.btn_refresh, 0, wx.ALIGN_CENTER_VERTICAL)
        self.btn_settings = self._icon_btn(self.status_box, "settings", "btn_settings")
        self.btn_settings.Bind(wx.EVT_BUTTON, self._on_settings)
        row.Add(self.btn_settings, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 4)
        status_sizer.Add(row, 0, wx.EXPAND | wx.ALL, 6)
        self.status_row = row
        root.Add(status_sizer, 0, wx.EXPAND | wx.ALL, 6)

        # --- Live preview ---
        self.preview = PreviewCanvas(page, self.lang)
        self.preview_item = root.Add(
            self.preview, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)
        self.preview.on_toggle_expand = self._toggle_preview_expand
        self.preview_expanded = False

        # --- Style options ---
        style_box = CompactStaticBox(page, label=self.t("style_box"))
        self._i18n_widgets.append((style_box, "style_box"))
        s = wx.StaticBoxSizer(style_box, wx.VERTICAL)
        grid = wx.FlexGridSizer(cols=2, vgap=4, hgap=8)
        grid.AddGrowableCol(1, 1)  # controls take the remaining width

        self.cb_mode = self._choice(style_box, MODE_CHOICES, size=(CTRL_W, -1))
        self.cb_mode.SetSelection(_choice_index(MODE_CHOICES, self.style.mode))
        self.cb_mode.Bind(wx.EVT_CHOICE, self._on_mode_changed)
        grid.Add(self._st(style_box, "lbl_mode"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.cb_mode, 0, wx.FIXED_MINSIZE)

        self.cb_left = wx.Choice(style_box, size=(CTRL_W, -1))
        self.cb_right = wx.Choice(style_box, size=(CTRL_W, -1))
        self.cb_left.SetMinSize((CTRL_W, -1))
        self.cb_right.SetMinSize((CTRL_W, -1))
        self.cb_left.Bind(wx.EVT_CHOICE, self._on_style_changed)
        self.cb_right.Bind(wx.EVT_CHOICE, self._on_style_changed)
        grid.Add(self._st(style_box, "lbl_cap_left"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.cb_left, 0, wx.FIXED_MINSIZE)
        grid.Add(self._st(style_box, "lbl_cap_right"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.cb_right, 0, wx.FIXED_MINSIZE)
        self._populate_caps(preserve=True)

        self.sp_depth = self._spin_float(style_box, 0.2, 2.0, 0.05, self.style.depth_ratio)
        grid.Add(self._st(style_box, "lbl_depth"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_depth, 0, wx.FIXED_MINSIZE)

        self.sp_cap_length = self._spin_float(
            style_box, 0.0, 3.0, 0.05, self.style.cap_length)
        grid.Add(self._st(style_box, "lbl_cap_length"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_cap_length, 0, wx.FIXED_MINSIZE)

        self.sp_segments = wx.SpinCtrl(style_box, min=6, max=48, initial=self.style.segments, size=(CTRL_W, -1))
        self.sp_segments.SetMinSize((CTRL_W, -1))
        grid.Add(self._st(style_box, "lbl_segments"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_segments, 0, wx.FIXED_MINSIZE)

        self.sp_height = self._spin_float(style_box, 0.5, 3.0, 0.05, self.style.text_height)
        grid.Add(self._st(style_box, "lbl_height"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_height, 0, wx.FIXED_MINSIZE)

        self.sp_stroke = self._spin_float(style_box, 0.05, 0.5, 0.01, self.style.stroke_width)
        grid.Add(self._st(style_box, "lbl_stroke"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_stroke, 0, wx.FIXED_MINSIZE)

        self.sp_margin_x = self._spin_float(style_box, 0.05, 1.5, 0.05, self.style.margin_x)
        grid.Add(self._st(style_box, "lbl_margin_x"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_margin_x, 0, wx.FIXED_MINSIZE)

        self.sp_margin_y = self._spin_float(style_box, 0.05, 1.5, 0.05, self.style.margin_y)
        grid.Add(self._st(style_box, "lbl_margin_y"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_margin_y, 0, wx.FIXED_MINSIZE)

        self.sp_border = self._spin_float(style_box, 0.05, 0.5, 0.01, self.style.border_width)
        grid.Add(self._st(style_box, "lbl_border"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.sp_border, 0, wx.FIXED_MINSIZE)

        self.txt_sample = wx.TextCtrl(style_box, value=self.style.sample_text, size=(CTRL_W, -1))
        self.txt_sample.SetMinSize((CTRL_W, -1))
        grid.Add(self._st(style_box, "lbl_sample"), 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.txt_sample, 0, wx.FIXED_MINSIZE)

        s.Add(grid, 0, wx.EXPAND | wx.ALL, 8)
        left_col.Add(s, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)

        for ctrl in (self.sp_depth, self.sp_cap_length, self.sp_segments, self.sp_height,
                     self.sp_stroke, self.sp_margin_x, self.sp_margin_y, self.sp_border,
                     self.txt_sample):
            ctrl.Bind(wx.EVT_SPINCTRL, self._on_style_changed)
            ctrl.Bind(wx.EVT_SPINCTRLDOUBLE, self._on_style_changed)
            ctrl.Bind(wx.EVT_TEXT, self._on_style_changed)

        # --- Auto placement options (second tab) ---
        place_box = CompactStaticBox(page, label=self.t("place_box"))
        self._i18n_widgets.append((place_box, "place_box"))
        p = wx.StaticBoxSizer(place_box, wx.VERTICAL)
        pg = wx.FlexGridSizer(cols=2, vgap=4, hgap=8)
        pg.AddGrowableCol(1, 1)  # controls take the remaining width

        self.cb_dir = self._choice(place_box, DIR_CHOICES, size=(CTRL_W, -1))
        self.cb_dir.SetSelection(_choice_index(DIR_CHOICES, self.style.direction))
        pg.Add(self._st(place_box, "lbl_direction"), 0, wx.ALIGN_CENTER_VERTICAL)
        pg.Add(self.cb_dir, 0, wx.FIXED_MINSIZE)

        self.cb_angle = self._choice(place_box, ANGLE_CHOICES, size=(CTRL_W, -1))
        self.cb_angle.SetSelection(_choice_index(ANGLE_CHOICES, self.style.text_angle))
        pg.Add(self._st(place_box, "lbl_angle"), 0, wx.ALIGN_CENTER_VERTICAL)
        pg.Add(self.cb_angle, 0, wx.FIXED_MINSIZE)

        self.sp_offset = self._spin_float(place_box, 0.1, 5.0, 0.05, self.style.offset)
        pg.Add(self._st(place_box, "lbl_offset"), 0, wx.ALIGN_CENTER_VERTICAL)
        pg.Add(self.sp_offset, 0, wx.FIXED_MINSIZE)

        self.sp_gap = self._spin_float(place_box, 0.0, 3.0, 0.05, self.style.label_gap)
        pg.Add(self._st(place_box, "lbl_gap"), 0, wx.ALIGN_CENTER_VERTICAL)
        pg.Add(self.sp_gap, 0, wx.FIXED_MINSIZE)

        self.cb_layer = self._choice(place_box, LAYER_CHOICES, size=(CTRL_W, -1))
        self.cb_layer.SetSelection(_choice_index(LAYER_CHOICES, self.style.layer_mode))
        pg.Add(self._st(place_box, "lbl_layer"), 0, wx.ALIGN_CENTER_VERTICAL)
        pg.Add(self.cb_layer, 0, wx.FIXED_MINSIZE)

        self.cb_empty = self._choice(place_box, EMPTY_CHOICES, size=(CTRL_W, -1))
        self.cb_empty.SetSelection(_choice_index(EMPTY_CHOICES, self.style.empty_net))
        pg.Add(self._st(place_box, "lbl_empty"), 0, wx.ALIGN_CENTER_VERTICAL)
        pg.Add(self.cb_empty, 0, wx.FIXED_MINSIZE)

        # Checkboxes span a full row below the grid instead of occupying the
        # label column, otherwise their long captions force the right column
        # (and the whole dialog) wider than the compact layout allows.
        self.chk_rot = wx.CheckBox(place_box, label=self.t("chk_rot"))
        self._i18n_widgets.append((self.chk_rot, "chk_rot"))
        self.chk_rot.SetValue(self.style.rotate_with_row)

        self.chk_group = wx.CheckBox(place_box, label=self.t("chk_group"))
        self._i18n_widgets.append((self.chk_group, "chk_group"))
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
        right_col.Add(p, 0, wx.EXPAND | wx.ALL, 4)

        # --- Shared actions / log at the bottom ---
        actions = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_decorate = self._btn(panel, "btn_decorate", size=(-1, 32))
        self.btn_generate = self._btn(panel, "btn_generate", size=(-1, 32))
        self.btn_clear = self._btn(panel, "btn_clear", size=(-1, 32))
        self.btn_decorate.Bind(wx.EVT_BUTTON, self._on_decorate)
        self.btn_generate.Bind(wx.EVT_BUTTON, self._on_generate)
        self.btn_clear.Bind(wx.EVT_BUTTON, self._on_clear)
        # Equal thirds so the three actions fill the full dialog width.
        actions.Add(self.btn_decorate, 1, wx.EXPAND | wx.RIGHT, 4)
        actions.Add(self.btn_generate, 1, wx.EXPAND | wx.RIGHT, 4)
        actions.Add(self.btn_clear, 1, wx.EXPAND)
        outer.Add(actions, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        self.log = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_NO_VSCROLL,
                               size=(-1, 56))
        self._log_is_welcome = True
        self.log.SetValue(self.t("log_welcome", ver=VERSION))
        outer.Add(self.log, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        columns.Add(left_col, 1, wx.EXPAND | wx.ALL, 3)
        columns.Add(right_col, 1, wx.EXPAND | wx.ALL, 3)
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

        # Auto-refresh: this kipy build has no IPC event subscription, so poll
        # the selection cheaply and refresh the preview when it changes.  That
        # keeps the preview live while the (stay-on-top) dialog sits above the
        # PCB editor and the user selects a footprint there.
        self._last_sel_sig = None
        self._poll_busy = False
        self._poll_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_poll)
        self._poll_timer.Start(POLL_INTERVAL_MS)
        self._float_fallback = False
        self._attach_owner()

    def _attach_owner(self) -> None:
        """Win32-own the dialog by the KiCad editor: floats above it only."""
        try:
            if not self._owner_hwnd:
                return  # standalone run / smoke test: plain floating window
            u32 = _win32_api()
            hwnd = self.GetHandle()
            if not hwnd or hwnd == self._owner_hwnd:
                return
            if hasattr(u32, "SetWindowLongPtrW"):
                u32.SetWindowLongPtrW(hwnd, GWL_HWNDPARENT, self._owner_hwnd)
                attached = u32.GetWindowLongPtrW(hwnd, GWL_HWNDPARENT) == self._owner_hwnd
            else:  # 32-bit Python: plain long API
                u32.SetWindowLongW(hwnd, GWL_HWNDPARENT, int(self._owner_hwnd))
                attached = u32.GetWindowLongW(hwnd, GWL_HWNDPARENT) == int(self._owner_hwnd)
            if not attached:
                # Ownership refused (e.g. cross-thread): keep the dialog above
                # the editor with a gentle z-order bump instead — never steal
                # focus, and other applications can still cover the dialog.
                self._float_fallback = True
        except Exception:
            self._float_fallback = False

    def _keep_above_editor(self) -> None:
        """Fallback float: bump the dialog to the top of the normal z-band."""
        try:
            if not (self._float_fallback and self._owner_hwnd and self.IsShown()
                    and not self.IsIconic()):
                return
            u32 = _win32_api()
            fg = u32.GetForegroundWindow()
            hwnd = self.GetHandle()
            if fg and fg != hwnd and _same_process_hwnd(fg):
                # The KiCad editor is foreground: float above it without
                # stealing focus.  Other applications are left alone.
                u32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                                 SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
                                 | SWP_NOOWNERZORDER)
        except Exception:
            pass

    @staticmethod
    def _selection_signature(sel) -> tuple:
        """Cheap fingerprint of a selection: counts plus ids and pad nets."""
        def ids(items):
            out = []
            for i, it in enumerate(items):
                oid = getattr(it, "id", None)
                out.append(str(oid) if oid is not None else str(i))
            return tuple(out)
        nets = tuple(str(getattr(getattr(p, "net", None), "name", ""))
                     for p in sel.pads)
        return (len(sel.textboxes), len(sel.pads), len(sel.shapes),
                len(sel.footprints), ids(sel.textboxes), nets,
                ids(sel.pads), ids(sel.footprints))

    def _on_poll(self, event):
        """Refresh the preview automatically when the KiCad selection changes."""
        if self._poll_busy:
            return
        self._poll_busy = True
        try:
            self._keep_above_editor()
            self._check_owner_alive()
            sel = self.controller.get_selection()
            sig = self._selection_signature(sel)
            if sig != self._last_sel_sig:
                self._on_refresh(None, sel=sel)
        except Exception:
            pass  # KiCad busy/closed: keep polling silently
        finally:
            self._poll_busy = False

    def _check_owner_alive(self) -> None:
        """Safety net: a broken owner window must never strand the dialog."""
        try:
            if not self._owner_hwnd:
                return
            u32 = _win32_api()
            if u32.IsWindow(self._owner_hwnd) and u32.IsWindowVisible(self._owner_hwnd):
                return
            # Owner vanished: detach ownership and make sure the dialog is
            # visible again, floating free.
            hwnd = self.GetHandle()
            if hwnd:
                if hasattr(u32, "SetWindowLongPtrW"):
                    u32.SetWindowLongPtrW(hwnd, GWL_HWNDPARENT, None)
                else:
                    u32.SetWindowLongW(hwnd, GWL_HWNDPARENT, 0)
            self._owner_hwnd = 0
            self._float_fallback = False
            if not self.IsShown():
                self.Show()
            self.Iconize(False)
            self.Raise()
        except Exception:
            pass

    def _on_settings(self, event):
        dlg = SettingsDialog(self, self.lang_pref, self.lang)
        if dlg.ShowModal() == wx.ID_OK:
            pref = dlg.get_preference()
            new_lang = i18n.resolve_language(pref)
            changed = pref != self.lang_pref or new_lang != self.lang
            self.lang_pref = pref
            self.lang = new_lang
            self.settings["language"] = pref
            self._save_settings()
            if changed:
                self._apply_language()
                name = self.t("lang_zh_name" if self.lang == i18n.LANG_ZH
                              else "lang_en_name")
                self._set_log(self.t("language_changed", lang=name))
        dlg.Destroy()

    def _apply_language(self):
        """Refresh every visible label, choice and preview text in place."""
        self.SetTitle(f"{self.t('app_title')} v{APP_VERSION}")
        for widget, key in self._i18n_widgets:
            widget.SetLabel(self.t(key))
        for widget, key in self._i18n_tooltips:
            widget.SetToolTip(self.t(key))
        for choice, choices in self._i18n_choices:
            sel = choice.GetSelection()
            choice.Set(_choice_labels(choices, self.lang))
            if 0 <= sel < choice.GetCount():
                choice.SetSelection(sel)
        self._populate_caps(preserve=True)
        self.preview.set_language(self.lang)
        if self._log_is_welcome:
            self.log.SetValue(self.t("log_welcome", ver=VERSION))
        self._on_refresh(None)
        self.Layout()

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

    def t(self, key, **kwargs) -> str:
        return i18n.tr(key, self.lang, **kwargs)

    def _st(self, parent, key, *args, **kwargs):
        w = wx.StaticText(parent, label=self.t(key), *args, **kwargs)
        self._i18n_widgets.append((w, key))
        return w

    def _btn(self, parent, key, *args, **kwargs):
        w = wx.Button(parent, label=self.t(key), *args, **kwargs)
        self._i18n_widgets.append((w, key))
        return w

    def _choice(self, parent, choices, *args, **kwargs):
        w = wx.Choice(parent, choices=_choice_labels(choices, self.lang), *args, **kwargs)
        w.SetMinSize((CTRL_W, -1))
        self._i18n_choices.append((w, choices))
        return w

    def _icon_btn(self, parent, stem: str, key: str):
        """Create a compact icon-only button with a localized tooltip.

        Picks the light or dark icon variant according to the current system
        button text colour so the glyph stays visible under both light and dark
        KiCad themes.
        """
        txt = wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNTEXT)
        bright = (txt.Red() * 0.299 + txt.Green() * 0.587 + txt.Blue() * 0.114) > 128
        variant = "light" if bright else "dark"
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "icons", f"{stem}_{variant}.png")
        btn = wx.Button(parent, size=(30, 30), style=wx.BU_EXACTFIT)
        if os.path.isfile(path):
            btn.SetBitmap(wx.Bitmap(path, wx.BITMAP_TYPE_PNG))
        else:
            btn.SetLabel(self.t(key))
        btn.SetToolTip(self.t(key))
        self._i18n_tooltips.append((btn, key))
        return btn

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
        ctrl = wx.SpinCtrlDouble(parent, min=lo, max=hi, inc=inc,
                                 initial=float(val), size=(CTRL_W, -1))
        ctrl.SetMinSize((CTRL_W, -1))
        return ctrl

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
                names = cap_display_names(caps, side, self.lang)
                if label in names:
                    prev[key] = keys[names.index(label)]
        for cb, side, key in sides:
            cb.Clear()
            cb.Append(cap_display_names(caps, side, self.lang))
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
        self.settings["language"] = self.lang_pref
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
        self._log_is_welcome = False
        self.log.SetValue(text)

    @staticmethod
    def _is_sample_source(source: str) -> bool:
        return source in (i18n.tr("sample_source", i18n.LANG_ZH),
                          i18n.tr("sample_source", i18n.LANG_EN))

    def _set_status(self, text: str):
        """Update the status line, keeping the ellipsized text clear of the icons.

        Inside the KiCad process the event loop may lay out at a different time
        than in a standalone run, and wxMSW can leave an ellipsized StaticText
        sized to its full label after SetLabel(), drawing it under the
        refresh/settings icon buttons.  Re-running the row sizer and pinning
        the width back to the free space makes the overlap impossible.
        """
        st = self.status_text
        st.SetLabel(text)
        self.status_row.Layout()
        free = self.btn_refresh.GetRect().x - st.GetRect().x - 8
        if free > 1 and st.GetSize().width > free:
            st.SetSize((free, st.GetSize().height))

    def _on_refresh(self, event, sel=None):
        sample = self.t("sample_source")
        label = self.t("status_counts", tb=0, pad=0, fp=0, shape=0)
        try:
            sel = sel if sel is not None else self.controller.get_selection()
            self._last_sel_sig = self._selection_signature(sel)
            label = self.t("status_counts", tb=len(sel.textboxes), pad=len(sel.pads),
                           fp=len(sel.footprints), shape=len(sel.shapes))
            self._set_status(label)
        except Exception as exc:
            self._set_status(self.t("status_read_fail") + str(exc))
            self.preview.set_data(self.style, [self.style.sample_text or "GPIO_12"], sample)
            return
        try:
            texts, source = self.controller.preview_texts(self.style, lang=self.lang)
        except Exception:
            texts, source = [self.style.sample_text or "GPIO_12"], sample
        if self._is_sample_source(source):
            source = sample
        elif texts:
            names = ", ".join(texts[:4]) + (" …" if len(texts) > 4 else "")
            self._set_status(label + self.t("status_nets", names=names))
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
            wx.MessageBox(str(exc), self.t("app_title"), wx.OK | wx.ICON_WARNING)
        except Exception:
            err = traceback.format_exc()
            self._set_log(err)
            wx.MessageBox(self.t("error_detail", err=err), self.t("app_title"),
                          wx.OK | wx.ICON_ERROR)

    def _on_decorate(self, event):
        def _run():
            self._sync_style_from_controls()
            sel = self.controller.get_selection()
            if not sel.textboxes:
                raise ValueError(self.t("decorate_need_box"))
            ok, errors = 0, []
            for tb in sel.textboxes:
                try:
                    ok += self.controller.decorate_textbox(tb, self.style)
                except Exception as exc:
                    errors.append(f"{getattr(tb, 'value', '?')}: {exc}")
            msg = self.t("decorate_ok", n=len(sel.textboxes), ok=ok)
            if errors:
                msg += self.t("decorate_unprocessed", errs="\n".join(errors))
            self._set_log(msg)
            self._on_refresh(None)
        self._guard(_run)

    def _on_clear(self, event):
        def _run():
            self._sync_style_from_controls()
            sel = self.controller.get_selection()
            n = self.controller.clear_decorations(sel.textboxes, sel.shapes)
            self._set_log(self.t("clear_ok", n=n) if n else self.t("clear_none"))
            self._on_refresh(None)
        self._guard(_run)

    def _on_generate(self, event):
        def _run():
            self._sync_style_from_controls()
            plan = self.controller.generate_from_pads(self.style)
            skipped = ""
            if plan.skipped:
                items = "；".join(plan.skipped[:6]) + (" …" if len(plan.skipped) > 6 else "")
                skipped = self.t("generate_skipped", n=len(plan.skipped), items=items)
            self._set_log(
                self.t("generate_ok", n=len(plan.labels), created=plan.created,
                       dir=plan.direction_used)
                + skipped + self.t("generate_undo")
            )
            self._on_refresh(None)
        self._guard(_run)

    def _on_close(self, event):
        self._poll_timer.Stop()
        self._save_settings()
        event.Skip()
