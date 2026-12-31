""" GCV-37 (TESTWACHE-452, KOORDINATION>BBS-304, 31.12.): Diagnostics > Counters of the local BBS window kept its
port table empty - the core's snapshot store gives a snapshot frozen (mappingproxy, tuples; core/ui_port/queries
freeze), the remote GUI the same over JSON as dicts and lists, and the window read only a dict. The same in
Coordination > WP: the partners of bbs.state for the WP query were empty locally. Local = remote now: the same rows
from the frozen and the JSON form, small and x10. Invented calls (MD<n>xxx) only. """
import json
import unittest
from collections.abc import Mapping
from types import SimpleNamespace
from unittest import mock

from core.ui_port.plain import plain
from core.ui_port.queries import freeze
from gui.bbs_gui.bbs_window import model as bm


def tr(key):
    return {'bw_cnt_free': 'free'}.get(key, key)


def both(value):
    """ (local, remote): the store's frozen form and what the network client gives (JSON, str keys) """
    return freeze(plain(value)), json.loads(json.dumps(plain(value)))


def fwd_q_state(n):
    return {'ports': {i: {'block_timer': 0 if i % 2 else 4e9, 'block_byte_c': i * 10, 'block_tasks': i % 3}
                      for i in range(n)}, 'partners': {f'MD{i % 9 + 1}B{i:02d}': i for i in range(n)}}


def bbs_state(n):
    return {'on': True, 'bbs_call': 'MD1BBS', 'events': [],
            'partners': [{'call': f'md{i % 9 + 1}b{i:02d}', 'state': 'idle', 'q_pn': 0, 'q_bl': 0} for i in range(n)]}


class TestPortRows(unittest.TestCase):
    def test_frozen_is_no_dict(self):
        local, remote = both(fwd_q_state(1))
        self.assertNotIsInstance(local, dict)                  # the trap itself
        self.assertIsInstance(local, Mapping)
        self.assertIsInstance(remote, dict)

    def test_local_equals_remote_small_and_x10(self):
        for n in (1, 10):
            local, remote = both(fwd_q_state(n))
            with self.subTest(n=n):
                rows = bm.port_rows(local, tr, now=1e9)
                self.assertEqual(len(rows), n)
                self.assertEqual(rows, bm.port_rows(remote, tr, now=1e9))
                self.assertEqual([r[1][1] == 'free' for r in rows], [bool(i % 2) for i in range(n)])  # odd: free

    def test_counter_check_a_dict_only_reader_lost_the_ports(self):
        local, _remote = both(fwd_q_state(3))
        old = [p for p, v in (dict(local.get('ports') or {}).items() if isinstance(local, dict) else ())]
        self.assertEqual(old, [])                              # what the window showed before
        self.assertEqual(len(bm.port_rows(local, tr, now=1e9)), 3)

    def test_nothing_readable(self):
        for value in (None, {}, {'ports': None}, {'ports': [1, 2]}, 'x', freeze(plain({'ports': {}}))):
            with self.subTest(value=value):
                self.assertEqual(bm.port_rows(value, tr, now=1e9), [])


class TestWindowReaders(unittest.TestCase):
    """ the two window places over the frozen and the remote form (no Tk: the methods take self only for the owner) """

    def test_wp_partners_local_equals_remote(self):
        from gui.bbs_gui.bbs_window.coord import CoordTabs
        from gui.guiMain import ui_access
        for n in (1, 10):
            local, remote = both(bbs_state(n))
            got = []
            for value in (local, remote):
                with mock.patch.object(ui_access, 'snapshot', lambda _o, _n, v=value: v):
                    got.append(CoordTabs._wp_partners(SimpleNamespace(_root_win=None)))
            with self.subTest(n=n):
                self.assertEqual(len(got[0]), n)
                self.assertEqual(got[0], got[1])
                self.assertTrue(all(c == c.upper() for c in got[0]))

    def test_counters_tab_fills_the_port_table_locally(self):
        from gui.bbs_gui.bbs_window.window import BBSWindow
        from gui.guiMain import ui_access
        for value in both(fwd_q_state(10)):
            shown = []
            table = SimpleNamespace(set_rows=shown.append)
            fake = SimpleNamespace(_root_win=None, _port_table=table, _tr=tr, _ask=lambda *_a: None,
                                   _counters_came=lambda _v: None)
            with mock.patch.object(ui_access, 'snapshot', lambda _o, _n, v=value: v):
                BBSWindow._ask_counters(fake)
            with self.subTest(kind=type(value).__name__):
                self.assertEqual(len(shown), 1)
                self.assertEqual(len(shown[0]), 10)


if __name__ == '__main__':
    unittest.main()
