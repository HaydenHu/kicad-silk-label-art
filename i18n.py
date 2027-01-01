"""Simple built-in i18n for the Silkscreen Label Art plugin.

Supported UI languages: Simplified Chinese (zh) and English (en).  The default
preference ``auto`` follows the operating system / wxWidgets system language.
"""

from __future__ import annotations

import locale
import os

LANG_AUTO = "auto"
LANG_ZH = "zh"
LANG_EN = "en"

# (preference key, label shown in both languages so it is always readable)
LANG_CHOICES = [
    (LANG_AUTO, "跟随系统 / Follow system"),
    (LANG_ZH, "简体中文 / Chinese"),
    (LANG_EN, "English / 英文"),
]

TABLE = {
    "zh": {
        "app_title": "丝印标签美化助手 · Silk Label Art",
        "status_box": "当前 PCB 选择状态",
        "status_loading": "正在读取选择…",
        "status_read_fail": "读取选择失败：",
        "status_counts": "文本框:{tb} · 焊盘:{pad} · 封装:{fp} · 图形:{shape}",
        "status_nets": "   |   标签文本：{names}",
        "btn_refresh": "刷新选择",
        "btn_settings": "设置",
        "style_box": "标签样式（端帽与文字）",
        "place_box": "多选焊盘自动生成网络标签",
        "lbl_mode": "渲染模式",
        "lbl_cap_left": "左端帽",
        "lbl_cap_right": "右端帽",
        "lbl_depth": "端帽深度比",
        "lbl_cap_length": "端帽长度",
        "lbl_segments": "半圆分段数",
        "lbl_height": "文字高度",
        "lbl_stroke": "文字线宽",
        "lbl_margin_x": "水平内边距",
        "lbl_margin_y": "垂直内边距",
        "lbl_border": "轮廓线宽",
        "lbl_sample": "示例文字",
        "lbl_direction": "放置方向",
        "lbl_angle": "文本旋转",
        "lbl_offset": "距焊盘边缘",
        "lbl_gap": "标签最小间距",
        "lbl_layer": "丝印层",
        "lbl_empty": "无网络焊盘",
        "chk_rot": "纵向标签旋转90°",
        "chk_group": "文本与端帽编组",
        "btn_decorate": "美化文本框",
        "btn_generate": "焊盘/封装生成标签",
        "btn_clear": "清除装饰",
        "mode_knockout": "反显填充",
        "mode_outline": "线框轮廓",
        "dir_auto": "自动（外侧）",
        "dir_top": "上方",
        "dir_bottom": "下方",
        "dir_left": "左侧",
        "dir_right": "右侧",
        "layer_auto": "自动",
        "layer_front": "F.SilkS 正面",
        "layer_back": "B.SilkS 背面",
        "layer_both": "两面都放",
        "empty_skip": "跳过",
        "empty_pad_number": "焊盘编号",
        "empty_NC": "填 NC",
        "angle_0": "0°",
        "angle_90": "90°",
        "angle_180": "180° 翻转",
        "angle_270": "270°",
        "preview_source": "预览来源：{source} · {names}   标签尺寸 ≈ {w:.2f} × {h:.2f} mm{zoom}",
        "preview_zoom": " · 缩放 {pct}%",
        "preview_hint": "拖拽移动 · 滚轮缩放 · 双击放大 · 中键复位",
        "preview_overflow": "… 其余 {n} 个标签未绘制",
        "sample_source": "示例文字",
        "src_textboxes": "选中文本框",
        "src_pads": "选中焊盘网络",
        "src_fp_pads": "选中封装焊盘网络",
        "src_pads_fp": "选中焊盘/封装网络",
        "src_no_labels": "（无可生成标签）",
        "src_text": "选中文本",
        "log_welcome": "[{ver}] 提示：选中反显文本框点「美化」；框选焊盘或选中整个封装，点「焊盘/封装生成标签」。\n"
                       "选中封装时自动对其全部焊盘按网络名放置标签；标签按每个焊盘自身铜层放 F/B.SilkS。",
        "error_detail": "操作失败，详情见下方日志：\n\n{err}",
        "decorate_need_box": "请先在 PCB 编辑器中选中一个或多个「文本框（Text Box）」。"
                             "插件会自动将其设为反显（Knockout）并添加整体丝印外轮廓。",
        "decorate_ok": "已为 {n} 个文本框添加 {ok} 个整体丝印外轮廓图形（文本保持原生可编辑）。",
        "decorate_unprocessed": "\n未处理：\n{errs}",
        "clear_ok": "已清除 {n} 个由本插件生成的端帽/轮廓图形。",
        "clear_none": "当前选择中没有本插件生成的装饰图形。",
        "generate_ok": "根据网络生成 {n} 个丝印标签（{created} 个图元），方向：{dir}。",
        "generate_skipped": "\n跳过 {n} 个：{items}",
        "generate_undo": "\n提示：Ctrl+Z 可一次撤销整批标签。",
        "settings_title": "设置",
        "settings_language": "界面语言",
        "settings_system": "检测到的系统语言：{detected}",
        "settings_note": "更改后界面立即切换并保存。",
        "lang_zh_name": "简体中文",
        "lang_en_name": "English",
        "btn_ok": "确定",
        "btn_cancel": "取消",
        "language_changed": "界面语言已切换为：{lang}",
    },
    "en": {
        "app_title": "Silkscreen Label Art Assistant",
        "status_box": "Current PCB Selection",
        "status_loading": "Reading selection…",
        "status_read_fail": "Failed to read selection: ",
        "status_counts": "Text boxes:{tb} · Pads:{pad} · Footprints:{fp} · Shapes:{shape}",
        "status_nets": "   |   Labels: {names}",
        "btn_refresh": "Refresh",
        "btn_settings": "Settings",
        "style_box": "Label Style (Caps & Text)",
        "place_box": "Auto Net Labels",
        "lbl_mode": "Mode",
        "lbl_cap_left": "Left Cap",
        "lbl_cap_right": "Right Cap",
        "lbl_depth": "Cap Depth",
        "lbl_cap_length": "Cap Length",
        "lbl_segments": "Arc Segments",
        "lbl_height": "Text Height",
        "lbl_stroke": "Text Stroke",
        "lbl_margin_x": "H Margin",
        "lbl_margin_y": "V Margin",
        "lbl_border": "Outline Width",
        "lbl_sample": "Sample",
        "lbl_direction": "Placement",
        "lbl_angle": "Text Angle",
        "lbl_offset": "Pad Offset",
        "lbl_gap": "Min Gap",
        "lbl_layer": "Silk Layer",
        "lbl_empty": "No-Net Pads",
        "chk_rot": "Rotate 90°",
        "chk_group": "Group text/caps",
        "btn_decorate": "Decorate Box",
        "btn_generate": "Generate Labels",
        "btn_clear": "Clear Art",
        "mode_knockout": "Knockout",
        "mode_outline": "Outline",
        "dir_auto": "Auto",
        "dir_top": "Top",
        "dir_bottom": "Bottom",
        "dir_left": "Left",
        "dir_right": "Right",
        "layer_auto": "Auto",
        "layer_front": "F.SilkS",
        "layer_back": "B.SilkS",
        "layer_both": "Both sides",
        "empty_skip": "Skip",
        "empty_pad_number": "Pad number",
        "empty_NC": "Fill NC",
        "angle_0": "0°",
        "angle_90": "90°",
        "angle_180": "180° Flip",
        "angle_270": "270°",
        "preview_source": "Source: {source} · {names}   Size ≈ {w:.2f} × {h:.2f} mm{zoom}",
        "preview_zoom": " · Zoom {pct}%",
        "preview_hint": "Drag pan · Wheel zoom · Dbl-click expand · Mid-click reset",
        "preview_overflow": "… {n} more labels not drawn",
        "sample_source": "Sample",
        "src_textboxes": "Text boxes",
        "src_pads": "Pad nets",
        "src_fp_pads": "Footprint pad nets",
        "src_pads_fp": "Pad/footprint nets",
        "src_no_labels": " (no labels)",
        "src_text": "Selected text",
        "log_welcome": "[{ver}] Tip: select knockout text boxes and click Decorate; select pads or a footprint "
                       "and click Generate Labels.\nFootprints expand to all pads; each label goes to F/B.SilkS "
                       "according to its own pad copper layer.",
        "error_detail": "Operation failed, see log below:\n\n{err}",
        "decorate_need_box": "Select one or more Text Boxes in the PCB editor first. The plugin will set them "
                             "to knockout and add a single silkscreen outline.",
        "decorate_ok": "Added {ok} outline shapes to {n} text boxes (text stays natively editable).",
        "decorate_unprocessed": "\nUnprocessed:\n{errs}",
        "clear_ok": "Removed {n} plugin-generated cap/outline shapes.",
        "clear_none": "No plugin-generated decorations in the current selection.",
        "generate_ok": "Generated {n} silkscreen labels ({created} items), direction: {dir}.",
        "generate_skipped": "\nSkipped {n}: {items}",
        "generate_undo": "\nTip: Ctrl+Z undoes the whole batch.",
        "settings_title": "Settings",
        "settings_language": "Interface Language",
        "settings_system": "Detected system language: {detected}",
        "settings_note": "Changes apply immediately and are saved.",
        "lang_zh_name": "简体中文",
        "lang_en_name": "English",
        "btn_ok": "OK",
        "btn_cancel": "Cancel",
        "language_changed": "Interface language set to: {lang}",
    },
}

CAP_NAMES = {
    "zh": {
        "flat": "平头（无端帽）",
        "triangle": "三角箭头",
        "pointed": "长三角 / 尖头",
        "semicircle": "半圆 / 圆头",
        "hexpoint": "六角尖头",
        "notch": "燕尾凹口（内凹）",
        "chamfer": "斜切角",
    },
    "en": {
        "flat": "Flat",
        "triangle": "Triangle",
        "pointed": "Pointed",
        "semicircle": "Semicircle",
        "hexpoint": "Hex point",
        "notch": "Dovetail notch",
        "chamfer": "Chamfer",
    },
}

CHOICE_KEYS = {
    "MODE_CHOICES": ("mode_knockout", "mode_outline"),
    "DIR_CHOICES": ("dir_auto", "dir_top", "dir_bottom", "dir_left", "dir_right"),
    "LAYER_CHOICES": ("layer_auto", "layer_front", "layer_back", "layer_both"),
    "EMPTY_CHOICES": ("empty_skip", "empty_pad_number", "empty_NC"),
    "ANGLE_CHOICES": ("angle_0", "angle_90", "angle_180", "angle_270"),
}


def detect_system_language() -> str:
    """Return ``'zh'`` or ``'en'`` based on the OS / wxWidgets system locale."""
    try:
        import wx
        lang = wx.Locale.GetSystemLanguage()
        if lang in (
            wx.LANGUAGE_CHINESE,
            wx.LANGUAGE_CHINESE_SIMPLIFIED,
            wx.LANGUAGE_CHINESE_TRADITIONAL,
            wx.LANGUAGE_CHINESE_HONGKONG,
            wx.LANGUAGE_CHINESE_MACAU,
            wx.LANGUAGE_CHINESE_TAIWAN,
        ):
            return LANG_ZH
        if lang not in (wx.LANGUAGE_UNKNOWN, wx.LANGUAGE_DEFAULT):
            return LANG_EN
    except Exception:
        pass
    try:
        tag = (locale.getlocale()[0] or "")
    except Exception:
        tag = ""
    tag += " " + os.environ.get("LANG", "")
    return LANG_ZH if "zh" in tag.lower() else LANG_EN


def resolve_language(preference: str | None) -> str:
    """Map a saved preference (``auto``/``zh``/``en``) to a concrete language."""
    if preference in (LANG_ZH, LANG_EN):
        return preference
    return detect_system_language()


def tr(key: str, lang: str = LANG_ZH, **kwargs) -> str:
    """Look up a translation; fall back to Chinese then to the raw key."""
    text = TABLE.get(lang, {}).get(key)
    if text is None:
        text = TABLE[LANG_ZH].get(key, key)
    return text.format(**kwargs) if kwargs else text


def cap_names(lang: str = LANG_ZH) -> dict[str, str]:
    """Return the ``{cap_key: display_name}`` mapping for ``lang``."""
    return dict(CAP_NAMES.get(lang, CAP_NAMES[LANG_ZH]))
