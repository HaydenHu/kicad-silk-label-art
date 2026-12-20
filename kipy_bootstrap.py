"""Sanity check for KiCad 11's bundled ``kipy`` client.

PyPI ``kicad-python==0.9.3`` is broken (its ``schematic.py`` imports
``PageSettings`` missing from its own ``common_types.py``).  We never vendor
``kipy``; KiCad 11 ships the complete client in its own Python environment.
"""

from __future__ import annotations

import sys


def ensure() -> str | None:
    """Return a user-facing error message if the broken wheel is already loaded."""
    broken = False
    ct = sys.modules.get("kipy.common_types")
    if ct is not None and not hasattr(ct, "PageSettings"):
        broken = True
    pb = sys.modules.get("kipy.proto.common.types.base_types_pb2")
    if pb is not None and not hasattr(pb, "PageSettings"):
        broken = True
    if broken:
        return (
            "检测到当前 KiCad 进程已加载存在缺陷的 kicad-python 0.9.3"
            "（kipy.common_types 缺少 PageSettings）。\n\n"
            "请完全退出 KiCad 11 后重新启动，再打开本插件。"
        )
    return None
