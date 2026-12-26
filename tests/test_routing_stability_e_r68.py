"""
PRIO 96 stage E, core part (doc/protokolle/ROUTING_STABILITAET.md §9.1, 9.3, 9.4): the snapshot key `stability`,
the audit columns of the route audit, one audit entry per change and no remote way that writes routing.stability.
Calls made up (MD<n>xxx).
"""
import cli  # noqa: F401  (import order)
import glob
import os
import unittest
from unittest import mock

from core.routing import stability as st
from core.routing.routing_db import Peer
from core.statistics.route_findings import STAB_COLUMNS

H = 3600


class TestSnapshot(unittest.TestCase):
    def test_fields_follow_the_counters(self):
        s = st.Stability(clock=lambda: 9 * H + 5)
        s.configure(dict(mode='active', demote_hits=2))
        peer = Peer(dict(call='MD2NBA', port_id=1))
        s._add(peer, 'p3')
        s._add(peer, 'p3')
        snap = s.snapshot()
        self.assertEqual((snap['mode'], snap['demoted'], snap['held']), ('active', 1, 0))
        row = snap['nbr']['MD2NBA|1']
        self.assertEqual((row['p3'], row['demoted']), (2, True))
        self.assertTrue(set(st.COUNT_KEYS) <= set(row))

    def test_off_is_empty(self):
        s = st.Stability()
        s.configure(dict(mode='off'))
        self.assertEqual(s.snapshot(), {})

    def test_engine_part(self):
        from core.routing.engine import SNAP_PARTS
        self.assertIn('stability', SNAP_PARTS)


class TestHourRecordDemoted(unittest.TestCase):
    def test_demoted_hour_counted_and_carried_into_the_next_hour(self):
        now = [9 * H + 5]
        s = st.Stability(clock=lambda: now[0])
        s.configure(dict(mode='active', demote_hits=1))
        s._add(Peer(dict(call='MD2NBA', port_id=0)), 'p4')
        self.assertEqual(s.record_for(9)['nbr']['MD2NBA|0']['demoted'], 1)
        now[0] += H
        self.assertEqual(s.record_for(10)['nbr']['MD2NBA|0']['demoted'], 1, 'still demoted in the next hour')


class TestAuditColumns(unittest.TestCase):
    def provider(self, records):
        from core.routing.route_stat_provider import NetRomRoutesProvider as RouteStatProvider
        prov = RouteStatProvider.__new__(RouteStatProvider)
        prov._engine = lambda: None
        return prov._stab_sums(records)

    def test_sums_over_hours_with_records(self):
        rec = dict(t=9 * H, stability=dict(nbr={'MD2NBA|0': dict(p3=2, hold_s=30, demoted=1)}))
        rec2 = dict(t=10 * H, stability=dict(nbr={'MD2NBA|0': dict(p3=1, demoted=0)}))
        old = dict(t=8 * H)                                  # before R68: no record
        vals = dict(zip(STAB_COLUMNS, self.provider([old, rec, rec2])('MD2NBA', 0)))
        self.assertEqual((vals['p3'], vals['hold_s'], vals['demoted_h'], vals['flood']), (3, 30, 1, 0))

    def test_no_record_in_the_range_is_dash(self):
        self.assertEqual(self.provider([dict(t=8 * H)])('MD2NBA', 0), [None] * len(STAB_COLUMNS))

    def test_columns_in_the_table(self):
        from core.routing.route_stat_provider import NEIGHBOUR_DEFS
        self.assertEqual(tuple(d[0] for d in NEIGHBOUR_DEFS)[-len(STAB_COLUMNS):], STAB_COLUMNS)


class TestAuditEntry(unittest.TestCase):
    def test_one_entry_per_changed_key_not_at_start(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            s = st.Stability()
            s.configure(dict(mode='observe', trusted=['MD2NBA']))            # start: no change
            self.assertFalse(sec.audit.called)
            s.configure(dict(mode='active', trusted=['MD3NBB']))
        calls = {c.kwargs['key']: c.kwargs for c in sec.audit.call_args_list}
        self.assertEqual(set(calls), {'mode', 'trusted'})
        self.assertEqual((calls['mode']['old'], calls['mode']['new']), ('observe', 'active'))
        self.assertEqual((calls['trusted']['added'], calls['trusted']['removed']), ('MD3NBB', 'MD2NBA'))
        for c in sec.audit.call_args_list:
            self.assertEqual(c.args[:2], ('routing', 'stability_set'))

    def test_broken_audit_never_stops_the_setting(self):
        with mock.patch('core.security.get_security', side_effect=RuntimeError('x')):
            s = st.Stability()
            s.configure({})
            s.configure(dict(mode='active'))
        self.assertTrue(s.active)


class TestNoRemoteWay(unittest.TestCase):
    """ 9.4/9.5: PRP remote admin, remote GUI and system web never write routing.stability """
    def test_prp_remote_admin(self):
        from cfg.schema import remote_write_refused
        from prp.prp_admin.prp_admin_modules import prpAdminMod_config as prp
        for path in ('routing.stability.mode', 'routing.stability.trusted', 'routing.stability.echo_hold_s'):
            with self.subTest(path=path):
                self.assertTrue(remote_write_refused(path))
        self.assertIn('routing', prp._PROTECTED_TOP_KEYS)

    def test_remote_gui(self):
        from core.ui_port import commands
        import core.ui_port.cfg_port  # noqa: F401  (registers cfg.set)
        import core.routing.routing_ui_port  # noqa: F401  (registers routing.*)
        for name in ('cfg.set', 'cfg.set_many'):
            with self.subTest(name=name):
                if name not in commands.COMMANDS:
                    continue
                with self.assertRaises(commands.CommandRefused):
                    commands.check('net', 'admin', name, {'area': 'routing', 'value': {}, 'base_version': 0})
        for name in [n for n in commands.COMMANDS if n.startswith('routing.') and 'stab' in n]:
            self.assertTrue(commands.COMMANDS[name].local_only, name)

    def test_system_web_writes_no_config(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        bad = ('set_routing_cfg', "'cfg.set'", '"cfg.set"', 'routing_cfg(', 'stability')
        for path in glob.glob(os.path.join(root, 'web', '**', '*.py'), recursive=True):
            with open(path, encoding='utf-8') as f:
                text = f.read()
            for word in bad:
                with self.subTest(file=os.path.relpath(path, root), word=word):
                    self.assertNotIn(word, text)


if __name__ == '__main__':
    unittest.main()
