"""PRIO 98 (200 ms bar, R68, WARTESTELLEN_R67 #4): the MH window refreshes every 2 s and waited each time for
mh.list, mh.axip (gui/guiMH/mh_facade.py) and dama.ports (guiMH._dama_own) - 13 + 13 + 11 rounds in the smoke.
With an owner FacadeMH keeps them in a QueryCache: the first read waits, later reads give the last answer and
renew it over query_async; a failed renewal keeps the last answer and is logged once; after a reset the next
read waits. Without an owner (tests, old callers) as before. Real LocalClient and collector (tests/round_world);
Tk-free. Counter-check: on the base every refresh waited."""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMH import guiMH, mh_facade
from log_assert import assert_no_logs
from round_world import RoundWorld

LIST_ARGS = {'sort': (str, 'last'), 'reverse': (bool, False), 'port_id': (int, -1), 'offset': (int, 0),
             'limit': (int, 500)}


def _row(call):
    return {'call': call, 'port_id': 0, 'last_seen': 1700000100.0, 'first_seen': 1700000000.0}


class TestMhRounds(unittest.TestCase):
    def setUp(self):
        self.calls = ['MD1XA']
        self.axip_refused = False
        self.world = RoundWorld(self, {
            'mh.list': (self._list, LIST_ARGS),
            'mh.axip': (self._axip, {'port_id': (int, -1)}),
            'dama.ports': lambda core: [{'port_id': 0, 'name': 'P0', 'slave': None, 'master': None}],
            'mh.alarm_cfg': lambda core: {}})
        self.clock = [0.0]
        self.mh = mh_facade.FacadeMH(self.world.main.ui_client, clock=lambda: self.clock[0], owner=self.world.main)
        self.world.waited.clear()

    def _list(self, core, sort, reverse, port_id, offset, limit):
        rows = [_row(c) for c in self.calls]
        return {'total': len(rows), 'offset': offset, 'rows': rows[offset:offset + limit]}

    def _axip(self, core, port_id):
        if self.axip_refused:
            raise PermissionError('admin only')
        return [{'call': 'MD1XA', 'port_id': 0, 'addr': ['192.0.2.7', 10093], 'fail': 1}]

    def _refresh(self):
        """ one MH refresh of the window: the list (with the AXIP columns) and the DAMA marks """
        self.clock[0] += 2.0
        calls = [e.own_call for e in self.mh.get_sort_mh_entry().values()]
        guiMH._dama_own(None, self.mh)
        return calls

    def test_one_wait_then_renewed_without_waiting(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertEqual(self._refresh(), ['MD1XA'])
            self.calls.append('MD2XB')
            self.assertEqual(self._refresh(), ['MD1XA'])                    # the last answer, renewal on the way
            self.assertTrue(self.world.settle())
            self.assertEqual(self._refresh(), ['MD1XA', 'MD2XB'])
            self.assertTrue(self.world.settle())
            for _ in range(5):
                self._refresh()
                self.world.settle()
        self.assertEqual(sorted(self.world.waited), ['dama.ports', 'mh.axip', 'mh.list'])
        self.assertIn('mh.list', self.world.sent)
        ent = list(self.mh.get_sort_mh_entry().values())[0]
        self.assertEqual((ent.axip_add, ent.axip_fail), (('192.0.2.7', 10093), 1))

    def test_dama_marks_from_the_kept_rows(self):
        self.assertEqual(guiMH._dama_own(None, self.mh), {})               # no master: no marks
        self.assertEqual(self.mh.dama_ports()[0]['name'], 'P0')
        self.assertEqual(self.world.waited, ['dama.ports'])

    def test_failed_renewal_keeps_the_last_answer_logged_once(self):
        self._refresh()
        self.axip_refused = True
        with self.assertLogs('PoPT', 'WARNING') as logs:
            for _ in range(4):
                self.assertEqual(self._refresh(), ['MD1XA'])
                self.world.settle()
        self.assertEqual(len([m for m in logs.output if 'mh.axip' in m]), 1)
        ent = list(self.mh.get_sort_mh_entry().values())[0]
        self.assertEqual(ent.axip_fail, 1)                                  # the last answer stays

    def test_after_a_reset_the_next_read_waits(self):
        self._refresh()
        self.calls[:] = []
        self.mh.invalidate()
        self.assertEqual(self._refresh(), [])
        self.assertEqual(self.world.waited.count('mh.list'), 2)

    def test_close_cancels(self):
        self._refresh()
        self._refresh()                                     # renewals on the way
        with mock.patch('gui.guiMain.ui_access.core_query_cancel') as cancel:
            self.mh.close()
        self.assertTrue(cancel.called)

    def test_without_owner_as_before(self):
        mh = mh_facade.FacadeMH(self.world.main.ui_client, clock=lambda: self.clock[0])
        self.world.waited.clear()
        for _ in range(3):
            self.clock[0] += 2.0
            mh.get_sort_mh_entry()
        self.assertEqual(self.world.waited.count('mh.list'), 3)
        self.assertEqual(self.world.sent, [])


class TestWindowWiring(unittest.TestCase):
    def test_window_gives_its_main_window(self):
        with open(guiMH.__file__, encoding='utf-8') as f:
            text = f.read()
        self.assertIn('owner=root_win)', text)
        self.assertIn("_dama_own(getattr(self, '_root_win', None), getattr(self, '_mh', None))", text)
        self.assertIn('self._mh.invalidate()', text)

    def test_dama_own_old_way_still_quiet(self):
        root = SimpleNamespace(get_ui_client=lambda: None)
        self.assertEqual(guiMH._dama_own(root), {})


if __name__ == '__main__':
    unittest.main()
