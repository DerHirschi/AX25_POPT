"""Link dialog: switches 'report only the neighbour itself' (links.*.export_self_only) and 'transit only for the
neighbour itself' (links.*.transit_self_only), DEV-NetRom 539635fd / e4d5535f."""
import tkinter as tk
import unittest
from unittest import mock

from core.routing.config import getNew_link_cfg

HAS_CORE = 'export_self_only' in getNew_link_cfg() and 'transit_self_only' in getNew_link_cfg()
PORTS = {1: ('PORT1', 'KISS')}


class TestLinkDialogSelfOnly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def _dialog(self, link=None, local_only=False, saved=None):
        from gui.routing import link_dialog
        with mock.patch.object(link_dialog.LinkDialog, 'grab_set'):
            dlg = link_dialog.LinkDialog(self.root, PORTS, link, lambda orig, new: saved.append(new)
                                         if saved is not None else None, [], local_only=local_only)
        self.addCleanup(dlg.destroy)
        return dlg

    def _link(self, **kw):
        return dict(getNew_link_cfg(), call='MD2XYZ', typ='N', port_id=1, **kw)

    def test_loads_the_switches(self):
        dlg = self._dialog(self._link(export_self_only=True, transit_self_only=False))
        self.assertTrue(dlg._export_self.get())
        self.assertFalse(dlg._transit_self.get())
        dlg = self._dialog(self._link(export_self_only=False, transit_self_only=True))
        self.assertFalse(dlg._export_self.get())
        self.assertTrue(dlg._transit_self.get())

    def test_new_link_has_both_off(self):
        dlg = self._dialog()
        self.assertFalse(dlg._export_self.get())
        self.assertFalse(dlg._transit_self.get())

    def test_save_passes_both_switches(self):
        from gui.routing import link_dialog
        saved = []
        dlg = self._dialog(self._link(), saved=saved)
        dlg._export_self.set(True)
        dlg._transit_self.set(True)
        with mock.patch.object(link_dialog, 'normalize_link', lambda entry: dict(entry)):
            dlg._save()
        self.assertEqual(len(saved), 1)
        self.assertIs(saved[0]['export_self_only'], True)
        self.assertIs(saved[0]['transit_self_only'], True)

    @unittest.skipUnless(HAS_CORE, 'core without export_self_only / transit_self_only (DEV-NetRom 539635fd)')
    def test_save_through_normalize_link(self):
        saved = []
        dlg = self._dialog(self._link(export_self_only=True), saved=saved)
        dlg._transit_self.set(True)
        dlg._save()
        self.assertIs(saved[0]['export_self_only'], True)
        self.assertIs(saved[0]['transit_self_only'], True)

    def test_switches_free_on_net_links(self):
        dlg = self._dialog(self._link())
        self.assertFalse(dlg._export_self_cb.instate(['disabled']))
        self.assertFalse(dlg._transit_self_cb.instate(['disabled']))

    def test_switches_locked_on_local_stations(self):
        dlg = self._dialog(dict(getNew_link_cfg(), call='MD2XYZ', typ='L', port_id=1), local_only=True)
        self.assertTrue(dlg._export_self_cb.instate(['disabled']))
        self.assertTrue(dlg._transit_self_cb.instate(['disabled']))

    def test_tooltips_use_the_param_doc_keys(self):
        from gui.routing import link_dialog
        made = []
        with mock.patch.object(link_dialog, 'param_tip', lambda key, *_w: made.append(key)):
            self._dialog()
        self.assertIn('links.*.export_self_only', made)
        self.assertIn('links.*.transit_self_only', made)


class TestSelfOnlyTexts(unittest.TestCase):
    def test_keys_in_every_language(self):
        from cfg.string_tab_routing import STR_TABLE_ROUTING as tab
        n = len(tab['rt_chk_constatus'])
        for key in ('rt_chk_export_self_only', 'rt_chk_transit_self_only', 'rt_hint_self_only_test',
                    'rt_val_export_self_only_local', 'rt_val_transit_self_only_local', 'rt_link_detail_self_only'):
            self.assertEqual(len(tab[key]), n, key)
        self.assertEqual(tab['rt_link_detail_self_only'][1].format(export='yes', transit='no'),
                         'Neighbour itself only – report: yes, transit: no')


if __name__ == '__main__':
    unittest.main()
