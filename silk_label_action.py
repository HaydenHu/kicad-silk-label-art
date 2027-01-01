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

import i18n
import version


def _title() -> str:
    return (f"{i18n.tr('app_title', i18n.resolve_language(i18n.LANG_AUTO))} "
            f"v{version.APP_VERSION}")


TITLE = _title()


def _ensure_kipy_path() -> None:
    """Make KiCad's bundled ``kipy`` importable even if the plugin venv does
    not inherit system site-packages.

    KiCad 11 ships ``kipy`` inside its own Python environment.  The plugin
    venv is normally created with ``--system-site-packages`` so kipy is
    inherited, but a PCM reinstall or a hand-built venv can drop that flag —
    then ``from kipy import KiCad`` fails with ``No module named 'kipy'``.

    ``sys.base_prefix`` always points at the base interpreter (KiCad's own
    Python), so we locate kipy from there and prepend the containing directory
    to ``sys.path``.  This is a no-op when kipy already imports.
    """
    try:
        import kipy  # noqa: F401
        return
    except ImportError:
        pass

    base = getattr(sys, "base_prefix", None) or sys.prefix
    ver = "python%d.%d" % (sys.version_info.major, sys.version_info.minor)
    # Windows KiCad 11: base_prefix = <KiCad>\bin and kipy lives in <KiCad>\bin\kipy.
    # Linux/macOS: site-packages under base_prefix/lib/pythonX.Y/.
    candidates = [
        base,
        os.path.join(base, "Lib", "site-packages"),
        os.path.join(base, "lib", ver, "site-packages"),
        os.path.join(base, "lib", ver, "dist-packages"),
        os.path.join(base, "lib", "site-packages"),
    ]
    parent = os.path.dirname(base)
    if parent and parent != base:
        candidates += [
            os.path.join(parent, "bin"),
            os.path.join(parent, "bin", "Lib", "site-packages"),
        ]
    for d in candidates:
        if d and d not in sys.path and os.path.isdir(os.path.join(d, "kipy")):
            sys.path.insert(0, d)
            return


def _kipy_available() -> bool:
    try:
        import kipy  # noqa: F401
        return True
    except ImportError:
        return False
# Dependency order matters: cap_geometry has no deps, silk_ipc imports from it,
# silk_gui imports from both.  Reloading in this order rebinds each module's
# imported symbols to the freshly loaded definitions.
PLUGIN_MODULES = ("version", "i18n", "cap_geometry", "silk_ipc", "kipy_bootstrap", "silk_gui")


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
        wx.MessageBox(message, _title(), wx.OK | wx.ICON_ERROR)
    except Exception:
        pass


def main() -> int:
    # KiCad's kipy must be on sys.path before the hot-reload imports silk_ipc,
    # whose module top level does `from kipy import KiCad`.
    _ensure_kipy_path()
    if not _kipy_available():
        _show_error(
            "找不到 KiCad 内置的 kipy 模块。\n\n"
            "本插件依赖 KiCad 11 自带的 kipy（请勿用 PyPI 的 kicad-python 替代）。\n"
            "请确认：\n"
            "  1. 正在运行 KiCad 11；\n"
            "  2. KiCad 安装目录下的 bin\\kipy 文件夹存在；\n"
            "  3. 完全退出 KiCad 后重新启动。\n\n"
            f"当前 Python：{sys.executable}\n"
            f"KiCad 目录：{getattr(sys, 'base_prefix', sys.prefix)}"
        )
        return 1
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
            wx.MessageBox(msg, _title(), wx.OK | wx.ICON_WARNING)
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
                          _title(), wx.OK | wx.ICON_INFORMATION)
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
