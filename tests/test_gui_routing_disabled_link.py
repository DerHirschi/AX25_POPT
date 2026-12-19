import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>GUI-21/22 (NETROM>GUI-5): a switched-off link must be shown as off from the first
snapshot on - also with the old actual type 'I' at target 'N', the same call as learned L3 node and
as refused autoroute candidate - and a view that showed an older state (enabled) must follow."""
import tkinter as tk
import unittest
from unittest import mock

from core.routing.config import getNew_link_cfg, link_type_id
from core.routing.constants import CODE_TYPES
from core.routing.routing_db import Peer


def _peer(enabled=False, state='down', actual='I'):
    peer = Peer(dict(getNew_link_cfg(), call='TEST01', port_id=1, typ=link_type_id('N'), enabled=enabled))
    peer.typ = CODE_TYPES[actual]               # old actual type from before (core keeps it)
    peer.link_state = state
    return peer.snapshot()


def _snap(peer):
    return {'parts': {'status', 'peers', 'nodes', 'auto', 'circuits'},
            'status': {'enabled': True, 'node_call': 'MD1TES', 'alias': 'TEST'},
            'peers': [peer], 'circuits': [],
            'nodes': [{'call': 'TEST01', 'alias': '', 'best_peer': 'MD2XYZ', 'routes': []}],
            'auto': {'refused': [{'call': 'TEST01', 'port_id': 1, 'reason': 'mode'}]}}


class _Tk(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()


class TestStatusView(_Tk):
    def link_line(self, view):
        return next(seg for seg, _t in view._build(view._last) if seg[0][0].startswith('TEST01'))

    def show(self, view, snap):
        view._last = snap
        view.update_snapshot(snap)
        return view.text.get('1.0', 'end')

    def test_off_from_first_snapshot(self):
        from gui.routing.status_view import RoutingStatusView
        view = RoutingStatusView(self.root)
        self.show(view, _snap(_peer()))
        line = self.link_line(view)
        self.assertEqual(line[1][1], 'off')                  # arrow tag
        self.assertEqual(line[3][1], 'off')                  # detail tag

    def test_follows_older_enabled_state(self):
        from gui.routing.status_view import RoutingStatusView
        view = RoutingStatusView(self.root)
        self.show(view, _snap(_peer(enabled=True, state='up', actual='N')))
        self.assertEqual(self.link_line(view)[1][1], 'up')
        self.show(view, _snap(_peer()))                      # next snapshot: switched off
        self.assertEqual(self.link_line(view)[1][1], 'off')


class TestLinksTab(_Tk):
    def test_row_follows_to_off(self):
        from gui.routing.tab_links import LinksTab
        tab = LinksTab(self.root, mock.MagicMock())
        iid = 'TEST01|1'
        tab.update_snapshot(_snap(_peer(enabled=True, state='up', actual='N')))
        self.assertNotIn('off', tab.table.tree.item(iid, 'tags'))
        tab.update_snapshot(_snap(_peer()))                  # next snapshot: switched off
        self.assertIn('off', tab.table.tree.item(iid, 'tags'))

if __name__ == '__main__':
    unittest.main()
