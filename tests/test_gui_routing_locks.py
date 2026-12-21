import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 10: export/transit/way locks visible in the routing window (gui/routing/locks_model.py, tabs Links and
Destinations). Lock data: core/routing/locks.build() of DEV-NetRom, as in the snapshot part 'locks'."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.string_tab_mon import STR_TABLE_MON
from core.routing import locks as L
from core.routing.config import getNew_link_cfg, link_type_id
from core.routing.routing_db import Peer
from gui.routing import locks_model as m


def tr_en(key):
    return STR_TABLE_MON[key][1]


def tr_de(key):
    return STR_TABLE_MON[key][0]


NOW = time.mktime((2026, 12, 21, 15, 0, 0, 0, 0, -1))


def _check(blocked=(), dead=()):
    """route check: manual locks (cfg blocked) and dead ways (pairs) with since/lock"""
    pairs = {pair: SimpleNamespace(blocked=True, since=NOW - 3600, lock=7200, state='dead', level=1,
                                   step_since=0) for pair in dead}
    return SimpleNamespace(cfg={'blocked': [list(p) for p in blocked]}, pairs=pairs)


def _locks(peers, check=None, db=None):
    return L.build(peers, check, db)


PEERS = [dict(call='MD1TES', no_export_via=['MD2XYZ'], no_transit_with=['TEST01']),
         dict(call='MD2XYZ'),
         dict(call='TEST01', lock_export_all=True, lock_transit_all=True)]


class TestTexts(unittest.TestCase):

    def test_every_kind_in_words(self):
        locks = _locks(PEERS + [dict(call='TEST02', export_self_only=True, transit_self_only=True)],
                       _check(blocked=[('MD3ABC', 'MD1TES')]),
                       SimpleNamespace(route_penalty={('MD3ABC', 'MD2XYZ'): (4,)}, route_blocks={}))
        texts = [m.lock_what(e, tr_en) for e in locks['entries']]
        for want in ('TEST01 gets no nodes of other links, its nodes go to no other link',
                     'Transit between TEST01 and all other links locked',
                     'MD1TES gets no nodes learned via MD2XYZ',
                     'Transit between MD1TES and TEST01 locked',
                     'TEST02 is announced only itself (without the nodes behind it)',
                     'TEST02: own traffic only, no transit',
                     'Way to MD3ABC via MD1TES blocked',
                     'Way to MD3ABC via MD2XYZ counts 4× worse (probation)'):
            self.assertIn(want, texts)
        self.assertEqual(len(texts), len(locks['entries']))
        self.assertFalse([t for t in texts if t in L.KINDS])          # no raw kind left

    def test_source_and_time(self):
        locks = _locks(PEERS, _check(dead=[('MD3ABC', 'MD1TES')]))
        lines = {e['kind'] + e['source']: m.lock_line(e, tr_de, NOW) for e in locks['entries']}
        self.assertEqual(lines['exportlink_cfg'],
                         'MD1TES bekommt keine Nodes, die über MD2XYZ gelernt wurden – manuell (Link-Einstellung), '
                         'seit Start')
        self.assertEqual(lines['routecheck'],
                         'Weg zu MD3ABC über MD1TES gesperrt – automatisch (Routenprüfung), seit 14:00, bis 16:00')
        self.assertTrue(lines['exportauto'].startswith('TEST01 bekommt keine Nodes anderer Links'))
        self.assertIn('automatisch (Auto-Link)', lines['exportauto'])

    def test_time_of_another_day(self):
        self.assertEqual(m.fmt_time(NOW - 86400, NOW), time.strftime('%d.%m. %H:%M', time.localtime(NOW - 86400)))
        self.assertEqual(m.fmt_time(0, NOW), '')

    def test_link_lines_and_hints(self):
        locks = _locks(PEERS)
        lines = m.link_lines(locks, 'MD2XYZ', tr_en, NOW)
        # MD2XYZ: its nodes do not go to MD1TES (E>), and the '*' locks of auto link TEST01 concern it too
        self.assertIn('MD1TES gets no nodes learned via MD2XYZ – manual (link setting), since start', lines)
        self.assertEqual(lines[-2:], [tr_en('rtl_hint_link'), tr_en('rtl_hint_auto')])
        self.assertEqual(m.link_codes(locks, 'MD2XYZ'), 'E>')
        self.assertEqual(m.link_codes(locks, 'MD1TES'), 'E< T')
        self.assertEqual(m.link_codes(locks, 'TEST01'), 'E< E> T')
        self.assertEqual(m.link_codes(locks, 'NOCALL'), '')
        self.assertEqual(m.link_codes(None, 'MD1TES'), '')

    def test_dest_lines(self):
        locks = _locks(PEERS, _check(blocked=[('MD3ABC', 'MD1TES')]))
        self.assertEqual(m.dest_codes(locks, 'MD3ABC'), 'R1')
        self.assertEqual(m.dest_lines(locks, 'MD3ABC', tr_en, NOW),
                         ['Way to MD3ABC via MD1TES blocked – manual (way lock), since start', tr_en('rtl_hint_check')])
        self.assertEqual(m.dest_lines(locks, 'MD1TES', tr_en, NOW), [])

    def test_counts(self):
        locks = _locks(PEERS, _check(blocked=[('MD3ABC', 'MD1TES')]))
        self.assertEqual(m.counts(locks), {'export': 2, 'transit': 2, 'route': 1, 'penalty': 0})
        self.assertEqual(m.counts(None), {'export': 0, 'transit': 0, 'route': 0, 'penalty': 0})

    def test_unknown_source_and_kind_raw(self):
        line = m.lock_line(dict(kind='later', source='new', link='', other='', since=0, until=0), tr_en, NOW)
        self.assertEqual(line, 'later – new')


# ---------------------------------------------------------------- tabs (Tk)
def _peer(call, port_id, **cfg):
    peer = Peer(dict(getNew_link_cfg(), call=call, port_id=port_id, typ=link_type_id('N'), enabled=True, **cfg))
    peer.link_state = 'up'
    return peer.snapshot()


def _snap():
    peers = [_peer('MD1TES', 1, no_export_via=['MD2XYZ'], no_transit_with=['TEST01']),
             _peer('MD2XYZ', 2), _peer('TEST01', 3)]
    locks = _locks([dict(call=p['call'], no_export_via=p.get('no_export_via', []),
                         no_transit_with=p.get('no_transit_with', [])) for p in peers],
                   _check(blocked=[('MD3ABC', 'MD1TES')]))
    node = {'call': 'MD3ABC', 'alias': 'ABC', 'best_peer': 'MD2XYZ', 'best_port': 2, 'best_quality': 120,
            'hops': 2, 'hidden': False, 'ip': '', 'first_seen': NOW, 'routes': []}
    return {'parts': {'status', 'peers', 'nodes', 'auto', 'locks'}, 'status': {'enabled': True},
            'peers': peers, 'nodes': [node], 'auto': {}, 'locks': locks}


class _Tk(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()


class TestLinksTab(_Tk):

    def test_locks_column_detail_and_tip(self):
        from gui.routing.tab_links import LinksTab
        tab = LinksTab(self.root, mock.MagicMock())
        self.assertIn('locks', tab.parts)
        self.assertNotIn('export', tab.table.tree['columns'])
        tab.update_snapshot(_snap())
        self.assertEqual(tab.table.tree.set('MD1TES|1', 'locks'), 'E< T R1')      # way to MD3ABC via MD1TES
        self.assertEqual(tab.table.tree.set('MD2XYZ|2', 'locks'), 'E>')
        tip = tab._lock_tip('MD1TES|1', 'locks')
        self.assertIn('MD2XYZ', tip)
        self.assertIn('TEST01', tip)
        self.assertEqual(tab._lock_tip('MD1TES|1', 'info'), '')
        self.assertEqual(tab._lock_tip('', 'locks'), '')
        tab.select_item('MD1TES|1')
        tab._show_detail()
        detail = tab._detail.text.get('1.0', tk.END)
        self.assertIn(tab._getTabStr('rtl_detail_title'), detail)
        self.assertIn('MD1TES', detail.split(tab._getTabStr('rtl_detail_title'))[1])

    def test_no_locks_part_yet(self):
        from gui.routing.tab_links import LinksTab
        tab = LinksTab(self.root, mock.MagicMock())
        snap = _snap()
        del snap['locks']
        tab.update_snapshot(snap)
        self.assertEqual(tab.table.tree.set('MD1TES|1', 'locks'), '')
        self.assertEqual(tab._lock_tip('MD1TES|1', 'locks'), '')


class TestNodesTab(_Tk):

    def test_locks_column_and_tip(self):
        from gui.routing.tab_nodes import NodesTab
        win = mock.MagicMock()
        win.own_station_calls.return_value = []
        tab = NodesTab(self.root, win)
        self.assertIn('locks', tab.parts)
        tab.update_snapshot(_snap())
        self.assertEqual(tab.nodes.tree.set('MD3ABC', 'locks'), 'R1')
        self.assertIn('MD1TES', tab._lock_tip('MD3ABC', 'locks'))
        self.assertEqual(tab._lock_tip('MD3ABC', 'node'), '')


class TestCellTip(_Tk):

    def test_text_follows_the_cell(self):
        from tkinter import ttk
        from gui.gui_classes.guiCL_tooltip import CellTip
        tree = ttk.Treeview(self.root, columns=('a', 'b'), show='headings')
        tree.insert('', tk.END, iid='r1', values=('x', 'y'))
        asked = []
        tip = CellTip(tree, lambda row, col: asked.append((row, col)) or f'{row}/{col}')
        self.assertEqual(tip.text, '')
        tip._cell = ('r1', 'b')
        self.assertEqual(tip.text, 'r1/b')
        self.assertEqual(asked, [('r1', 'b')])


if __name__ == '__main__':
    unittest.main()
