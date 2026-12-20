"""KiCad 11 action plugin entry point: Silkscreen Label Art."""

from __future__ import annotations

import importlib
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

TITLE = "丝印标签美化助手 · Silk Label Art"
# Dependency order matters: cap_geometry has no deps, silk_ipc imports from it,
# silk_gui imports from both.  Reloading in this order rebinds each module's
# imported symbols to the freshly loaded definitions.
PLUGIN_MODULES = ("cap_geometry", "silk_ipc", "kipy_bootstrap", "silk_gui")


def _reload_plugin_modules() -> None:
    """Force-load the on-disk version of every plugin module on each open.

    KiCad caches imported modules for its whole lifetime.  A plain
    ``importlib.reload`` only works for modules already in ``sys.modules`` and
    can leave dependent modules holding stale symbol references, so we import
    each module fresh (evicting any cached copy first) in dependency order.
    This makes source edits take effect simply by reopening the dialog, without
    a full KiCad restart.
    """
    for name in PLUGIN_MODULES:
        sys.modules.pop(name, None)
        try:
            importlib.import_module(name)
        except Exception:
            # Let the normal import path in main() surface a real error later.
            pass


def _missing_dependencies() -> list[str]:
    checks = (
        ("wx", "wxPython"),
        ("google.protobuf", "protobuf"),
        ("pynng", "pynng"),
        ("zstandard", "zstandard"),
    )
    missing = []
    for module, package in checks:
        try:
            __import__(module)
        except ImportError:
            missing.append(package)
    return missing


def _dependency_help(missing: list[str]) -> str:
    py = os.path.join(sys.prefix, "Scripts", "python.exe")
    if not os.path.isfile(py):
        py = "python"
    return (
        "缺少运行依赖：" + "、".join(missing) + "\n\n"
        "KiCad 首次启动插件时会自动安装依赖，网络异常可能导致失败。\n"
        "请手动安装一次，然后重新打开插件：\n\n"
        f'  "{py}" -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt\n\n'
        "requirements.txt 位于本插件目录。"
    )


def _show_error(message: str) -> None:
    print(message, file=sys.stderr)
    try:
        import wx
        if not wx.GetApp():
            wx.App(False)
        wx.MessageBox(message, TITLE, wx.OK | wx.ICON_ERROR)
    except Exception:
        pass


def main() -> int:
    _reload_plugin_modules()
    missing = _missing_dependencies()
    if missing:
        _show_error(_dependency_help(missing))
        return 1
    try:
        import wx
        from kipy_bootstrap import ensure as ensure_kipy11
        msg = ensure_kipy11()
        if msg:
            wx.MessageBox(msg, TITLE, wx.OK | wx.ICON_WARNING)
            return 1
        app = None
        if not wx.GetApp():
            app = wx.App(False)
        from silk_ipc import KiCad11Session, LabelController
        try:
            session = KiCad11Session()
        except Exception as exc:
            _show_error(
                "无法连接 KiCad 11 IPC API。\n\n请确认：\n"
                "  1. 已打开 PCB 编辑器；\n"
                "  2. 偏好设置 → 插件 → 已勾选「启用 KiCad API」；\n"
                "  3. 只保留一个 KiCad 实例。\n\n"
                f"详细错误：{exc}"
            )
            return 1
        if not session.is_pcb_open:
            wx.MessageBox("当前没有打开的 PCB 编辑器。\n请打开 .kicad_pcb 后再使用本插件。",
                          TITLE, wx.OK | wx.ICON_INFORMATION)
            return 1
        settings = {}
        try:
            path = os.path.join(session.plugin_settings_path("com.workbuddy.silk-label-art")
                                or HERE, "settings.json")
            if os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    settings = loaded
        except Exception:
            settings = {}
        from silk_gui import SilkLabelFrame
        frame = SilkLabelFrame(LabelController(session), settings)
        frame.Show()
        if app is not None:
            app.MainLoop()
        return 0
    except Exception:
        _show_error("插件启动失败：\n\n" + traceback.format_exc())
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
