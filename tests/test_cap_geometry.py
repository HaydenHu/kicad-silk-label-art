"""Pure-logic unit tests for cap geometry and auto placement (no KiCad needed)."""

from __future__ import annotations

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cap_geometry import (
    DIR_BOTTOM, DIR_TOP, KNOCKOUT_CAPS, OUTLINE_CAPS, LAYER_FRONT, LAYER_BACK,
    LAYER_AUTO, LAYER_BOTH, INWARD_CAPS, CAP_GLYPH,
    LabelBox, LabelStyle, PadInfo, cap_anchors, cap_display_names, cap_reach_mm,
    knockout_cap_polygons, knockout_frame, knockout_text_rect, outline_perimeter,
    plan_pad_labels, rotate_pt,
)


def _extents(text):
    return (max(0.8, len(text) * 0.75), 1.45)


class TestCapDisplayNames(unittest.TestCase):
    """Direction glyphs appended to dropdown labels (display only)."""

    def test_flat_bracket_left_right(self):
        left = cap_display_names(KNOCKOUT_CAPS, "left")
        right = cap_display_names(KNOCKOUT_CAPS, "right")
        keys = list(KNOCKOUT_CAPS.keys())
        flat_i = keys.index("flat")
        self.assertTrue(left[flat_i].endswith("["))
        self.assertTrue(right[flat_i].endswith("]"))

    def test_notch_arrow_left_right(self):
        left = cap_display_names(KNOCKOUT_CAPS, "left")
        right = cap_display_names(KNOCKOUT_CAPS, "right")
        keys = list(KNOCKOUT_CAPS.keys())
        notch_i = keys.index("notch")
        self.assertTrue(left[notch_i].endswith(">"))
        self.assertTrue(right[notch_i].endswith("<"))

    def test_glyphs_only_on_flat_and_notch(self):
        left = cap_display_names(KNOCKOUT_CAPS, "left")
        right = cap_display_names(KNOCKOUT_CAPS, "right")
        for i, key in enumerate(KNOCKOUT_CAPS):
            if key in CAP_GLYPH:
                self.assertNotEqual(left[i], right[i])
            else:
                self.assertEqual(left[i], right[i])
                self.assertEqual(left[i], KNOCKOUT_CAPS[key])

    def test_display_names_preserve_key_order(self):
        self.assertEqual(len(cap_display_names(OUTLINE_CAPS, "left")), len(OUTLINE_CAPS))
        self.assertEqual(len(cap_display_names(OUTLINE_CAPS, "right")), len(OUTLINE_CAPS))


class TestCaps(unittest.TestCase):
    def setUp(self):
        self.box = LabelBox(cx=50.0, cy=20.0, width=12.0, height=2.0, text="GND")

    def test_all_knockout_caps_produce_valid_polygons(self):
        for cap in KNOCKOUT_CAPS:
            style = LabelStyle(mode="knockout", cap_left=cap, cap_right=cap)
            polys = knockout_cap_polygons(self.box, style)
            if cap == "flat":
                self.assertEqual(polys, [])
            else:
                self.assertEqual(len(polys), 2)
                for pts in polys:
                    self.assertGreaterEqual(len(pts), 3)

    def test_all_outline_caps_produce_closed_simple_perimeter(self):
        for cap_left in OUTLINE_CAPS:
            for cap_right in OUTLINE_CAPS:
                style = LabelStyle(mode="outline", cap_left=cap_left, cap_right=cap_right)
                pts = outline_perimeter(self.box, style)
                self.assertGreaterEqual(len(pts), 4, (cap_left, cap_right))
                self.assertNotAlmostEqual(pts[0][0], pts[-1][0], places=6)
                # No consecutive duplicate vertices
                for a, b in zip(pts, pts[1:]):
                    self.assertGreater(math.hypot(a[0] - b[0], a[1] - b[1]), 1e-6)

    def test_triangle_extends_outward_on_both_ends(self):
        style = LabelStyle(mode="knockout", cap_left="triangle", cap_right="triangle",
                           depth_ratio=0.5)
        polys = knockout_cap_polygons(self.box, style)
        left, right = polys
        self.assertLess(min(p[0] for p in left), self.box.x0)
        self.assertGreater(max(p[0] for p in right), self.box.x1)
        self.assertAlmostEqual(max(p[0] for p in left), self.box.x0 + style.overlap)
        self.assertAlmostEqual(min(p[0] for p in right), self.box.x1 - style.overlap)

    def test_semicircle_radius_and_point_count(self):
        style = LabelStyle(mode="knockout", cap_left="semicircle", cap_right="flat",
                           segments=20, overlap=0.0, cap_length=0.0)
        left = knockout_cap_polygons(self.box, style)[0]
        self.assertEqual(len(left), 21)  # base top + 19 arc samples + base bottom
        # Legacy fallback (cap_length=0): circular arc, reach == h/2.
        self.assertAlmostEqual(min(p[0] for p in left), self.box.x0 - self.box.height / 2, places=6)
        self.assertAlmostEqual(min(p[1] for p in left), self.box.y0)
        self.assertAlmostEqual(max(p[1] for p in left), self.box.y1)

    def test_cap_length_shortens_both_ends_and_scales_styles(self):
        # Absolute cap_length governs reach independently of label height.
        self.box.height = 8.0  # much taller than the configured cap length
        style = LabelStyle(mode="knockout", cap_left="triangle", cap_right="triangle",
                           cap_length=0.5, overlap=0.0)
        left, right = knockout_cap_polygons(self.box, style)
        self.assertAlmostEqual(min(p[0] for p in left), self.box.x0 - 0.5, places=6)
        self.assertAlmostEqual(max(p[0] for p in right), self.box.x1 + 0.5, places=6)
        # Other styles scale from the same base.
        self.assertAlmostEqual(cap_reach_mm("pointed", 8.0, 0.5, 0.5), 1.0, places=6)
        self.assertAlmostEqual(cap_reach_mm("hexpoint", 8.0, 0.5, 0.5), 0.8, places=6)

    def test_cap_length_zero_falls_back_to_ratio(self):
        style = LabelStyle(mode="knockout", cap_left="triangle", cap_right="flat",
                           depth_ratio=0.5, cap_length=0.0, overlap=0.0)
        left = knockout_cap_polygons(self.box, style)[0]
        # Old behaviour: reach == height x depth_ratio (2.0 x 0.5 = 1.0).
        self.assertAlmostEqual(min(p[0] for p in left), self.box.x0 - 1.0, places=6)

    def test_cap_length_applies_to_semicircle_horizontally(self):
        style = LabelStyle(mode="knockout", cap_left="semicircle", cap_right="flat",
                           cap_length=0.4, segments=20, overlap=0.0)
        left = knockout_cap_polygons(self.box, style)[0]
        # Horizontal reach follows cap_length, vertical spans the full height.
        self.assertAlmostEqual(min(p[0] for p in left), self.box.x0 - 0.4, places=6)
        self.assertAlmostEqual(min(p[1] for p in left), self.box.y0, places=6)
        self.assertAlmostEqual(max(p[1] for p in left), self.box.y1, places=6)

    def test_negative_cap_length_rejected(self):
        style = LabelStyle(mode="knockout", cap_left="triangle", cap_right="flat",
                           cap_length=-0.1)
        with self.assertRaises(ValueError):
            style.validate()

    def test_rotation_preserves_length(self):
        center = (10.0, 10.0)
        pt = (20.0, 10.0)
        for angle in (0, 45, 90, 135, 180, 270):
            rot = rotate_pt(pt, angle, center)
            self.assertAlmostEqual(math.dist(pt, center), math.dist(rot, center), places=6)
        self.assertEqual(rotate_pt(pt, 90, center), (10.0, 0.0))

    def test_notch_is_inward(self):
        style = LabelStyle(mode="outline", cap_left="notch", cap_right="flat", depth_ratio=0.5)
        _, _, pts = cap_anchors(self.box.x0, self.box.y0, self.box.y1, "notch", "left",
                                depth_ratio=style.depth_ratio, overlap=0.0)
        self.assertGreater(pts[1][0], self.box.x0)

    def test_knockout_caps_join_box_corners_without_steps(self):
        """Every additive cap must meet the box exactly at its top/bottom corner."""
        for cap in KNOCKOUT_CAPS:
            if cap == "flat" or cap in INWARD_CAPS:
                continue  # inward caps deliberately cut inside the box
            style = LabelStyle(mode="knockout", cap_left=cap, cap_right=cap,
                               overlap=0.03)
            polys = knockout_cap_polygons(self.box, style)
            self.assertEqual(len(polys), 2)
            for poly in polys:
                side = "left" if sum(p[0] for p in poly) / len(poly) < self.box.cx else "right"
                edge = self.box.x0 if side == "left" else self.box.x1
                # First/last points are collinear overlap extensions inside the box.
                self.assertAlmostEqual(poly[0][1], self.box.y0, places=9)
                self.assertAlmostEqual(poly[-1][1], self.box.y1, places=9)
                # Visible outline leaves and returns to the exact box corners.
                self.assertAlmostEqual(poly[1][0], edge, places=9)
                self.assertAlmostEqual(poly[1][1], self.box.y0, places=9)
                self.assertAlmostEqual(poly[-2][0], edge, places=9)
                self.assertAlmostEqual(poly[-2][1], self.box.y1, places=9)

    def test_both_modes_share_same_cap_types(self):
        self.assertEqual(set(KNOCKOUT_CAPS), set(OUTLINE_CAPS))
        # Former knockout-only banner is gone; notch/chamfer now in both.
        self.assertNotIn("banner", KNOCKOUT_CAPS)
        self.assertIn("notch", KNOCKOUT_CAPS)
        self.assertIn("chamfer", KNOCKOUT_CAPS)

    def test_knockout_text_rect_insets_inward_caps(self):
        # Outward caps leave the box rectangle untouched.
        style = LabelStyle(mode="knockout", cap_left="triangle", cap_right="triangle",
                           cap_length=0.5)
        self.assertEqual(knockout_text_rect(self.box, style),
                         (self.box.x0, self.box.y0, self.box.x1, self.box.y1))
        # Notch/chamfer pull the text box back past the cut on that side.
        style = LabelStyle(mode="knockout", cap_left="notch", cap_right="chamfer",
                           cap_length=0.5)
        tx0, ty0, tx1, ty1 = knockout_text_rect(self.box, style)
        nd = cap_reach_mm("notch", self.box.height, style.depth_ratio, style.cap_length)
        cd = cap_reach_mm("chamfer", self.box.height, style.depth_ratio, style.cap_length)
        self.assertAlmostEqual(tx0, self.box.x0 + nd, places=6)
        self.assertAlmostEqual(tx1, self.box.x1 - cd, places=6)
        self.assertAlmostEqual(ty0, self.box.y0)
        self.assertAlmostEqual(ty1, self.box.y1)

    def test_knockout_frame_hole_follows_inset_for_inward_caps(self):
        style = LabelStyle(mode="knockout", cap_left="notch", cap_right="notch",
                           cap_length=0.5)
        outline, hole = knockout_frame(self.box, style)
        tx0, ty0, tx1, ty1 = knockout_text_rect(self.box, style)
        band = min(max(0.08, style.border_width + 0.02),
                   max(0.06, style.margin_y * 0.8))
        self.assertAlmostEqual(min(p[0] for p in hole), tx0 + band, places=6)
        self.assertAlmostEqual(max(p[0] for p in hole), tx1 - band, places=6)

    def test_knockout_frame_is_one_polygon_flush_with_caps_and_hole(self):
        style = LabelStyle(mode="knockout", cap_left="triangle", cap_right="triangle")
        frame = knockout_frame(self.box, style)
        self.assertIsNotNone(frame)
        outline, hole = frame
        # One closed ring: top/bottom borders and both caps share one outline.
        self.assertGreaterEqual(len(outline), 6)
        for a, b in zip(outline, outline[1:]):
            self.assertGreater(math.hypot(a[0] - b[0], a[1] - b[1]), 1e-9)
        self.assertGreater(math.hypot(outline[0][0] - outline[-1][0],
                                      outline[0][1] - outline[-1][1]), 1e-9)
        depth = cap_reach_mm("triangle", self.box.height,
                             style.depth_ratio, style.cap_length)
        self.assertAlmostEqual(min(p[0] for p in outline), self.box.x0 - depth, places=6)
        self.assertAlmostEqual(max(p[0] for p in outline), self.box.x1 + depth, places=6)
        # Borders are inward/flush: no outline point sits outside the caps.
        self.assertAlmostEqual(min(p[1] for p in outline), self.box.y0, places=6)
        self.assertAlmostEqual(max(p[1] for p in outline), self.box.y1, places=6)
        self.assertIn((self.box.x0, self.box.y0), outline)
        self.assertIn((self.box.x1, self.box.y1), outline)
        # The middle is empty; text sits in this hole.
        band = min(max(0.08, style.border_width + 0.02),
                   max(0.06, style.margin_y * 0.8))
        self.assertEqual(len(hole), 4)
        self.assertAlmostEqual(min(p[0] for p in hole), self.box.x0 + band, places=6)
        self.assertAlmostEqual(max(p[0] for p in hole), self.box.x1 - band, places=6)
        self.assertAlmostEqual(min(p[1] for p in hole), self.box.y0 + band, places=6)
        self.assertAlmostEqual(max(p[1] for p in hole), self.box.y1 - band, places=6)

    def test_knockout_frame_chamfer_has_no_stray_corner_line(self):
        """Chamfer cuts the box corner off; the outline must not append the
        raw box corner, or a stray thin triangle shows up at the top-left."""
        style = LabelStyle(mode="knockout", cap_left="chamfer", cap_right="pointed")
        outline, _ = knockout_frame(self.box, style)
        # No vertex may sit outside the box's vertical band.
        for p in outline:
            self.assertGreaterEqual(p[1], self.box.y0 - 1e-9)
            self.assertLessEqual(p[1], self.box.y1 + 1e-9)
        # The cut-off top-left corner must NOT appear in the outline.
        self.assertNotIn((self.box.x0, self.box.y0), outline)
        # The chamfer's real start (inset on the top edge) must be present.
        depth = cap_reach_mm("chamfer", self.box.height,
                             style.depth_ratio, style.cap_length)
        self.assertTrue(any(abs(p[0] - (self.box.x0 + depth)) < 1e-6
                            and abs(p[1] - self.box.y0) < 1e-6 for p in outline))
        # Every consecutive pair must be a real edge (no degenerate slivers).
        for a, b in zip(outline, outline[1:]):
            self.assertGreater(math.hypot(a[0] - b[0], a[1] - b[1]), 1e-9)

    def test_knockout_frame_all_cap_pairs_no_stray_corner(self):
        """For every cap pairing, no box corner appears unless the cap itself
        actually includes it (flat/triangle do; chamfer does not)."""
        from cap_geometry import _cap_outer_points
        for lc in KNOCKOUT_CAPS:
            for rc in KNOCKOUT_CAPS:
                style = LabelStyle(mode="knockout", cap_left=lc, cap_right=rc)
                frame = knockout_frame(self.box, style)
                if frame is None:
                    continue
                outline, _ = frame
                left = _cap_outer_points(self.box.x0, self.box.y0, self.box.y1,
                                         lc, "left", style)
                right = _cap_outer_points(self.box.x1, self.box.y0, self.box.y1,
                                          rc, "right", style)
                for corner in ((self.box.x0, self.box.y0), (self.box.x0, self.box.y1),
                               (self.box.x1, self.box.y0), (self.box.x1, self.box.y1)):
                    if corner in outline:
                        self.assertTrue(corner in left or corner in right,
                                        f"stray corner {corner} in {lc}/{rc}")

    def test_knockout_frame_skipped_when_not_needed(self):
        style = LabelStyle(mode="knockout", cap_left="flat", cap_right="flat")
        self.assertIsNone(knockout_frame(self.box, style))
        style.cap_right = "semicircle"
        self.assertIsNotNone(knockout_frame(self.box, style))
        style.cap_left = "triangle"
        self.assertIsNotNone(knockout_frame(self.box, style))
        style.mode = "outline"
        self.assertIsNone(knockout_frame(self.box, style))

    def test_removed_banner_is_rejected_in_both_modes(self):
        with self.assertRaises(ValueError):
            LabelStyle(mode="knockout", cap_left="banner").validate()
        with self.assertRaises(ValueError):
            LabelStyle(mode="outline", cap_left="banner").validate()

    def test_notch_and_chamfer_valid_in_both_modes(self):
        for mode in ("knockout", "outline"):
            for cap in ("notch", "chamfer"):
                LabelStyle(mode=mode, cap_left=cap, cap_right=cap).validate()


class TestPlacement(unittest.TestCase):
    def _pads(self, count=6, horizontal=True, spacing=2.54):
        pads = []
        for i in range(count):
            x = 20.0 + i * spacing if horizontal else 30.0
            y = 30.0 if horizontal else 20.0 + i * spacing
            pads.append(PadInfo(
                x=x, y=y, net=f"NET_{i}", number=str(i + 1),
                bbox=(x - 0.85, y - 0.85, x + 0.85, y + 0.85),
                footprint_bbox=(18.0, 28.0, 34.0, 32.0) if horizontal else (28.0, 18.0, 32.0, 34.0),
            ))
        return pads

    def test_horizontal_row_outward_bottom(self):
        style = LabelStyle()
        plan = plan_pad_labels(self._pads(), _extents, style)
        self.assertEqual(len(plan.labels), 6)
        self.assertEqual(plan.direction_used, DIR_BOTTOM)
        self.assertTrue(all(lb.cy > 30.85 for lb in plan.labels))

    def test_no_overlaps_after_resolution(self):
        style = LabelStyle(label_gap=0.3)
        for horizontal in (True, False):
            plan = plan_pad_labels(self._pads(8, horizontal=horizontal, spacing=2.0), _extents, style)
            self.assertEqual(len(plan.labels), 8)
            labels = sorted(plan.labels, key=lambda lb: lb.cx if horizontal else lb.cy)
            for a, b in zip(labels, labels[1:]):
                if horizontal:
                    self.assertLessEqual(a.cx + a.width / 2 + style.label_gap - 1e-6,
                                         b.cx - b.width / 2)
                else:
                    self.assertLessEqual(a.cy + a.height / 2 + style.label_gap - 1e-6,
                                         b.cy - b.height / 2)

    def test_vertical_row_top_override(self):
        style = LabelStyle(direction=DIR_TOP, rotate_with_row=True)
        plan = plan_pad_labels(self._pads(4, horizontal=False), _extents, style)
        self.assertEqual(plan.direction_used, DIR_TOP)
        self.assertTrue(all(abs(lb.angle) < 1e-6 for lb in plan.labels))

    def test_vertical_row_rotated_when_placed_on_side(self):
        style = LabelStyle(direction="right", rotate_with_row=True)
        plan = plan_pad_labels(self._pads(4, horizontal=False), _extents, style)
        self.assertTrue(all(abs(lb.angle - 90.0) < 1e-6 for lb in plan.labels))

    def test_text_angle_180_flips_label_orientation(self):
        style = LabelStyle(direction=DIR_BOTTOM, text_angle=180.0)
        plan = plan_pad_labels(self._pads(4), _extents, style)
        self.assertTrue(all(abs(lb.angle - 180.0) < 1e-6 for lb in plan.labels))
        # Footprint unchanged for 180 deg (not swapped).
        plain = plan_pad_labels(self._pads(4), _extents, LabelStyle(direction=DIR_BOTTOM))
        for a, b in zip(plan.labels, plain.labels):
            self.assertAlmostEqual(a.width, b.width, places=6)
            self.assertAlmostEqual(a.height, b.height, places=6)

    def test_text_angle_90_uses_swapped_placement_extent(self):
        style = LabelStyle(direction=DIR_BOTTOM, text_angle=90.0)
        plan = plan_pad_labels(self._pads(4), _extents, style)
        self.assertTrue(all(abs(lb.angle - 90.0) < 1e-6 for lb in plan.labels))
        # Label size stays the text's own size; rotation is via angle.  The
        # placed footprint is swapped, so bottom labels sit further down.
        plain = plan_pad_labels(self._pads(4), _extents, LabelStyle(direction=DIR_BOTTOM))
        self.assertGreater(plan.labels[0].cy, plain.labels[0].cy)

    def test_text_angle_adds_to_rotate_with_row(self):
        style = LabelStyle(direction="right", rotate_with_row=True, text_angle=180.0)
        plan = plan_pad_labels(self._pads(4, horizontal=False), _extents, style)
        self.assertTrue(all(abs(lb.angle - 270.0) < 1e-6 for lb in plan.labels))

    def test_invalid_text_angle_rejected(self):
        with self.assertRaises(ValueError):
            LabelStyle(text_angle=45.0).validate()

    def test_empty_net_skipped_by_default(self):
        pads = self._pads(3)
        pads[1].net = ""
        plan = plan_pad_labels(pads, _extents, LabelStyle())
        self.assertEqual(len(plan.labels), 2)
        self.assertEqual(len(plan.skipped), 1)


class TestDualSidedPads(unittest.TestCase):
    """Dual-sided SMD pads (F.Cu + B.Cu) get a label on each silk side."""

    def _pads(self, n):
        return [PadInfo(x=10.0 + i * 5.0, y=10.0, net=f"N{i}", number=str(i + 1),
                        bbox=(9.5 + i * 5.0, 9.5, 10.5 + i * 5.0, 10.5))
                for i in range(n)]

    def test_dual_sided_auto_produces_two_labels_front_and_back(self):
        pads = self._pads(1)
        pads[0].dual_sided = True
        plan = plan_pad_labels(pads, _extents, LabelStyle(layer_mode=LAYER_AUTO))
        self.assertEqual(len(plan.labels), 2)
        layers = {lb.layer for lb in plan.labels}
        self.assertEqual(layers, {LAYER_FRONT, LAYER_BACK})
        back = [lb for lb in plan.labels if lb.layer == LAYER_BACK]
        self.assertTrue(all(lb.mirrored for lb in back))
        front = [lb for lb in plan.labels if lb.layer == LAYER_FRONT]
        self.assertTrue(all(not lb.mirrored for lb in front))

    def test_dual_sided_fixed_layer_produces_one_label(self):
        pads = self._pads(1)
        pads[0].dual_sided = True
        plan = plan_pad_labels(pads, _extents, LabelStyle(layer_mode=LAYER_FRONT))
        self.assertEqual(len(plan.labels), 1)
        self.assertEqual(plan.labels[0].layer, LAYER_FRONT)

    def test_single_sided_still_produces_one_label(self):
        pads = self._pads(1)  # dual_sided defaults False
        plan = plan_pad_labels(pads, _extents, LabelStyle(layer_mode=LAYER_AUTO))
        self.assertEqual(len(plan.labels), 1)
        self.assertEqual(plan.labels[0].layer, LAYER_FRONT)

    def test_mixed_dual_and_single_pad_label_count(self):
        pads = self._pads(2)
        pads[0].dual_sided = True
        plan = plan_pad_labels(pads, _extents, LabelStyle(layer_mode=LAYER_AUTO))
        # pad0 -> 2 labels, pad1 -> 1 label
        self.assertEqual(len(plan.labels), 3)
        self.assertEqual(sum(1 for lb in plan.labels if lb.layer == LAYER_BACK), 1)


class TestBothLayersExplicit(unittest.TestCase):
    """layer_mode='both' places a label on both silk sides for ANY pad."""

    def _pads(self, n, back=False):
        return [PadInfo(x=10.0 + i * 5.0, y=10.0, net=f"N{i}", number=str(i + 1),
                        bbox=(9.5 + i * 5.0, 9.5, 10.5 + i * 5.0, 10.5),
                        back_copper=back)
                for i in range(n)]

    def test_both_on_plain_front_pad_produces_two_labels(self):
        pads = self._pads(1)  # plain single-sided front pad
        plan = plan_pad_labels(pads, _extents, LabelStyle(layer_mode=LAYER_BOTH))
        self.assertEqual(len(plan.labels), 2)
        self.assertEqual({lb.layer for lb in plan.labels}, {LAYER_FRONT, LAYER_BACK})

    def test_both_on_back_pad_produces_two_labels(self):
        pads = self._pads(1, back=True)
        plan = plan_pad_labels(pads, _extents, LabelStyle(layer_mode=LAYER_BOTH))
        self.assertEqual(len(plan.labels), 2)
        self.assertEqual({lb.layer for lb in plan.labels}, {LAYER_FRONT, LAYER_BACK})

    def test_both_layers_keep_identical_position(self):
        pads = self._pads(1)
        plan = plan_pad_labels(pads, _extents, LabelStyle(layer_mode=LAYER_BOTH))
        front = next(lb for lb in plan.labels if lb.layer == LAYER_FRONT)
        back = next(lb for lb in plan.labels if lb.layer == LAYER_BACK)
        self.assertAlmostEqual(front.cx, back.cx)
        self.assertAlmostEqual(front.cy, back.cy)

    def test_both_multiple_pads_all_doubled(self):
        pads = self._pads(3)
        plan = plan_pad_labels(pads, _extents, LabelStyle(layer_mode=LAYER_BOTH))
        self.assertEqual(len(plan.labels), 6)
        self.assertEqual(sum(1 for lb in plan.labels if lb.layer == LAYER_BACK), 3)
        self.assertEqual(sum(1 for lb in plan.labels if lb.layer == LAYER_FRONT), 3)


if __name__ == "__main__":
    unittest.main()
