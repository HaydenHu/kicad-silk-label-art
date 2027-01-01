"""Tests for the built-in i18n support."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import i18n
from cap_geometry import KNOCKOUT_CAPS, cap_display_names


class TestI18n(unittest.TestCase):
    def test_tables_have_same_keys(self):
        self.assertEqual(set(i18n.TABLE["zh"]), set(i18n.TABLE["en"]))
        self.assertEqual(set(i18n.CAP_NAMES["zh"]), set(i18n.CAP_NAMES["en"]))
        self.assertEqual(set(i18n.CAP_NAMES["zh"]), set(KNOCKOUT_CAPS))

    def test_resolve_language(self):
        self.assertIn(i18n.resolve_language(i18n.LANG_AUTO), (i18n.LANG_ZH, i18n.LANG_EN))
        self.assertEqual(i18n.resolve_language(i18n.LANG_ZH), i18n.LANG_ZH)
        self.assertEqual(i18n.resolve_language(i18n.LANG_EN), i18n.LANG_EN)
        self.assertIn(i18n.resolve_language(None), (i18n.LANG_ZH, i18n.LANG_EN))

    def test_tr_format_and_fallback(self):
        self.assertEqual(i18n.tr("btn_refresh", i18n.LANG_ZH), "刷新选择")
        self.assertEqual(i18n.tr("btn_refresh", i18n.LANG_EN), "Refresh")
        self.assertIn("3", i18n.tr("status_counts", i18n.LANG_EN, tb=3, pad=1, fp=0, shape=0))
        self.assertEqual(i18n.tr("nonexistent_key", i18n.LANG_EN), "nonexistent_key")

    def test_cap_names_localized_with_glyphs(self):
        zh = cap_display_names(KNOCKOUT_CAPS, "left", "zh")
        en = cap_display_names(KNOCKOUT_CAPS, "left", "en")
        self.assertEqual(len(zh), len(en))
        keys = list(KNOCKOUT_CAPS.keys())
        self.assertTrue(zh[keys.index("flat")].endswith("["))
        self.assertTrue(en[keys.index("flat")].endswith("["))
        self.assertTrue(zh[keys.index("notch")].endswith(">"))
        self.assertTrue(en[keys.index("notch")].endswith(">"))
        self.assertIn("Flat", en[keys.index("flat")])
        self.assertIn("Chamfer", en[keys.index("chamfer")])

    def test_choice_keys_have_translations(self):
        for lang in ("zh", "en"):
            for _, keys in i18n.CHOICE_KEYS.items():
                for key in keys:
                    self.assertNotEqual(i18n.tr(key, lang), key)

    def test_preview_source_keys_localized(self):
        keys = ("src_textboxes", "src_pads", "src_fp_pads", "src_pads_fp",
                "src_no_labels", "src_text")
        for key in keys:
            zh = i18n.tr(key, i18n.LANG_ZH)
            en = i18n.tr(key, i18n.LANG_EN)
            self.assertNotEqual(zh, key)
            self.assertNotEqual(en, key)
            # English source descriptions must not fall back to Chinese.
            self.assertNotEqual(zh, en)
        for key in ("src_textboxes", "src_pads", "src_fp_pads", "src_pads_fp", "src_text"):
            self.assertTrue(i18n.tr(key, i18n.LANG_EN).isascii(), key)


if __name__ == "__main__":
    unittest.main()
