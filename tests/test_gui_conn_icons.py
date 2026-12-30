"""KOORDINATION>GUI-91: own icons for link (NET/ROM L4, local link: 0-82) and Converse (0-04) connections in the
connects table and the connection history tables (gui/guiMain/conn_icons.py, core image_typ)."""
import os
import tkinter as tk
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from cfg.constant import CFG_gui_conn_hist_path, CFG_aprs_icon_path, CFG_gui_icon_path, CLI_TYP_DIGI, \
    CLI_TYP_SYSOP, CLI_TYP_NODE, CLI_TYP_BOX, CLI_TYP_TASK_FWD, CLI_TYP_CONVERSE
from gui.guiMain import conn_icons as ci
from tests.display_ok import display_ok


def _l2(**kw):
    return SimpleNamespace(**kw)


def _l4(**kw):
    return SimpleNamespace(circuit=None, **kw)          # NetRomL4Session / LocalLinkSession carry a circuit


class TestModel(unittest.TestCase):
    def test_side_icon_key(self):
        self.assertEqual(ci.side_icon_key(CLI_TYP_CONVERSE, _l2()), ci.CONV)
        self.assertEqual(ci.side_icon_key('Task: CONV', _l2()), ci.CONV)
        self.assertEqual(ci.side_icon_key(CLI_TYP_SYSOP, _l4()), ci.LINK)
        self.assertEqual(ci.side_icon_key(CLI_TYP_DIGI, _l4()), ci.LINK)          # local link uplink
        self.assertEqual(ci.side_icon_key(CLI_TYP_CONVERSE, _l4()), ci.CONV)     # Converse over L4
        self.assertEqual(ci.side_icon_key(CLI_TYP_TASK_FWD, _l4()), CLI_TYP_TASK_FWD)   # forward keeps its icon
        self.assertEqual(ci.side_icon_key(CLI_TYP_DIGI, _l2()), CLI_TYP_DIGI)    # L2 digi/cross-connect
        self.assertEqual(ci.side_icon_key(CLI_TYP_NODE, _l2()), CLI_TYP_NODE)

    def test_arrow_files_exist(self):
        for kind in (ci.LINK, ci.CONV):
            for suffix in ci.SUFFIXES:
                self.assertTrue(os.path.isfile(os.path.join(CFG_gui_conn_hist_path, ci.arrow_file(kind, suffix))),
                                (kind, suffix))

    def test_history_images(self):
        imgs = ci.history_images(CFG_gui_conn_hist_path, CFG_aprs_icon_path)
        for kind in (ci.LINK, ci.CONV, 'Task: CONV'):
            for suffix in ci.SUFFIXES:
                self.assertEqual(imgs[f'{kind}-{suffix}'].size, (32, 16))
        img = imgs['LINK-CONN-IN']
        self.assertTrue(any(img.getpixel((x, 8))[3] for x in range(16)))        # arrow on the left
        self.assertTrue(any(img.getpixel((x, 8))[3] for x in range(16, 32)))    # icon on the right

    def test_rx_tx_images(self):
        imgs = ci.rx_tx_images(CFG_gui_icon_path + '/pfeil_rechts_gruen.png',
                               CFG_gui_icon_path + '/pfeil_links_rot.png', CFG_aprs_icon_path)
        self.assertEqual(sorted(imgs), ['rx-conv', 'rx-link', 'tx-conv', 'tx-link'])
        self.assertEqual(imgs['rx-link'].size, (32, 16))

    def test_missing_files_give_no_image(self):
        self.assertIsNone(ci.compose('/nonexistent/a.png', '/nonexistent/b.png'))
        self.assertEqual(ci.history_images('/nonexistent', '/nonexistent'), {})


class TestHistoryImageTyp(unittest.TestCase):
    """core/connection_manager.update_conn_history: only image_typ changes."""

    def _entry(self, conn):
        from core.connection_manager import ConnectionManager
        got = []
        cm = ConnectionManager.__new__(ConnectionManager)
        cm._userDB = lambda: SimpleNamespace(get_entry=lambda *a, **k: None)
        cm._mh = lambda: SimpleNamespace(add_conn_hist=got.append)
        with mock.patch('core.connection_manager.POPT_CFG.get_BBS_FWD_cfg', return_value=None):
            cm.update_conn_history(conn, disco=False)
        return got[0]

    def _conn(self, cli_type, l4=False, is_link=False):
        kw = dict(ch_index=1, port_id=0, to_call_str='MD2XYZ', my_call_str='MD1TES', via_calls=[],
                  cli_type=cli_type, is_link=is_link, pipe=None, is_incoming_conn=True,
                  time_start=datetime.now(), LINK_Connection=SimpleNamespace(to_call_str='TEST01'))
        return _l4(**kw) if l4 else _l2(**kw)

    def test_link_and_converse(self):
        e = self._entry(self._conn(CLI_TYP_SYSOP, l4=True))
        self.assertEqual((e['typ'], e['image_typ']), (CLI_TYP_SYSOP, 'LINK-CONN-IN'))
        e = self._entry(self._conn(CLI_TYP_DIGI, l4=True, is_link=True))
        self.assertEqual(e['image_typ'], 'LINK-CONN-IN')
        self.assertEqual(e['typ'], 'DIGI TEST01')
        e = self._entry(self._conn('Task: CONV'))
        self.assertEqual((e['typ'], e['image_typ']), ('Task: CONV', 'CONV-CONN-IN'))
        e = self._entry(self._conn(CLI_TYP_CONVERSE))
        self.assertEqual(e['image_typ'], 'CONV-CONN-IN')

    def test_others_unchanged(self):
        self.assertEqual(self._entry(self._conn(CLI_TYP_SYSOP))['image_typ'], 'USER-CONN-IN')
        self.assertEqual(self._entry(self._conn(CLI_TYP_NODE, is_link=True))['image_typ'], 'DIGI-CONN-IN')
        self.assertEqual(self._entry(self._conn(CLI_TYP_BOX, l4=True))['image_typ'], 'BOX-CONN-IN')


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestGuiIcons(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()

    def tearDown(self):
        self.root.destroy()

    def test_tables_find_the_icons(self):
        from gui.guiMain.guiMain_Icons import GuiIcons
        from gui.gui_classes.conn_hist_model import image_key
        icons = GuiIcons()
        tab = icons.get_conn_typ_icon_16()
        for key in ('LINK-CONN-IN', 'LINK-DISCO-OUT', 'CONV-CONN-INTER', 'Task: CONV-DISCO-IN'):
            self.assertEqual(tab[key].width(), 32, key)
            self.assertIs(tab.get(image_key({'image_typ': key})), tab[key])     # MH / side / UserDB lookup
        self.assertEqual(tab[ci.LINK].width(), 16)
        self.assertEqual(tab[CLI_TYP_CONVERSE].width(), 16)
        self.assertIn('DIGI-CONN-IN', tab)                                      # old entries keep theirs
        for key in ('rx-link', 'tx-link', 'rx-conv', 'tx-conv'):
            self.assertEqual(icons.rx_tx_icons[key].width(), 32)


if __name__ == '__main__':
    unittest.main()
