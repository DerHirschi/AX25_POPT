import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>GUI-208 (R69 B3, DEV-Core cbe62d08e): a neighbour that speaks INP on a link that is no type I
carries inp_hint in the peer snapshot (routing.peers). The links tab shows it in the info column - unless the link
has a last error, which stays first. Text in the string table, 11 languages; the tab still fits (fit test with
the hint in every language). Calls MD<n>xxx only. Needs a display."""
import tkinter as tk
import unittest
from unittest import mock

from cfg.popt_config import POPT_CFG
from core.routing.config import getNew_link_cfg, link_type_id
from core.routing.routing_db import Peer
from fnc.str_fnc import get_strTab

INFO = 7 + 9    # column 'info': the 17th value of a row


def peer(hint=True, error='', info='MD2INP note'):
    p = Peer(dict(getNew_link_cfg(), call='MD2INP', port_id=1, typ=link_type_id('N+'), enabled=True, info=info))
    p.inp_hint, p.last_error = hint, error
    return p.snapshot()


def snap(*peers):
    return {'parts': {'status', 'peers', 'nodes', 'auto', 'circuits'},
            'status': {'enabled': True, 'node_call': 'MD1NOD', 'alias': 'NOD'},
            'peers': list(peers), 'circuits': [], 'nodes': [], 'auto': {'refused': []}}


class TestInfoColumn(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from gui.routing.tab_links import LinksTab
        self.tab = LinksTab(self.root, mock.MagicMock(link_addresses=lambda: {}))

    def info(self, p) -> str:
        self.tab.update_snapshot(snap(p))
        return str(self.tab.table.tree.item('MD2INP|1', 'values')[INFO])

    def test_hint_shown(self):
        self.assertTrue(get_strTab('rt_inp_hint', 1).startswith('speaks INP'))
        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=1):
            self.assertEqual(self.info(peer()), 'speaks INP: set link type I  MD2INP note')

    def test_last_error_first(self):
        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=1):
            self.assertEqual(self.info(peer(error='no answer')), 'no answer')

    def test_without_hint_as_before(self):
        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=1):
            self.assertEqual(self.info(peer(hint=False)), 'MD2INP note')
            self.assertEqual(self.info(peer(info='')), 'speaks INP: set link type I')

    def test_snapshot_without_the_field(self):
        """ a core before R69 sends no inp_hint """
        p = peer()
        del p['inp_hint']
        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=1):
            self.assertEqual(self.info(p), 'MD2INP note')

    def test_every_language(self):
        for lang in range(11):
            text = get_strTab('rt_inp_hint', lang, warning=False)
            self.assertIn('INP', text, lang)
            self.assertIn(' I', text, lang)


if __name__ == '__main__':
    unittest.main()
