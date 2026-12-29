"""PRIO 118 (user 28.12.): router links - the L2 connection of a node interlink (NET/ROM, INP, FlexNet: an AX25Conn
with l3_link) - get their own icon in the connection history tables (MainGUI side frame, MH, UserDB, BBS forward
queue all look up GuiIcons.conn_typ_icons by image_typ): APRS 0-39 (grid) beside the digi arrow, distinct from the
L4/local link icon 0-82 (GUI-91). Invented calls (MD<n>xxx) only."""
import os
import tkinter as tk
import unittest
from types import SimpleNamespace

from cfg.constant import CFG_gui_conn_hist_path, CFG_aprs_icon_path, CLI_TYP_NODE, CLI_TYP_SYSOP
from gui.guiMain import conn_icons as ci
from tests.test_gui_conn_icons import TestHistoryImageTyp
from tests.display_ok import display_ok


class TestRouterModel(unittest.TestCase):
    def test_icon_file_exists_and_differs_from_the_link_icon(self):
        self.assertTrue(os.path.isfile(os.path.join(CFG_aprs_icon_path, ci.ROUTER_ICON)))
        self.assertNotEqual(ci.ROUTER_ICON, ci.LINK_ICON)
        self.assertNotEqual(ci.ROUTER_ICON, ci.CONV_ICON)

    def test_history_images_for_every_suffix(self):
        imgs = ci.history_images(CFG_gui_conn_hist_path, CFG_aprs_icon_path)
        for suffix in ci.SUFFIXES:
            self.assertEqual(imgs[f'{ci.ROUTER}-{suffix}'].size, (32, 16), suffix)
        router, link = imgs['ROUTER-CONN-IN'], imgs['LINK-CONN-IN']
        right = [(x, y) for x in range(16, 32) for y in range(16)]
        self.assertNotEqual([router.getpixel(p) for p in right], [link.getpixel(p) for p in right])
        left = [(x, y) for x in range(16) for y in range(16)]
        self.assertEqual([router.getpixel(p) for p in left], [link.getpixel(p) for p in left])     # same arrow

    def test_arrows_like_the_link_ones(self):
        for suffix in ci.SUFFIXES:
            self.assertEqual(ci.arrow_file(ci.ROUTER, suffix), ci.arrow_file(ci.LINK, suffix))


class TestRouterImageTyp(TestHistoryImageTyp):
    """core/connection_manager.update_conn_history over the GUI-91 test's stand-in connections"""

    def _router(self, cli_type=CLI_TYP_NODE, incoming=True):
        conn = self._conn(cli_type)
        conn.l3_link = SimpleNamespace()                # the routing link handler (engine) of a node interlink
        conn.is_incoming_conn = incoming
        return conn

    def test_router_link_connect_and_disco(self):
        e = self._entry(self._router())
        self.assertEqual((e['typ'], e['image_typ']), (CLI_TYP_NODE, 'ROUTER-CONN-IN'))     # typ column stays
        e = self._entry(self._router(incoming=False))
        self.assertEqual(e['image_typ'], 'ROUTER-CONN-OUT')

    def test_without_l3_link_unchanged(self):
        conn = self._conn(CLI_TYP_NODE)
        conn.l3_link = None
        self.assertEqual(self._entry(conn)['image_typ'], 'NODE-CONN-IN')
        self.assertEqual(self._entry(self._conn(CLI_TYP_SYSOP))['image_typ'], 'USER-CONN-IN')

    def test_l4_link_keeps_its_icon(self):
        conn = self._conn(CLI_TYP_SYSOP, l4=True)
        conn.l3_link = SimpleNamespace()
        self.assertEqual(self._entry(conn)['image_typ'], 'LINK-CONN-IN')

    # the inherited GUI-91 tests run in test_gui_conn_icons
    test_link_and_converse = test_others_unchanged = None


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestRouterGuiIcons(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()

    def tearDown(self):
        self.root.destroy()

    def test_tables_find_the_router_icons(self):
        from gui.guiMain.guiMain_Icons import GuiIcons
        from gui.gui_classes.conn_hist_model import image_key
        tab = GuiIcons().get_conn_typ_icon_16()
        for key in ('ROUTER-CONN-IN', 'ROUTER-CONN-OUT', 'ROUTER-DISCO-IN', 'ROUTER-DISCO-OUT'):
            self.assertEqual(tab[key].width(), 32, key)
            self.assertIs(tab.get(image_key({'image_typ': key})), tab[key])


if __name__ == '__main__':
    unittest.main()
