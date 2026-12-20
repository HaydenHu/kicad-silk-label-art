"""Mock-based tests for selecting a footprint and labelling all its pads.

No live KiCad IPC connection is needed: we stub out the board/selection/pad
objects that ``LabelController.expand_pads`` touches.
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from silk_ipc import LabelController, SelectionInfo, _is_back_layer  # noqa: E402
from kipy.proto.board import board_types_pb2  # noqa: E402
from cap_geometry import PadInfo, plan_pad_labels  # noqa: E402


class _Id:
    def __init__(self, value):
        self.value = value


class _Pos:
    def __init__(self, x, y):
        self.x, self.y = x, y


class _Net:
    def __init__(self, name):
        self.name = name


class _Pad:
    def __init__(self, pid, number, x=0.0, y=0.0, net=""):
        self.id = _Id(pid)
        self.number = number
        self.position = _Pos(x, y)
        self.net = _Net(net)
        self.parent = None


class _Footprint:
    def __init__(self, pads, layer=None):
        self.id = _Id("fp-1")
        self.layer = (board_types_pb2.BoardLayer.Value("BL_F_Cu")
                      if layer is None else layer)
        self.definition = type("Def", (), {"pads": pads})()


class _Board:
    def __init__(self, selected_pads, selected_fps):
        self.sel = {
            "pad": selected_pads,
            "footprint": selected_fps,
        }
        self.bbox_calls = []

    def get_selection(self, types=None):
        key = {t for t in types} if types else set()
        out = []
        if "pad" in key or not key:
            out += self.sel.get("pad", [])
        if "footprint" in key or not key:
            out += self.sel.get("footprint", [])
        return out

    def get_item_bounding_box(self, items):
        self.bbox_calls.append(list(items))
        return [None for _ in items]


class _Controller(LabelController):
    """Controller with get_selection wired to a fake board (no KiCad session)."""

    def __init__(self, board):
        self.board = board

    def get_selection(self, board=None):
        return SelectionInfo(
            pads=list(self.board.sel.get("pad", [])),
            footprints=list(self.board.sel.get("footprint", [])),
        )


class TestFootprintExpansion(unittest.TestCase):
    def setUp(self):
        self.p1 = _Pad("p1", "1", 1.0, 1.0, "GND")
        self.p2 = _Pad("p2", "2", 3.0, 1.0, "+3V3")
        self.p3 = _Pad("p3", "3", 5.0, 1.0, "SIG")

    def test_selecting_footprint_expands_all_its_pads(self):
        fp = _Footprint([self.p1, self.p2, self.p3])
        board = _Board([], [fp])
        ctrl = _Controller(board)
        pads, bboxes, sides = ctrl.expand_pads(board)
        self.assertEqual(len(pads), 3)
        self.assertEqual([p.id.value for p in pads], ["p1", "p2", "p3"])
        self.assertEqual(sides, {})  # front-side footprint records no override

    def test_direct_and_footprint_pads_are_deduplicated(self):
        # p1 selected directly AND via its footprint -> must appear once
        fp = _Footprint([self.p1, self.p2])
        board = _Board([self.p1], [fp])
        ctrl = _Controller(board)
        pads, _, _ = ctrl.expand_pads(board)
        self.assertEqual(len(pads), 2)
        self.assertEqual([p.id.value for p in pads], ["p1", "p2"])

    def test_multiple_footprints_expanded_without_duplicates(self):
        fp_a = _Footprint([self.p1, self.p2])
        fp_b = _Footprint([self.p2, self.p3])  # p2 shared (simulate overlap)
        board = _Board([], [fp_a, fp_b])
        ctrl = _Controller(board)
        pads, _, _ = ctrl.expand_pads(board)
        self.assertEqual([p.id.value for p in pads], ["p1", "p2", "p3"])

    def test_selection_info_defaults_include_footprints(self):
        sel = SelectionInfo()
        self.assertEqual(sel.footprints, [])

    def test_pad_key_prefers_id(self):
        key = _Controller._pad_key(self.p1)
        self.assertEqual(key, ("id", "p1"))

    def test_back_side_footprint_marks_all_pads_back(self):
        """A footprint on B.Cu must tag all its pads as back-side."""
        b_cu = board_types_pb2.BoardLayer.Value("BL_B_Cu")
        fp = _Footprint([self.p1, self.p2, self.p3], layer=b_cu)
        board = _Board([], [fp])
        ctrl = _Controller(board)
        pads, _, sides = ctrl.expand_pads(board)
        self.assertEqual(len(pads), 3)
        self.assertEqual(set(sides.values()), {"back"})
        self.assertEqual(set(sides.keys()),
                         {("id", "p1"), ("id", "p2"), ("id", "p3")})

    def test_front_side_footprint_does_not_override(self):
        f_cu = board_types_pb2.BoardLayer.Value("BL_F_Cu")
        fp = _Footprint([self.p1], layer=f_cu)
        board = _Board([], [fp])
        ctrl = _Controller(board)
        _, _, sides = ctrl.expand_pads(board)
        self.assertEqual(sides, {})

    def test_is_back_layer_helper(self):
        self.assertTrue(_is_back_layer(board_types_pb2.BoardLayer.Value("BL_B_Cu")))
        self.assertFalse(_is_back_layer(board_types_pb2.BoardLayer.Value("BL_F_Cu")))

    def test_parent_footprint_layer_is_ignored(self):
        """The silkscreen side is decided by the pad's own copper layer only.

        The parent footprint's placement layer must NOT influence the decision
        ("不根据封装判断，而是根据焊盘所在层判断").  These mock pads carry no
        copper info, so they default to front regardless of the parent layer.
        """
        from silk_ipc import LabelController as LC

        b_cu = board_types_pb2.BoardLayer.Value("BL_B_Cu")

        class _Vec:
            def __init__(self, x, y):
                self.x, self.y = x, y

        class _Box:
            def __init__(self, x, y):
                self.pos = _Vec(x, y)
                self.size = _Vec(1_000_000, 1_000_000)

        class _ParentFp:
            def __init__(self, val, layer):
                self.id = _Id(val)
                self.layer = layer

        class _PadWithParent(_Pad):
            def __init__(self, pid, number, parent_id, x, y, net):
                super().__init__(pid, number, x, y, net)
                self.parent = _Id(parent_id)
                # No padstack -> copper-only detection says "front".

        class _BoardWithParent(_Board):
            def __init__(self, pads, parent_layer):
                super().__init__(pads, [])
                self.parent_layer = parent_layer
                self.parents = {}

            def get_items_by_id(self, ids):
                return [self.parents.get(i.value) for i in ids
                        if i.value in self.parents]

            def get_item_bounding_box(self, items):
                out = []
                for p in items:
                    if hasattr(p, "position"):  # pad
                        out.append(_Box(int(p.position.x * NM), int(p.position.y * NM)))
                    else:  # footprint parent
                        out.append(_Box(0, 0))
                return out

        NM = 1_000_000
        pad = _PadWithParent("p1", "1", "fp-back", 1.0, 1.0, "GND")
        board = _BoardWithParent([pad], b_cu)
        board.parents["fp-back"] = _ParentFp("fp-back", b_cu)

        class _Session:
            def board_bbox(self, b):
                return (0.0, 0.0, 10.0, 10.0)

        ctrl = LC.__new__(LC)
        ctrl.session = _Session()
        # Parent footprint on B.Cu, pad has no copper info -> default front
        # (footprint layer is deliberately ignored).
        infos = ctrl._pad_infos([pad], board)
        self.assertEqual(len(infos), 1)
        self.assertFalse(infos[0].back_copper)

        # Same pad, parent footprint on F.Cu -> still front (layer ignored).
        f_cu = board_types_pb2.BoardLayer.Value("BL_F_Cu")
        board.parents["fp-back"] = _ParentFp("fp-back", f_cu)
        infos = ctrl._pad_infos([pad], board)
        self.assertFalse(infos[0].back_copper)

    def test_plan_puts_back_side_pads_on_b_silkscreen(self):
        """The side override from a bottom footprint drives B.SilkS labels."""
        from cap_geometry import LAYER_AUTO, LAYER_BACK, LabelStyle
        infos = [
            PadInfo(x=1.0, y=1.0, net="A", number="1",
                    bbox=(0.5, 0.5, 1.5, 1.5), back_copper=True),
            PadInfo(x=3.0, y=1.0, net="B", number="2",
                    bbox=(2.5, 0.5, 3.5, 1.5), back_copper=True),
        ]
        style = LabelStyle(layer_mode=LAYER_AUTO)
        plan = plan_pad_labels(infos, lambda t: (len(t) * 0.75, 1.45), style)
        self.assertEqual(len(plan.labels), 2)
        self.assertTrue(all(lb.layer == LAYER_BACK for lb in plan.labels))
        self.assertTrue(all(lb.mirrored for lb in plan.labels))


class TestPerPadCopperLayerAuthority(unittest.TestCase):
    """Each pad's own copper layer decides its silk side, not the footprint's.

    Regression: parent footprint layer used to unconditionally override the
    copper-based decision, collapsing pads from different layers onto one side.
    """

    F = board_types_pb2.BoardLayer.Value("BL_F_Cu")
    B = board_types_pb2.BoardLayer.Value("BL_B_Cu")

    class _CuLayer:
        def __init__(self, layer):
            self.layer = layer

    class _PadStack:
        def __init__(self, layers):
            self.copper_layers = [TestPerPadCopperLayerAuthority._CuLayer(l) for l in layers]

    class _PadWithCu(_Pad):
        def __init__(self, pid, layers, parent_id="fp-1"):
            super().__init__(pid, pid, 1.0, 1.0, "NET_" + pid)
            self.padstack = TestPerPadCopperLayerAuthority._PadStack(layers)
            self.parent = _Id(parent_id)

    class _Box:
        def __init__(self):
            self.pos = _Pos(1_000_000, 1_000_000)
            self.size = _Pos(1_000_000, 1_000_000)

    class _BoardCu(_Board):
        def get_item_bounding_box(self, items):
            return [TestPerPadCopperLayerAuthority._Box() for _ in items]

        def get_items_by_id(self, ids):
            return []  # no parent footprint layer available

    class _Session:
        def board_bbox(self, b):
            return (0.0, 0.0, 10.0, 10.0)

    def _infos(self, pads):
        c = LabelController.__new__(LabelController)
        c.session = self._Session()
        return c._pad_infos(pads, self._BoardCu([], []))

    def test_pure_front_pad_on_front_footprint_is_front(self):
        infos = self._infos([self._PadWithCu("p1", [self.F])])
        self.assertFalse(infos[0].back_copper)

    def test_pure_back_pad_on_front_footprint_is_back(self):
        # pad copper says B.Cu even though footprint would be F.Cu
        infos = self._infos([self._PadWithCu("p2", [self.B])])
        self.assertTrue(infos[0].back_copper)

    def test_dual_copper_pad_is_dual_sided(self):
        infos = self._infos([self._PadWithCu("p3", [self.F, self.B])])
        self.assertTrue(infos[0].dual_sided)

    def test_mixed_pads_keep_their_own_sides(self):
        pads = [
            self._PadWithCu("p1", [self.F]),
            self._PadWithCu("p2", [self.B]),
            self._PadWithCu("p3", [self.F, self.B]),
        ]
        infos = self._infos(pads)
        self.assertEqual([i.back_copper for i in infos], [False, True, False])
        self.assertEqual([i.dual_sided for i in infos], [False, False, True])


class TestRealKipyPadLayers(unittest.TestCase):
    """Regression for the真实 kipy Pad field mix-up.

    A real KiCad 11 ``PadStack`` reports the pad's actual side through
    ``padstack.layers`` (back SMD -> [B_Cu], through-hole -> [F_Cu, B_Cu]).
    Its ``padstack.copper_layers`` is a shape template that, for the common
    PST_NORMAL stack, is ALWAYS [F_Cu] regardless of side.  The old code read
    copper_layers, so every pad was treated as front-side and all labels were
    placed on F.SilkS.  These tests build real kipy Pad objects to guarantee
    the authoritative ``layers`` field is used.
    """

    F = board_types_pb2.BoardLayer.Value("BL_F_Cu")
    B = board_types_pb2.BoardLayer.Value("BL_B_Cu")

    class _Box:
        def __init__(self):
            self.pos = _Pos(1_000_000, 1_000_000)
            self.size = _Pos(1_000_000, 1_000_000)

    class _Board(_Board):
        def get_item_bounding_box(self, items):
            return [TestRealKipyPadLayers._Box() for _ in items]

        def get_items_by_id(self, ids):
            return []

    class _Session:
        def board_bbox(self, b):
            return (0.0, 0.0, 10.0, 10.0)

    def _real_pad(self, layers, net="NET1", number="1"):
        from kipy.board_types import Pad as RealPad
        p = RealPad()
        p.padstack.type = board_types_pb2.PadStackType.PST_NORMAL
        p.padstack.layers = layers
        p.number = number
        n = p.net
        n.name = net
        p.net = n
        return p

    def _infos(self, pads):
        c = LabelController.__new__(LabelController)
        c.session = self._Session()
        return c._pad_infos(pads, self._Board([], []))

    def _assert_copper_template_is_front(self, pad):
        # Sanity: the mock must reproduce the real quirk — copper_layers stays
        # [F_Cu], so a copper_layers-based decision would be wrong.
        names = [board_types_pb2.BoardLayer.Name(l.layer)
                 for l in pad.padstack.copper_layers]
        self.assertEqual(names, ["BL_F_Cu"])

    def test_real_back_smd_pad_goes_back(self):
        pad = self._real_pad([self.B])
        self._assert_copper_template_is_front(pad)
        info = self._infos([pad])[0]
        self.assertTrue(info.back_copper, "back SMD must be detected as back")
        self.assertFalse(info.dual_sided)

    def test_real_front_smd_pad_goes_front(self):
        pad = self._real_pad([self.F])
        info = self._infos([pad])[0]
        self.assertFalse(info.back_copper)
        self.assertFalse(info.dual_sided)

    def test_real_through_hole_pad_is_dual_sided(self):
        pad = self._real_pad([self.F, self.B])
        self._assert_copper_template_is_front(pad)
        info = self._infos([pad])[0]
        self.assertTrue(info.dual_sided, "through-hole pad must be dual-sided")

    def test_real_mixed_footprint_keeps_each_pad_side(self):
        pads = [
            self._real_pad([self.F], "FNET", "1"),
            self._real_pad([self.B], "BNET", "2"),
            self._real_pad([self.F, self.B], "TNET", "3"),
        ]
        infos = self._infos(pads)
        self.assertEqual([i.back_copper for i in infos], [False, True, False])
        self.assertEqual([i.dual_sided for i in infos], [False, False, True])
        # And the plan must actually emit F.SilkS + B.SilkS labels for the
        # dual-sided pad in auto mode.
        from cap_geometry import LAYER_AUTO, LAYER_BACK, LAYER_FRONT, LabelStyle
        plan = plan_pad_labels(infos, lambda t: (len(t) * 0.75, 1.45),
                               LabelStyle(layer_mode=LAYER_AUTO))
        self.assertIn(LAYER_FRONT, [lb.layer for lb in plan.labels])
        self.assertIn(LAYER_BACK, [lb.layer for lb in plan.labels])


if __name__ == "__main__":
    unittest.main()
