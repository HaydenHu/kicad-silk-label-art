"""KiCad 11 IPC bridge for editable silkscreen label decoration.

All board access goes through ``kipy`` (no legacy SWIG ``pcbnew``).  The key
idea is that the text itself always stays a native, editable KiCad text box or
text item; decorative ends are separate filled / outlined graphic polygons on
the same silkscreen layer, grouped with the text item so they move together.
"""

from __future__ import annotations

import copy
import threading
from dataclasses import dataclass
from typing import Callable, Sequence

from kipy import KiCad
from kipy.common_types import Text
from kipy.geometry import Angle, Vector2
from kipy.proto.board import board_commands_pb2, board_types_pb2
from kipy.proto.common.commands import editor_commands_pb2
from kipy.proto.common.types import DocumentType, enums_pb2, base_types_pb2

from cap_geometry import (
    DIR_AUTO, LAYER_AUTO, LAYER_BACK, LAYER_FRONT,
    LabelBox, LabelStyle, PadInfo, PlacementResult,
    knockout_frame, knockout_text_rect, outline_perimeter, plan_pad_labels,
)
import i18n

NM_PER_MM = 1_000_000
PLUGIN_TAG = "SilkLabelArt"
OWNER_PROPERTY = "SilkLabelArtOwner"
_B_CU = board_types_pb2.BoardLayer.Value("BL_B_Cu")


def _is_back_layer(layer_value) -> bool:
    """True when a BoardLayer enum value denotes the back copper layer."""
    try:
        return int(layer_value) == _B_CU
    except (TypeError, ValueError):
        return False


def mm_to_nm(value: float) -> int:
    return int(round(float(value) * NM_PER_MM))


def nm_to_mm(value: int) -> float:
    return float(value) / NM_PER_MM


_LAYER_ENUM_TO_NAME = {}
for _v in board_types_pb2.BoardLayer.DESCRIPTOR.values:
    _n = _v.name
    if _n.startswith("BL_"):
        _short = _n[3:]
        if "_" in _short:
            _a, _b = _short.split("_", 1)
            _LAYER_ENUM_TO_NAME[_v.number] = f"{_a}.{_b.replace('_', '.')}"
        else:
            _LAYER_ENUM_TO_NAME[_v.number] = _short


def layer_value(name: str | int) -> int:
    if isinstance(name, int):
        return name
    enum_name = "BL_" + str(name).replace(".", "_")
    try:
        return board_types_pb2.BoardLayer.Value(enum_name)
    except ValueError:
        return board_types_pb2.BoardLayer.Value(
            "BL_B_SilkS" if name == LAYER_BACK else "BL_F_SilkS"
        )


def layer_name(value: int) -> str:
    return _LAYER_ENUM_TO_NAME.get(int(value), LAYER_FRONT)


def set_tag(proto, value: str = "1") -> None:
    for prop in proto.custom_properties:
        if prop.key == PLUGIN_TAG:
            prop.value = value
            return
    prop = proto.custom_properties.add()
    prop.key = PLUGIN_TAG
    prop.value = value


def set_owner(proto, owner_id: str) -> None:
    for prop in proto.custom_properties:
        if prop.key == OWNER_PROPERTY:
            prop.value = owner_id
            return
    prop = proto.custom_properties.add()
    prop.key = OWNER_PROPERTY
    prop.value = owner_id


def get_property(proto, key: str) -> str:
    for prop in proto.custom_properties:
        if prop.key == key:
            return prop.value
    return ""


def _vec_nm(vec) -> tuple[int, int]:
    """Read (x_nm, y_nm) from either a kipy.geometry.Vector2 or a raw Vector2 proto."""
    if hasattr(vec, "x_nm"):       # protobuf kiapi.common.types.Vector2
        return int(vec.x_nm), int(vec.y_nm)
    return int(vec.x), int(vec.y)  # kipy.geometry.Vector2 wrapper


def _box_to_mm(box) -> tuple[float, float, float, float]:
    """Convert a kipy.geometry.Box2 wrapper or raw Box2 proto to (x0, y0, x1, y1) in mm."""
    if hasattr(box, "pos"):        # kipy.geometry.Box2 (from board.get_item_bounding_box)
        px, py = _vec_nm(box.pos)
    else:                          # raw protobuf Box2 (from GetBoardBoundingBoxResponse)
        px, py = _vec_nm(box.position)
    sx, sy = _vec_nm(box.size)
    x, y = nm_to_mm(px), nm_to_mm(py)
    return (x, y, x + nm_to_mm(sx), y + nm_to_mm(sy))


def textbox_render_expansion_mm(tb) -> float:
    """Half the border stroke width.

    KiCad centres the textbox border on its declared corners, so a knockout
    box declared as ``(x0, y0)-(x1, y1)`` is actually painted from
    ``(x0-e, y0-e)`` to ``(x1+e, y1+e)``.  End caps must be generated from the
    painted rectangle, otherwise a visible step remains when zoomed in.
    """
    try:
        if not tb._proto.textbox.border_enabled:
            return 0.0
        e_nm = int(tb._proto.border_stroke.width.value_nm)
    except Exception:
        return 0.0
    return nm_to_mm(e_nm) / 2.0 if e_nm > 0 else 0.0


class KiCad11Session:
    """Thread-safe minimal facade over the KiCad 11 IPC API."""

    def __init__(self, timeout_ms: int = 15000):
        self.kicad = KiCad(timeout_ms=timeout_ms)
        self._client = self.kicad._client
        self._ipc_lock = threading.RLock()
        _raw_send = self._client.send

        def _locked_send(command, response_type):
            with self._ipc_lock:
                return _raw_send(command, response_type)

        self._client.send = _locked_send
        self._open_docs: dict[str, list] = {}
        for key, dtype in (
            ("pcb", DocumentType.DOCTYPE_PCB),
            ("schematic", DocumentType.DOCTYPE_SCHEMATIC),
            ("symbol", DocumentType.DOCTYPE_SYMBOL),
            ("footprint", DocumentType.DOCTYPE_FOOTPRINT),
        ):
            try:
                self._open_docs[key] = list(self.kicad.get_open_documents(dtype))
            except Exception:
                self._open_docs[key] = []
        try:
            self.version = str(self.kicad.get_version())
        except Exception:
            self.version = "unknown"

    @property
    def is_pcb_open(self) -> bool:
        return bool(self._open_docs.get("pcb"))

    def get_board(self):
        return self.kicad.get_board()

    def plugin_settings_path(self, identifier: str) -> str:
        try:
            return self.kicad.get_plugin_settings_path(identifier)
        except Exception:
            return ""

    def board_bbox(self, board) -> tuple[float, float, float, float] | None:
        try:
            cmd = board_commands_pb2.GetBoardBoundingBox()
            cmd.board.CopyFrom(board.document())
            cmd.mode = board_commands_pb2.BBBM_BOARD_EDGES_ONLY
            resp = self._client.send(cmd, board_commands_pb2.BoardBoundingBoxResponse)
            return _box_to_mm(resp.box)
        except Exception:
            return None

    def text_extents_fn(self, style: LabelStyle) -> Callable[[str], tuple[float, float]]:
        """Return a text measurement closure using KiCad's own stroke font."""
        def _measure(text: str) -> tuple[float, float]:
            item = Text()
            item.value = text or " "
            item.attributes.size = Vector2.from_xy_mm(style.text_height, style.text_height)
            item.attributes.stroke_width = mm_to_nm(style.stroke_width)
            item.attributes.horizontal_alignment = enums_pb2.HA_CENTER
            item.attributes.vertical_alignment = enums_pb2.VA_CENTER
            item.attributes.angle = 0.0  # TextAttributes.angle expects degrees as float
            try:
                box = self.kicad.get_text_extents(item)
                return (nm_to_mm(box.size.x), nm_to_mm(box.size.y))
            except Exception:
                # Fallback estimate if IPC measurement is unavailable.
                return (max(0.8, len(text) * style.text_height * 0.75), style.text_height * 1.4)
        return _measure


@dataclass
class SelectionInfo:
    textboxes: list = None
    pads: list = None
    shapes: list = None
    footprints: list = None

    def __post_init__(self):
        self.textboxes = self.textboxes or []
        self.pads = self.pads or []
        self.shapes = self.shapes or []
        self.footprints = self.footprints or []


class LabelController:
    """High-level operations bound to a connected KiCad 11 PCB editor."""

    def __init__(self, session: KiCad11Session):
        self.session = session

    def get_selection(self, board=None) -> SelectionInfo:
        board = board or self.session.get_board()
        tbs = list(board.get_selection(types=enums_pb2.KOT_PCB_TEXTBOX))
        pads = list(board.get_selection(types=enums_pb2.KOT_PCB_PAD))
        shapes = list(board.get_selection(types=enums_pb2.KOT_PCB_SHAPE))
        footprints = list(board.get_selection(types=enums_pb2.KOT_PCB_FOOTPRINT))
        return SelectionInfo(textboxes=tbs, pads=pads, shapes=shapes,
                             footprints=footprints)

    @staticmethod
    def _pad_side_from_footprint(fp) -> str | None:
        """Return 'back'/'front' from a footprint instance's own layer.

        A footprint flipped to B.Cu keeps its pad definitions on F.Cu, so the
        pad's copper layers alone cannot tell which side the *component* is on.
        The footprint's placement layer is authoritative for label silkscreen.
        """
        try:
            return "back" if _is_back_layer(fp.layer) else "front"
        except Exception:
            return None

    @staticmethod
    def _pad_key(pad) -> tuple:
        """Stable identity for a pad, used to dedupe direct vs footprint pads."""
        pid = getattr(getattr(pad, "id", None), "value", "") or ""
        if pid:
            return ("id", pid)
        return ("pos", getattr(pad, "number", ""),
                getattr(getattr(pad, "position", None), "x", 0),
                getattr(getattr(pad, "position", None), "y", 0))

    def expand_pads(self, board, sel: SelectionInfo | None = None) -> tuple[list, dict, dict]:
        """Collect all pads to label from the current selection.

        Directly selected pads are kept first.  Every selected footprint is then
        expanded into *all* of its pads so selecting a single component labels
        the whole package.  Pads are de-duplicated by id so a pad selected both
        directly and through its footprint is only labelled once.

        Returns ``(pads, footprint_bbox_by_pad_key, side_by_pad_key)``.  The bbox
        map lets auto placement point labels away from the footprint body even
        when the footprint pads do not carry a usable ``parent`` reference.  The
        side map records the footprint's placement layer ('front'/'back') so a
        bottom-side footprint gets B.SilkS labels even though its pad
        definitions still nominally sit on F.Cu.
        """
        sel = sel or self.get_selection(board)
        pads: list = []
        keys: set = set()
        sides: dict = {}
        for pad in sel.pads:
            key = self._pad_key(pad)
            if key in keys:
                continue
            keys.add(key)
            pads.append(pad)

        fp_bboxes: dict = {}
        for fp in sel.footprints:
            side = self._pad_side_from_footprint(fp)
            try:
                fp_box = board.get_item_bounding_box([fp])
                fp_box_mm = _box_to_mm(fp_box[0]) if fp_box and fp_box[0] else None
            except Exception:
                fp_box_mm = None
            try:
                fp_pads = list(fp.definition.pads)
            except Exception:
                fp_pads = []
            for pad in fp_pads:
                key = self._pad_key(pad)
                if key in keys:
                    continue
                keys.add(key)
                pads.append(pad)
                # Only back-side footprints need an override.  Front-side pads
                # keep their normal copper-layer detection, which also avoids
                # clobbering a directly-selected pad that was deduped here.
                if side == "back":
                    sides[key] = side
                if fp_box_mm is not None:
                    fp_bboxes[key] = fp_box_mm
        return pads, fp_bboxes, sides

    @staticmethod
    def textbox_to_labelbox(tb) -> LabelBox:
        x0 = nm_to_mm(min(tb.top_left.x, tb.bottom_right.x))
        x1 = nm_to_mm(max(tb.top_left.x, tb.bottom_right.x))
        y0 = nm_to_mm(min(tb.top_left.y, tb.bottom_right.y))
        y1 = nm_to_mm(max(tb.top_left.y, tb.bottom_right.y))
        cx = (x0 + x1) / 2.0
        cy = (y0 + y1) / 2.0
        angle = float(tb.attributes.angle)
        return LabelBox(
            cx=cx, cy=cy, width=max(0.5, x1 - x0), height=max(0.5, y1 - y0),
            text=tb.value or "", angle=angle,
            layer=layer_name(tb.layer),
            mirrored=bool(tb.attributes.mirrored),
        )

    @staticmethod
    def _text_attributes(labelbox: LabelBox, style: LabelStyle):
        attrs = base_types_pb2.TextAttributes()
        attrs.size.CopyFrom(Vector2.from_xy_mm(style.text_height, style.text_height).proto)
        attrs.stroke_width.value_nm = mm_to_nm(style.stroke_width)
        attrs.horizontal_alignment = enums_pb2.HA_CENTER
        attrs.vertical_alignment = enums_pb2.VA_CENTER
        attrs.angle.value_degrees = float(labelbox.angle)
        attrs.mirrored = bool(labelbox.mirrored)
        return attrs

    def build_textbox_item(self, labelbox: LabelBox, style: LabelStyle):
        """Build a ``BoardTextBox`` wrapper ready for ``board.create_items``."""
        from kipy.board_types import BoardTextBox
        proto = board_types_pb2.BoardTextBox()
        proto.layer = layer_value(labelbox.layer)
        # Native knockout text box: fills its rectangle with silk and cuts out
        # the glyphs; it is the editable text layer of the finished label.
        # Inward caps (notch/chamfer) cut into the ends, so inset the text box
        # past the cut; otherwise its silk fill would hide the cut-out.  The
        # frame's hole uses the same rect, so fill and hole stay aligned.
        tx0, ty0, tx1, ty1 = knockout_text_rect(labelbox, style)
        proto.textbox.top_left.CopyFrom(
            Vector2.from_xy_mm(tx0, ty0).proto)
        proto.textbox.bottom_right.CopyFrom(
            Vector2.from_xy_mm(tx1, ty1).proto)
        proto.textbox.text = labelbox.text
        proto.textbox.attributes.CopyFrom(self._text_attributes(labelbox, style))
        margin = mm_to_nm(0.05)
        proto.textbox.margin_left.value_nm = margin
        proto.textbox.margin_right.value_nm = margin
        proto.textbox.margin_top.value_nm = margin
        proto.textbox.margin_bottom.value_nm = margin
        # True reverse video: KiCad fills the text box with silkscreen ink and
        # punches the glyphs out (evenodd path), exposing the board underneath.
        # The decorative frame polygon sits behind it and is hollow in the
        # middle, so the punched-out glyphs reveal board colour, not ink.
        proto.knockout = True
        proto.textbox.border_enabled = False
        set_tag(proto)
        return BoardTextBox(proto=proto)

    def build_outline_text_item(self, labelbox: LabelBox, style: LabelStyle):
        """Editable plain text placed inside an unfilled decorative outline."""
        from kipy.board_types import BoardText
        proto = board_types_pb2.BoardText()
        proto.layer = layer_value(labelbox.layer)
        proto.text.position.CopyFrom(Vector2.from_xy_mm(labelbox.cx, labelbox.cy).proto)
        proto.text.text = labelbox.text
        proto.text.attributes.CopyFrom(self._text_attributes(labelbox, style))
        proto.knockout = False
        set_tag(proto)
        return BoardText(proto=proto)

    def build_polygon_item(self, points_mm: Sequence[tuple[float, float]],
                           layer: str, filled: bool, stroke_mm: float,
                           owner_id: str = "",
                           holes_mm: Sequence[Sequence[tuple[float, float]]] | None = None):
        """Build a ``BoardPolygon`` wrapper from world-coordinate points (mm)."""
        from kipy.board_types import BoardPolygon
        from kipy.geometry import PolyLine, PolyLineNode, PolygonWithHoles
        if len(points_mm) < 3:
            return None
        poly = BoardPolygon()
        poly.layer = layer_value(layer)
        poly.attributes.fill.filled = bool(filled)
        poly.attributes.stroke.width = mm_to_nm(max(0.01, stroke_mm))
        outline = PolyLine()
        outline.closed = True
        for x, y in points_mm:
            outline.append(PolyLineNode.from_point(Vector2.from_xy_mm(x, y)))
        pwh = PolygonWithHoles()
        pwh.outline = outline
        for hole_mm in holes_mm or []:
            hole = PolyLine()
            hole.closed = True
            for x, y in hole_mm:
                hole.append(PolyLineNode.from_point(Vector2.from_xy_mm(x, y)))
            pwh.add_hole(hole)
        poly.polygons.append(pwh)
        set_tag(poly.proto, "cap" if filled else "outline")
        if owner_id:
            set_owner(poly.proto, owner_id)
        return poly

    def build_group_item(self, name: str, items: Sequence):
        from kipy.board_types import Group
        group = Group()
        # kipy's Group.name is read-only; populate the underlying proto directly.
        group._proto.name = name
        group.items = list(items)
        return group

    def _commit(self, board, message: str, fn: Callable):
        commit = board.begin_commit()
        try:
            result = fn()
            board.push_commit(commit, message)
            return result
        except Exception:
            try:
                board.drop_commit(commit)
            except Exception:
                pass
            raise

    @staticmethod
    def _stale_decorations(board, owner_id: str):
        """Find caps/groups previously created for ``owner_id``.

        KiCad does not always round-trip the second custom property used for
        ownership, so group membership is the reliable source of truth.
        """
        stale_shapes: list = []
        stale_groups: list = []
        try:
            for group in board.get_groups():
                if not str(getattr(group, "name", "")).startswith("SilkLabel:"):
                    continue
                members = list(getattr(group, "items", []))
                if not any(getattr(it, "id", None) and it.id.value == owner_id
                           for it in members):
                    continue
                stale_groups.append(group)
                for it in members:
                    if it is None or not hasattr(it, "_proto"):
                        continue
                    if get_property(it._proto, PLUGIN_TAG).startswith("cap"):
                        stale_shapes.append(it)
        except Exception:
            pass
        try:
            for shape in board.get_shapes():
                if (get_property(shape._proto, PLUGIN_TAG).startswith("cap")
                        and get_property(shape._proto, OWNER_PROPERTY) == owner_id
                        and shape not in stale_shapes):
                    stale_shapes.append(shape)
        except Exception:
            pass
        return stale_shapes, stale_groups

    def decorate_textbox(self, tb, style: LabelStyle) -> int:
        """Add editable cap polygons to a selected knockout text box."""
        style.validate()
        if style.mode != "knockout":
            raise ValueError("美化已有文本框需要「反显填充」模式；线框轮廓模式请用于「从焊盘生成」")
        board = self.session.get_board()
        box = self.textbox_to_labelbox(tb)
        # Generate caps for the *painted* rectangle (border stroke extends the
        # declared box by half its width on every side), not the proto corners.
        e = textbox_render_expansion_mm(tb)
        if e > 0:
            box = LabelBox(
                cx=box.cx, cy=box.cy,
                width=box.width + 2.0 * e, height=box.height + 2.0 * e,
                text=box.text, angle=box.angle, layer=box.layer,
                mirrored=box.mirrored,
            )
        frame = knockout_frame(box, style)
        if frame is None:
            return 0
        outline, hole = frame
        owner_id = tb.id.value
        # Clone the original textbox so its position, size, stroke, margins,
        # layer and text are preserved exactly.  Clearing the UUID lets KiCad
        # assign a fresh id when we recreate it above the frame.  Keep the
        # native knockout flag ON: KiCad then fills the box with silk and cuts
        # the glyphs out.  The frame polygon behind it is hollow in the middle,
        # so those cut-outs reveal the board colour = true reverse video.
        tb_proto = copy.deepcopy(tb._proto)
        tb_proto.ClearField("id")
        tb_proto.knockout = True
        # The decorative frame already provides the outline; suppress the
        # textbox's own border line so it cannot draw a square inside the caps.
        tb_proto.textbox.border_enabled = False
        # Inward caps (notch/chamfer) need the knockout text box pulled back
        # from the cut end, otherwise its silk fill covers the cut-out.  Set
        # the corners from the painted rectangle's inset so fill and the
        # frame's hole stay aligned.
        tx0, ty0, tx1, ty1 = knockout_text_rect(box, style)
        tb_proto.textbox.top_left.CopyFrom(
            Vector2.from_xy_mm(tx0, ty0).proto)
        tb_proto.textbox.bottom_right.CopyFrom(
            Vector2.from_xy_mm(tx1, ty1).proto)

        def _apply():
            # Re-decorating must replace, not stack on top of, the previous
            # decoration.  Group membership is the reliable ownership signal.
            stale_shapes, stale_groups = self._stale_decorations(board, owner_id)
            if stale_shapes:
                board.remove_items(stale_shapes)
            if stale_groups:
                try:
                    board.remove_items(stale_groups)
                except Exception:
                    pass

            from kipy.board_types import BoardTextBox
            # ONE filled polygon with a hole: caps + top/bottom borders are a
            # single outline, hollow in the middle.  The knockout textbox is
            # created on top: it fills the middle with silk and cuts the glyphs
            # out, so the hollow reveals board colour = true reverse video.
            poly = self.build_polygon_item(outline, box.layer, True, 0.01,
                                           owner_id, holes_mm=[hole])
            new_tb = BoardTextBox(proto=tb_proto)
            created = list(board.create_items([it for it in (poly, new_tb)
                                               if it is not None]))
            try:
                board.remove_items([tb])
            except Exception:
                pass
            if style.use_group and created:
                try:
                    group = self.build_group_item(
                        f"SilkLabel: {box.text or 'Text'}", created)
                    board.create_items([group])
                except Exception:
                    pass  # grouping is a convenience; decoration itself succeeded
            return 1 if poly is not None else 0

        return self._commit(board, "Silkscreen label caps", _apply)

    def clear_decorations(self, textboxes: Sequence, shapes: Sequence) -> int:
        """Remove cap polygons previously generated for the selected text boxes."""
        board = self.session.get_board()
        owner_ids = {tb.id.value for tb in textboxes}
        to_delete: list = []
        groups_to_delete: list = []
        if owner_ids:
            for owner_id in owner_ids:
                stale_shapes, stale_groups = self._stale_decorations(board, owner_id)
                for it in stale_shapes:
                    if it not in to_delete:
                        to_delete.append(it)
                for grp in stale_groups:
                    if grp not in groups_to_delete:
                        groups_to_delete.append(grp)
        else:
            for shape in board.get_shapes():
                if get_property(shape._proto, PLUGIN_TAG).startswith("cap"):
                    to_delete.append(shape)
            for group in board.get_groups():
                if str(getattr(group, "name", "")).startswith("SilkLabel:"):
                    groups_to_delete.append(group)
        if not to_delete and not groups_to_delete:
            return 0

        def _apply():
            if to_delete:
                board.remove_items(to_delete)
            if groups_to_delete:
                try:
                    board.remove_items(groups_to_delete)
                except Exception:
                    pass

        self._commit(board, "Clear silkscreen label caps", _apply)
        return len(to_delete)

    def _pad_infos(self, pads: Sequence, board,
                   footprint_bboxes: dict | None = None,
                   pad_sides: dict | None = None) -> list[PadInfo]:
        if not pads:
            return []
        footprint_bboxes = footprint_bboxes or {}
        pad_sides = pad_sides or {}
        boxes = board.get_item_bounding_box(list(pads))
        parent_ids = []
        for pad in pads:
            pid = pad.parent
            if pid and pid.value not in parent_ids:
                parent_ids.append(pid.value)
        # Parent footprints are used only for their bounding box (auto placement
        # points labels away from the component body).  The silkscreen side is
        # decided purely by each pad's copper layer -- see the loop below.
        fp_boxes = {}
        if parent_ids:
            try:
                ids = []
                for value in parent_ids:
                    kiid = base_types_pb2.KIID()
                    kiid.value = value
                    ids.append(kiid)
                parents = list(board.get_items_by_id(ids))
                if parents:
                    try:
                        fp_bboxes = board.get_item_bounding_box(parents)
                        for parent, box in zip(parents, fp_bboxes):
                            pkey = getattr(getattr(parent, "id", None), "value", "")
                            if box is not None:
                                fp_boxes[pkey] = _box_to_mm(box)
                    except Exception:
                        fp_boxes = {}
            except Exception:
                fp_boxes = {}
        board_box = self.session.board_bbox(board)
        result: list[PadInfo] = []
        for pad, box in zip(pads, boxes):
            if box is None:
                continue
            x0, y0, x1, y1 = _box_to_mm(box)
            pid = pad.parent.value if pad.parent else ""
            # Decide the silkscreen side STRICTLY from the pad's own copper
            # layer -- never from the footprint's placement layer.  The user
            # explicitly wants "根据焊盘所在层判断" (per-pad layer), so a
            # footprint is not consulted at all here:
            #   - only B.Cu      -> back  (B.SilkS)
            #   - only F.Cu      -> front (F.SilkS)
            #   - F.Cu + B.Cu    -> dual_sided (a label on each silk side)
            back = False
            dual_sided = False
            # KiCad 11 exposes two DIFFERENT things on a pad stack:
            #   padstack.layers        -> the layers the pad is actually on
            #                             (front SMD=[F.Cu], back SMD=[B.Cu],
            #                              through-hole=[F.Cu, B.Cu]).
            #   padstack.copper_layers -> the shape definition of each copper
            #                             layer; for the common PST_NORMAL
            #                             stack this is ALWAYS [F.Cu], even for
            #                             a back-side or through-hole pad.
            # Reading copper_layers made every pad look front-side, so all
            # labels landed on F.SilkS.  Use the authoritative `layers` field
            # first, and only fall back to copper_layers for mock/legacy data
            # that has no `layers` attribute.
            cu_layers: set[str] = set()
            try:
                for l in pad.padstack.layers:
                    name = board_types_pb2.BoardLayer.Name(int(l))
                    if name.startswith("BL_") and name.endswith("_Cu"):
                        cu_layers.add(name)
            except Exception:
                pass
            if not cu_layers:
                try:
                    for l in pad.padstack.copper_layers:
                        name = board_types_pb2.BoardLayer.Name(int(l.layer))
                        if name.startswith("BL_") and name.endswith("_Cu"):
                            cu_layers.add(name)
                except Exception:
                    pass
            has_f = "BL_F_Cu" in cu_layers
            has_b = "BL_B_Cu" in cu_layers
            if has_f and has_b:
                dual_sided = True
            elif has_b:
                back = True
            # has_f only -> front (back stays False)
            # Footprint-derived pads may not carry a usable parent id; fall
            # back to the bbox captured when the footprint was expanded.
            fp_box = fp_boxes.get(pid) or footprint_bboxes.get(self._pad_key(pad))
            result.append(PadInfo(
                x=(x0 + x1) / 2.0, y=(y0 + y1) / 2.0,
                net=pad.net.name or "", number=pad.number or "",
                bbox=(x0, y0, x1, y1), back_copper=back,
                dual_sided=dual_sided,
                footprint_bbox=fp_box,
                board_bbox=board_box,
            ))
        return result

    def preview_texts(self, style: LabelStyle,
                      lang: str | None = None) -> tuple[list[str], str]:
        """Return (label texts, source description) for the live GUI preview.

        Selection priority: knockout/text boxes -> pads (using the exact net-label
        planning logic so the preview matches generation) -> plain PCB text ->
        configured sample text.  ``lang`` localizes the source description.
        """
        lang = lang or i18n.LANG_ZH

        def _src(key: str) -> str:
            return i18n.tr(key, lang)

        board = self.session.get_board()
        sel = self.get_selection(board)

        if sel.textboxes:
            texts = [str(getattr(tb, "value", "") or "").strip() for tb in sel.textboxes]
            texts = [t for t in texts if t][:8]
            if texts:
                return texts, _src("src_textboxes")

        # Directly selected pads and pads expanded from selected footprints.
        pads, fp_bboxes, fp_sides = self.expand_pads(board, sel)
        if pads:
            source = _src("src_pads")
            if sel.footprints and not sel.pads:
                source = _src("src_fp_pads")
            elif sel.footprints:
                source = _src("src_pads_fp")
            try:
                pad_infos = self._pad_infos(pads, board, fp_bboxes, fp_sides)
                plan = plan_pad_labels(pad_infos, self.session.text_extents_fn(style), style)
                if plan.labels:
                    return [lb.text for lb in plan.labels][:8], source
                return [], source + _src("src_no_labels")
            except Exception:
                names = []
                for pad in pads:
                    net = getattr(getattr(pad, "net", None), "name", "") or ""
                    number = getattr(pad, "number", "") or ""
                    value = net or (number if style.empty_net == "pad_number"
                                    else ("NC" if style.empty_net == "NC" else ""))
                    if value:
                        names.append(value)
                return names[:8], source

        try:
            texts = [str(getattr(t, "value", "") or "").strip()
                     for t in board.get_selection(types=enums_pb2.KOT_PCB_TEXT)]
            texts = [t for t in texts if t][:8]
            if texts:
                return texts, _src("src_text")
        except Exception:
            pass

        return [style.sample_text or "GPIO_12"], _src("sample_source")

    def generate_from_pads(self, style: LabelStyle) -> PlacementResult:
        """Create net-name labels for selected pads and all pads of selected footprints."""
        style.validate()
        board = self.session.get_board()
        sel = self.get_selection(board)
        pads, fp_bboxes, fp_sides = self.expand_pads(board, sel)
        if not pads:
            raise ValueError("请先在 PCB 编辑器中多选焊盘（按住 Shift 点选或框选），"
                             "或选中一个或多个封装（将对其所有焊盘放置标签），再执行生成")
        pad_infos = self._pad_infos(pads, board, fp_bboxes, fp_sides)
        extents_fn = self.session.text_extents_fn(style)
        plan = plan_pad_labels(pad_infos, extents_fn, style)
        if not plan.labels:
            return plan

        def _apply():
            created_all = 0
            for labelbox in plan.labels:
                items = []
                if style.mode == "knockout":
                    frame = knockout_frame(labelbox, style)
                    if frame is not None:
                        outline, hole = frame
                        poly = self.build_polygon_item(
                            outline, labelbox.layer, True, 0.01,
                            holes_mm=[hole])
                        if poly:
                            items.append(poly)
                    # Editable knockout textbox on top: fills the hollow middle
                    # with silk and cuts the glyphs out for reverse video.
                    items.append(self.build_textbox_item(labelbox, style))
                else:
                    items.append(self.build_outline_text_item(labelbox, style))
                    perim = outline_perimeter(labelbox, style)
                    outline = self.build_polygon_item(perim, labelbox.layer, False, style.border_width)
                    if outline:
                        items.append(outline)
                created = list(board.create_items(items))
                created_all += len(created)
                if style.use_group and created:
                    try:
                        group = self.build_group_item(f"SilkLabel: {labelbox.text}", created)
                        board.create_items([group])
                    except Exception:
                        pass
            return created_all

        plan.created = self._commit(board, "Generate silkscreen net labels", _apply)
        return plan
