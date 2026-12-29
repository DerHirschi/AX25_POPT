import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 96 stage E 9.2 (doc/protokolle/ROUTING_STABILITAET.md, DEV-GUI): the routing window shows the snapshot part
'stability' - one status line and the column 'Stab' in Links (tooltip with the single counters), the graph filter
'suspect only' in Network (off by default), mode / trusted in Configuration (an admin, R80: remote too). Read against a
frozen snapshot (Mapping, not dict)."""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from core.ui_port.plain import freeze
from gui.routing import stab_model as sm
from tests.display_ok import display_ok

STAB = {'mode': 'observe', 'held': 3, 'demoted': 1,
        'nbr': {'MD1AAA|1': {'tnn64': 2, 'p3': 1, 'p4': 0, 'p5': 0, 'out_refused': 4, 'flood': 1,
                             'hold_unreach': 2, 'hold_s': 90, 'demoted': True},
                'MD2BBB|2': {'tnn64': 0, 'p3': 0, 'p4': 0, 'p5': 0, 'out_refused': 3, 'flood': 0,
                             'hold_unreach': 0, 'hold_s': 0, 'demoted': False},
                'MD3CCC|1': {'tnn64': 0, 'p3': 0, 'p4': 0, 'p5': 2, 'out_refused': 0, 'flood': 0,
                             'hold_unreach': 0, 'hold_s': 0, 'demoted': False}}}

def tr(key):
    return {'rt_stab_line': 'S {mode} d{demoted} h{held} r{refused}'}.get(key, key)


class TestModel(unittest.TestCase):
    def setUp(self):
        self.stab = freeze(STAB)

    def test_cell(self):
        self.assertEqual(sm.cell(self.stab, 'MD1AAA', 1), '3↓')
        self.assertEqual(sm.cell(self.stab, 'MD1AAA', '1'), '3↓')      # the iid gives the port as text
        self.assertEqual(sm.cell(self.stab, 'MD2BBB', 2), '')           # refusals only: no suspect count
        self.assertEqual(sm.cell(self.stab, 'MD3CCC', 1), '2')
        self.assertEqual(sm.cell(self.stab, 'MD9ZZZ', 1), '')
        self.assertEqual(sm.cell({}, 'MD1AAA', 1), '')                 # mode off: {}
        self.assertEqual(sm.cell(None, 'MD1AAA', 1), '')

    def test_status_line(self):
        self.assertEqual(sm.status_line(self.stab, tr), 'S rt_stab_mode_observe d1 h3 r7')
        self.assertEqual(sm.status_line({}, tr), 'S rt_stab_mode_off d0 h0 r0')

    def test_tip(self):
        lines = sm.tip_lines(self.stab, 'MD1AAA', '1', tr)
        self.assertEqual(lines[:2], ['rt_stab_tip_tnn64: 2', 'rt_stab_tip_p3: 1'])
        self.assertIn('rt_stab_tip_hold_s: 90', lines)
        self.assertIn('rt_stab_tip_out_refused: 4', lines)
        self.assertEqual(lines[-1], 'rt_stab_tip_demoted')
        self.assertEqual(sm.tip_lines(self.stab, 'MD9ZZZ', 1, tr), [])

    def test_suspects(self):
        self.assertEqual(sm.suspects(self.stab), frozenset({'MD1AAA', 'MD3CCC'}))
        self.assertEqual(sm.suspects({}), frozenset())

    def test_can_edit_admin_local_and_remote(self):
        """ 9.4 (R80, SECURITY>PRP-102): an admin from anywhere; operator / viewer read only """
        for origin in ('local', 'net', 'prp'):
            self.assertTrue(sm.can_edit(NS(origin=origin, role='admin')), origin)
        for client in (NS(origin='net', role='operator'), NS(origin='local', role='operator'),
                       NS(origin='net', role='viewer'), None, MagicMock()):
            self.assertFalse(sm.can_edit(client))

    def test_trusted(self):
        self.assertEqual(sm.trusted_list(' md1aaa, MD2BBB  md1aaa,,'), ['MD1AAA', 'MD2BBB'])
        self.assertEqual(sm.trusted_text({'stability': {'trusted': ['MD1AAA', 'MD2BBB']}}), 'MD1AAA, MD2BBB')
        self.assertEqual(sm.trusted_text({}), '')


class TestGraphFilter(unittest.TestCase):
    def snap(self):
        return {'status': {'node_call': 'MD0OWN'},
                'peers': [{'call': c, 'typ': 'N', 'enabled': True} for c in ('MD1AAA', 'MD2BBB')],
                'nodes': [{'call': 'MD5DST', 'best_peer': 'MD1AAA', 'best_quality': 100,
                           'routes': [{'peer': 'MD1AAA', 'quality': 100}, {'peer': 'MD2BBB', 'quality': 50}]},
                          {'call': 'MD6DST', 'best_peer': 'MD2BBB', 'best_quality': 90,
                           'routes': [{'peer': 'MD2BBB', 'quality': 90}]}]}

    def test_off_by_default_and_suspect_only(self):
        from gui.routing.topology import NetFilter, build_network
        self.assertIsNone(NetFilter().suspects)
        every = build_network(self.snap())
        self.assertIn('MD6DST', every.nodes)
        net = build_network(self.snap(), flt=NetFilter(suspects=sm.suspects(freeze(STAB))))
        self.assertNotIn('MD6DST', net.nodes)                      # its only way runs over a quiet neighbour
        self.assertIn('MD5DST', net.nodes)
        ways = {(e.a, e.b) for e in net.edges if e.b == 'MD5DST'}
        self.assertEqual(ways, {('MD1AAA', 'MD5DST')})            # the way over MD2BBB is left out


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestTabs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def build(self, cls):
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        nb = ttk.Notebook(top)
        nb.pack(fill=tk.BOTH, expand=True)
        window = MagicMock()
        window.link_addresses = lambda: {}
        window.port_choices.return_value = {1: ('P1', 'KISS')}
        tab = cls(nb, window)
        nb.add(tab, text='tab')
        top.update_idletasks()
        return tab

    def peer(self, call, port_id):
        return {'call': call, 'port_id': port_id, 'stats': dict.fromkeys(
            ('rx_frames', 'rx_l3', 'rx_nodes', 'rx_rtt', 'tx_frames', 'tx_l3', 'tx_nodes', 'tx_rtt', 'errors',
             'resets'), 0), 'hidden': False, 'alias': '', 'soll_typ': 'N', 'typ': 'N', 'last_error': '', 'info': '',
            'enabled': True, 'internal': False, 'link_state': 'up', 'num_routes': 0, 'my_quality': 0,
            'his_quality': 0, 'quality': 0, 'maxtime': 0, 'contime': 0, 'version': ''}

    def test_links_line_column_tip(self):
        from gui.routing.tab_links import LinksTab, COLUMNS
        self.assertIn('stability', LinksTab.parts)
        tab = self.build(LinksTab)
        self.assertEqual(int(tab.table.tree.cget('height')), 11)            # the status line takes one row
        snap = freeze({'peers': [self.peer('MD1AAA', 1), self.peer('MD2BBB', 2)], 'nodes': [], 'auto': {},
                       'locks': {}, 'stability': STAB})
        tab.update_snapshot(snap)
        self.assertIn('·', tab._stab_line.cget('text'))
        col = [c[0] for c in COLUMNS].index('stab')
        cells = {iid: tab.table.tree.item(iid, 'values')[col] for iid in tab.table.tree.get_children()}
        self.assertEqual(cells, {'MD1AAA|1': '3↓', 'MD2BBB|2': ''})
        self.assertIn('90', tab._lock_tip('MD1AAA|1', 'stab'))
        self.assertEqual(tab._lock_tip('MD2BBB|2', 'locks'), '')

    def test_network_filter_off_by_default(self):
        from gui.routing.tab_network import NetworkTab
        self.assertIn('stability', NetworkTab.parts)
        tab = self.build(NetworkTab)
        self.assertFalse(tab._f_suspect.get())
        self.assertIsNone(tab._filter().suspects)
        tab._snap = freeze({'stability': STAB})
        tab._f_suspect.set(True)
        self.assertEqual(tab._filter().suspects, frozenset({'MD1AAA', 'MD3CCC'}))

    def config(self, client):
        from gui.routing import tab_config
        with patch.object(tab_config, 'ui_client_of', lambda _win: client):
            return self.build(tab_config.ConfigTab)

    def test_config_read_only_keeps_the_stored_values(self):
        tab = self.config(NS(origin='net', role='operator'))
        self.assertIn('disabled', tab._stab_mode.state())
        stored = dict(tab._cfg.get('stability') or {})
        tab._stab_trusted.set('MD7XXX')
        self.assertEqual(dict(tab._collect().get('stability') or {}), stored)

    def test_config_local_admin_writes_mode_and_trusted(self):
        tab = self.config(NS(origin='local', role='admin'))
        self.assertNotIn('disabled', tab._stab_mode.state())
        tab._stab_mode.current(sm.MODES.index('active'))
        tab._stab_trusted.set('md1aaa, MD2BBB')
        stab = tab._collect()['stability']
        self.assertEqual((stab['mode'], stab['trusted']), ('active', ['MD1AAA', 'MD2BBB']))

    def test_config_stability_on_the_autorouting_page(self):
        """PRIO 124 (user 28.12.): below the autorouting filter, not in the right column beside the save
        buttons (there it looked like a part of every sub tab, IP ...)"""
        tab = self.config(NS(origin='local', role='admin'))

        def page(widget):
            while widget.master is not tab._nb:
                widget = widget.master
                if widget is tab:
                    return None
            return widget
        self.assertIsNotNone(page(tab._stab_mode))
        self.assertIs(page(tab._stab_mode), page(tab._auto_loc))
        self.assertIs(page(tab._stab_entry), page(tab._auto_loc))


if __name__ == '__main__':
    unittest.main()
