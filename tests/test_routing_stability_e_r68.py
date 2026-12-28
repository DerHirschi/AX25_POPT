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


class TestAuditWho(unittest.TestCase):
    def run_change(self, note=None, trusted_new=('MD3NBB',)):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            s = st.Stability()
            s.configure(dict(mode='observe', trusted=['MD2NBA', 'MD3NBB']))
            new = dict(mode='active', trusted=list(trusted_new))
            if note:
                s.change_by(note, new)
            s.configure(new)
        return sec.audit.call_args_list

    def test_same_trusted_other_order_and_case_no_entry(self):
        calls = self.run_change(trusted_new=('md3nbb', 'MD2NBA'))
        self.assertEqual([c.kwargs['key'] for c in calls], ['mode'])

    def test_who_from_the_ui_command_else_console(self):
        from core.ui_port.actor import running, who_of, current
        self.assertEqual(who_of('local', 'admin', 'MD1ABC'), 'MD1ABC (admin)')
        self.assertEqual(who_of('local', 'admin'), 'local')
        with running('MD1ABC (admin)'):
            self.assertEqual(current(), 'MD1ABC (admin)')
        self.assertEqual(current(), '')
        self.assertTrue(all(c.kwargs['by'] == 'MD1ABC (admin)' for c in self.run_change('MD1ABC (admin)')))
        self.assertTrue(all(c.kwargs['by'] == 'system' for c in self.run_change()))
        self.assertTrue(all(c.kwargs['by'] == 'console' for c in self.run_change('console')))

    def test_failed_set_by_a_then_another_way_is_not_a(self):
        """ CORE-60: cfg.set by A fails (stale) - the next change from the console is not named A """
        from core.ui_port import cfg_port
        from core.ui_port.actor import running
        stab = st.Stability()
        stab.configure({})
        core = mock.Mock()
        core.get_routing_engine.return_value = mock.Mock(stability=stab)
        cfg = mock.Mock(_cfg_lock=None)
        cfg.set_area.side_effect = ValueError('StaleVersion')
        value = {'stability': {'mode': 'active'}}
        with mock.patch.object(cfg_port, '_cfg', return_value=cfg), \
                mock.patch.object(cfg_port, '_with_core_fields', side_effect=lambda c, a, v: v), \
                running('MDA (admin)'), self.assertRaises(cfg_port.JobFailed):
            cfg_port._cfg_set(core, 'routing', value, 1)
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            stab.configure({'mode': 'active'})                  # the same value, from another way
        self.assertEqual([c.kwargs['by'] for c in sec.audit.call_args_list], ['system'])

    def test_writer_counts_for_its_one_entry_only(self):
        """ KOORDINATION: A sets successfully, 1 s later a change as system: the audit says system """
        now = [1000.0]
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec), mock.patch('time.time', lambda: now[0]):
            stab = st.Stability()
            stab.configure({})
            stab.change_by('MDA (admin)', {'mode': 'active'})
            stab.configure({'mode': 'active'})                  # A's save applied
            now[0] += 1
            stab.configure({'mode': 'off'})                     # internal change, nobody noted
        self.assertEqual([c.kwargs['by'] for c in sec.audit.call_args_list], ['MDA (admin)', 'system'])

    def test_noted_writer_expires(self):
        stab = st.Stability()
        stab.configure({})
        stab.change_by('MDA (admin)', {'mode': 'active'})
        sec = mock.Mock()
        later = st.time.time() + st.CHANGE_BY_S + 1
        with mock.patch('core.security.get_security', return_value=sec), mock.patch('time.time', lambda: later):
            stab.configure({'mode': 'active'})
        self.assertEqual(sec.audit.call_args.kwargs['by'], 'system')

    def test_cli_command_runs_as_console(self):
        from cli.cli_main import cliMain
        from core.ui_port.actor import current
        seen = []
        src = open(cliMain.__file__, encoding='utf-8').read()
        self.assertIn("with running('console'):", src)
        with cliMain.running('console'):
            seen.append(current())
        self.assertEqual(seen, ['console'])

    def test_admin_write_notes_the_ui_user(self):
        from core.routing.admin import _note_stability_writer
        from core.ui_port.actor import running
        eng = mock.Mock()
        with running('local'):
            _note_stability_writer(eng, {'stability': {'mode': 'active'}})
        who, cfg = eng.stability.change_by.call_args.args
        self.assertEqual((who, cfg), ('local', {'mode': 'active'}))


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
                    commands.check('net', 'operator', name,     # a network admin: S4 core_only (net_admin)
                                   {'area': 'routing', 'value': {}, 'base_version': 0})
        for name in [n for n in commands.COMMANDS if n.startswith('routing.') and 'stab' in n]:
            self.assertTrue(commands.COMMANDS[name].local_only, name)

    def test_system_web_writes_no_config(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        bad = ('set_routing_cfg', "'cfg.set'", '"cfg.set"', "'cfg.patch'", '"cfg.patch"', 'routing_cfg(',
               'stability')
        for path in glob.glob(os.path.join(root, 'web', '**', '*.py'), recursive=True):
            with open(path, encoding='utf-8') as f:
                text = f.read()
            if os.path.relpath(path, root) == os.path.join('web', 'sys_bridge.py'):
                # KOORDINATION>WEB-44 (R76, P100 W2): the settings form SENDS cfg.patch as a facade command - one
                # line, FORM_COMMAND; its way (ActionGate, facade 'call') checks test_proto_routing_stability_e_tw
                self.assertEqual(text.count("FORM_COMMAND = 'cfg.patch'"), 1)
                text = text.replace("FORM_COMMAND = 'cfg.patch'", '')
            for word in bad:
                with self.subTest(file=os.path.relpath(path, root), word=word):
                    self.assertNotIn(word, text)


if __name__ == '__main__':
    unittest.main()
