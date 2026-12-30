"""Lücken-Audit R78 B2/B3/B8 (DEV-Scheduler): route audit thresholds and the running audit export have a tooltip on
every field and a help page (de/en); the notification fields chat_ids and commands (and the target switches) have
texts in the nine further languages."""
import os
import tkinter as tk
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.route_audit_cfg import LIMITS as RA_LIMITS
from cfg.stat_audit_export_cfg import LIMITS as AE_LIMITS
from gui.plots.statistic import audit_export_dlg as ae
from gui.route_audit import thresholds_dlg as ra
from tests.display_ok import display_ok

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Tips(unittest.TestCase):
    def test_every_threshold_de_en_with_range(self):
        for key in ra.KEYS:
            low, high = RA_LIMITS[key]
            de, en = ra.tip_text(key, 0), ra.tip_text(key, 1)
            self.assertIn('Ab Werk', de, key)
            self.assertIn('Default', en, key)
            for text in (de, en):
                self.assertTrue(text.endswith(f'({low}–{high})'), (key, text))
        self.assertEqual(ra.tip_text('b2_gain', 5), ra.tip_text('b2_gain', 1))    # no schema text: English

    def test_audit_export_fields(self):
        for key in ('enabled', 'max_kb', 'backups', 'period_s', 'severities', 'log'):
            self.assertIn('werk', ae.tip_text(key, 0).lower(), key)
            self.assertIn('default', ae.tip_text(key, 1).lower(), key)
        low, high = AE_LIMITS['period_s']
        self.assertTrue(ae.tip_text('period_s', 1).endswith(f'({low}–{high})'))


class HelpPages(unittest.TestCase):
    def test_pages_de_en(self):
        for topic in (ra.HELP_TOPIC, ae.HELP_TOPIC):
            for lang in ('de', 'en'):
                path = os.path.join(ROOT, 'data', 'help', lang, 'topics', topic + '.txt')
                with open(path, encoding='utf-8') as f:
                    lines = f.read().splitlines()
                self.assertTrue(any(line.startswith('@short ') for line in lines), path)
                self.assertFalse([n for n, line in enumerate(lines, 1) if len(line) > 79 or '\t' in line], path)
            self.assertIn('B10', ra.help_text(0))
            self.assertIn('audit_export.log', ae.help_text(1))
            self.assertEqual(ra.help_text(4), ra.help_text(1))              # missing language: English


class NotifyFieldTexts(unittest.TestCase):
    def test_soll_fields_nine_languages(self):
        from cfg.notify_category_tr import FIELD_TR
        from cfg.schema.notify import ENTRIES
        from gui.settings import notify_model as nm
        paths = {e['path'] for e in ENTRIES}
        for path, texts in FIELD_TR.items():
            self.assertIn(path, paths)
            for part in ('label', 'help'):
                if part in texts:
                    self.assertEqual(len(texts[part]), 9, (path, part))
                    self.assertTrue(all(texts[part]), (path, part))
        for path in ('notify.targets.*.chat_ids', 'notify.targets.*.commands'):
            for lang in range(2, 11):
                self.assertNotEqual(nm.label(path, lang), nm.label(path, 1), (path, lang))
                self.assertNotEqual(nm.help_text(path, lang), nm.help_text(path, 1), (path, lang))
        self.assertIn('/status', nm.help_text('notify.targets.*.commands', 3))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class Dialogs(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from fnc.str_fnc import get_strTab
        self.tr = lambda key: get_strTab(key, 1)

    def test_thresholds_tips_and_help(self):
        dlg = ra.ThresholdsDialog(self.root, self.tr, owner=SimpleNamespace())
        self.root.update()
        self.assertEqual(sorted(dlg.tips), sorted(ra.KEYS))
        self.assertTrue(dlg.help_btn.help_text)
        dlg.destroy()

    def test_audit_export_tips_and_help(self):
        dlg = ae.AuditExportDialog(self.root, self.tr, None, path='/tmp/x/audit_export.log', owner=SimpleNamespace())
        self.root.update()
        self.assertEqual(sorted(dlg.tips), sorted(('enabled', 'max_kb', 'backups', 'period_s', 'severities', 'log')))
        self.assertTrue(dlg.help_btn.help_text)
        dlg.destroy()


if __name__ == '__main__':
    unittest.main()
