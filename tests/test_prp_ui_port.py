"""
prp/prp_ui_port.py (KOORDINATION>PRP-57, wish of DEV-GUI): prp.chan and prp.stations for the PRP admin window and
the PRP side bar. Real PRPremote instances (NET/ROM L4 sessions of tests/test_prp_netrom_l4.py), the same station
rule as the admin window (tests/test_prp_admin_station_list.py). Calls MD<n>xxx.
"""
import threading
import unittest
from unittest import mock
from types import SimpleNamespace

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import prp.prp_ui_port  # noqa: F401  (registers prp.chan, prp.stations; the core loads it at start)
from cfg.constant import SERVICE_CH_START
from cli.cliStationIdent import get_station_id_obj
from core.ui_port import COMMANDS, QUERIES, LocalClient, leaks
from core.ui_port.commands import CommandRefused
from core.ui_port.plain import thaw
from core.ui_port.queries import QueryRefused
from gui.prp.admin import admin_window as aw
from prp.prp_const import PRP_VER_ADM_SIG
from tests.log_assert import assert_no_logs
from tests.test_prp_admin_station_list import _connect_idents, _handshake, _listed, _setup
from test_ui_port_s2_facade import Rec, fake_core, rq, tasker_round
from ui_port_area_check import AreaContract

SYSOP = '{PoPT-' + PRP_VER_ADM_SIG + '-4}'
NODE = '{PoPTNode-' + PRP_VER_ADM_SIG + '-4}'


def _core(*conns):
    core = fake_core({int(c.ch_index): c for c in conns})
    core.ui_tasker_thread = threading.current_thread()      # queries run inline, as in the core tasker round
    return core


class TestPrpUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'prp.prp_ui_port'
    AREA = 'prp'
    SAMPLE_ARGS = {'ch_id': 1, 'uid': 'MD1ABC-uid', 'updates': {'cli_esc': True}, 'wish': {'rem_mon_port': 1}}

    def make_core(self):
        a, b = _setup(SYSOP, SYSOP)
        _connect_idents(a, b, SYSOP, SYSOP)
        return _core(a, b)


class TestPrpChan(unittest.TestCase):
    def setUp(self):
        self.a, self.b = _setup(SYSOP, NODE)
        _connect_idents(self.a, self.b, SYSOP, NODE)
        self.core = _core(self.a, self.b)
        self.addCleanup(self.core.ui_jobs.stop, 2.0)

    def chan(self, ch_id, role='operator'):
        return rq(self.core, role, 'prp.chan', {'ch_id': ch_id})

    def test_before_and_after_handshake(self):
        self.assertEqual(self.chan(1), {'ch_id': 1, 'uid': str(self.a.prp.uid), 'call': self.a.prp.to_call_str,
                                        'station': True, 'state': 'none'})
        self.assertFalse(self.chan(2)['station'], 'the node side controls nothing')
        _handshake(self.a, self.b)                          # the pair logs in on its own (prp_auto_login)
        self.a.prp.prp_state_manager.remote['login_ok'] = False
        self.assertEqual(self.chan(1)['state'], 'handshake')

    def test_logged_in_at_the_remote_is_admin(self):
        _handshake(self.a, self.b)
        self.a.prp.prp_state_manager.remote['login_ok'] = True
        self.assertEqual(self.chan(1)['state'], 'admin')

    def test_channel_without_prp_or_connection(self):
        self.assertIsNone(self.chan(7))
        self.core.conns[3] = SimpleNamespace(ch_index=3, prp=SimpleNamespace(uid='x'))   # stub, not a PRPremote
        self.assertIsNone(self.chan(3))

    def test_bad_channel_refused(self):
        for ch in (-1, 10001):
            with self.subTest(ch=ch), self.assertRaises(ValueError):
                self.chan(ch)

    def test_role_and_local_only(self):
        with self.assertRaises(QueryRefused):
            self.chan(1, role='viewer')
        with self.assertRaises(QueryRefused):
            rq(self.core, 'operator', 'prp.chan', {'ch_id': 1}, origin='net')
        for name in ('prp.chan', 'prp.stations'):
            self.assertEqual((QUERIES[name].role, QUERIES[name].local_only), ('operator', True))

    def test_unreadable_state_fails_closed(self):
        """ a link whose state cannot be read is 'none', never 'admin', and it is logged """
        _handshake(self.a, self.b)
        self.a.prp.prp_state_manager.remote['login_ok'] = True
        broken = type('Broken', (), {'__getattr__': lambda s, n: (_ for _ in ()).throw(AttributeError(n))})
        self.a.prp._handshake = broken()
        with self.assertLogs(level='WARNING') as logs:
            self.assertEqual(self.chan(1)['state'], 'none')
        self.assertTrue(any('PRP facade' in r for r in logs.output), logs.output)


class TestPrpStations(unittest.TestCase):
    def stations(self, *conns):
        core = _core(*conns)
        self.addCleanup(core.ui_jobs.stop, 2.0)
        return rq(core, 'operator', 'prp.stations')

    def test_same_list_as_the_admin_window(self):
        cases = ((SYSOP, NODE), (SYSOP, SYSOP), (NODE, SYSOP))
        for own_a, own_b in cases:
            with self.subTest(a=own_a, b=own_b):
                a, b = _setup(own_a, own_b)
                _connect_idents(a, b, own_a, own_b)
                got = self.stations(a, b)
                self.assertEqual({r['uid'] for r in got}, _listed([a, b]))
                self.assertEqual([r['ch_id'] for r in got], sorted(r['ch_id'] for r in got))

    def test_rows_and_states(self):
        a, b = _setup(SYSOP, SYSOP)
        _handshake(a, b)
        a.prp.prp_state_manager.remote['login_ok'] = True
        with assert_no_logs(self, level='WARNING'):
            got = self.stations(a, b)
        self.assertEqual(got, [{'ch_id': 1, 'uid': str(a.prp.uid), 'call': a.prp.to_call_str, 'state': 'admin'},
                               {'ch_id': 2, 'uid': str(b.prp.uid), 'call': b.prp.to_call_str,
                                'state': 'handshake'}])

    def test_service_channel_and_no_prp_left_out(self):
        a, b = _setup(SYSOP, SYSOP)
        _connect_idents(a, b, SYSOP, SYSOP)
        b.ch_index = SERVICE_CH_START
        self.assertEqual([r['ch_id'] for r in self.stations(a, b)], [1])
        a.cli.stat_identifier = get_station_id_obj('[FBB-7.0.11-AB1FHMRX$]')
        b.ch_index = 2
        b.cli.stat_identifier = None
        b.cli.get_own_stat_identy = lambda: None
        self.assertEqual(self.stations(a, b), [])

    def test_no_connections_readable(self):
        core = _core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.get_all_connections = lambda: (_ for _ in ()).throw(RuntimeError('gone'))
        with self.assertLogs(level='WARNING'):
            self.assertEqual(rq(core, 'operator', 'prp.stations'), [])


class TestWindowUsesTheSameRule(unittest.TestCase):
    def test_admin_window_helpers_are_the_shared_ones(self):
        """ R62: the rule lives in prp_station_view only (the core's snapshots use it); the window no longer
        imports it (a core import), so it has no copy of its own that could differ """
        from prp import prp_station_view as sv
        for name in ('controls_remote', 'user_channel', 'prp_capable'):
            self.assertTrue(callable(getattr(sv, name)), name)
            self.assertFalse(hasattr(aw, name), name)


class _Step1(unittest.TestCase):
    """ R56 step 1: snapshot prp.station_states and the prp.* commands, against real PRPremote instances """
    PASSWORD = 'geheim'         # the login password of the test pair (tests/test_prp_netrom_l4._pair)

    def setUp(self):
        self.a, self.b = _setup(SYSOP, NODE)
        _connect_idents(self.a, self.b, SYSOP, NODE)
        self.a.prp._rights.get_prp_auto_login = lambda call: False      # login by command only
        self.core = _core(self.a, self.b)
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.rec = Rec()
        self.clients = {}
        snap = QUERIES['prp.station_states']          # built every 0.2 s of wall time; here in every round
        self.addCleanup(setattr, snap, 'refresh_s', snap.refresh_s)
        snap.refresh_s = 0.0
        # the owner of the link (R72 F2, check_writable): tests/test_chan_write_guard_r71 TestPrpAndRouting
        p = mock.patch('prp.prp_ui_port.check_writable')
        p.start()
        self.addCleanup(p.stop)

    def client(self, role):
        if role not in self.clients:
            self.clients[role] = c = LocalClient(self.core, role=role)
            c.subscribe(self.rec, kinds={'job_done'})
        return self.clients[role]

    def run_cmd(self, name, role='admin', **args):
        args.setdefault('ch_id', 1)
        args.setdefault('uid', str(self.a.prp.uid))
        self.client(role).call(name, **args)
        tasker_round(self.core)
        return [f for k, f in self.rec.got if k == 'job_done'][-1]

    def pump(self, n=10):
        for _ in range(n):
            self.a.cron()
            self.b.cron()

    def rows(self):
        tasker_round(self.core)
        return thaw(self.client('admin').query('prp.station_states'))

    def handshake(self):
        self.assertTrue(self.run_cmd('prp.handshake', role='operator')['ok'])
        self.pump()
        self.assertTrue(self.a.prp.is_handshake)


class TestStationStates(_Step1):
    def test_rows_of_the_station_list_only(self):
        rows = self.rows()
        self.assertEqual(set(rows), {str(self.a.prp.uid)})       # the node side controls nothing
        row = rows[str(self.a.prp.uid)]
        self.assertEqual((row['ch_id'], row['call'], row['state'], row['handshake']),
                         (1, self.a.prp.to_call_str, 'none', False))
        self.assertEqual(set(row['rem']), set(prp.prp_ui_port.READ_KEYS))
        self.assertIsNone(row['admin_ok'])
        self.assertEqual(leaks.find_secrets(row), [], 'no secret even under admin')

    def test_after_handshake_and_login(self):
        self.handshake()
        self.assertTrue(self.run_cmd('prp.login')['ok'])
        self.pump(20)
        row = self.rows()[str(self.a.prp.uid)]
        self.assertEqual((row['state'], row['handshake'], row['rem']['login_ok']), ('admin', True, True))
        self.assertTrue(row['rem_ident'].startswith('PoPTNode'))
        self.assertNotIn(self.PASSWORD, repr(row))

    def test_role_admin_local_only(self):
        q = QUERIES['prp.station_states']
        self.assertEqual((q.role, q.local_only), ('admin', True))
        with self.assertRaises(QueryRefused):
            rq(self.core, 'operator', 'prp.station_states')

    def test_unreadable_station_left_out(self):
        self.a.prp.prp_state_manager._pending_remote_states = None      # dict() of it raises TypeError
        with self.assertLogs(level='WARNING') as logs:
            self.assertEqual(prp.prp_ui_port._station_states(self.core), {})
        self.assertTrue(any('not readable' in r for r in logs.output), logs.output)


class TestCommands(_Step1):
    def test_roles_and_local_only(self):
        roles = {'prp.handshake': 'operator', 'prp.disco': 'operator', 'prp.login': 'admin', 'prp.logout': 'admin',
                 'prp.rem_mon_wish': 'admin', 'prp.state_update': 'admin'}
        for name, role in roles.items():
            with self.subTest(name):
                self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only), (role, True))
        with self.assertRaises(CommandRefused):
            self.client('operator').call('prp.login', ch_id=1, uid=str(self.a.prp.uid))

    def test_station_changed_or_gone(self):
        self.assertEqual(self.run_cmd('prp.handshake', uid='other')['error'], 'station changed')
        self.assertEqual(self.run_cmd('prp.handshake', ch_id=7)['error'], 'no PRP on this channel')
        self.assertFalse(self.a.prp.is_handshake_pending, 'nothing started')

    def test_login_password_never_in_job_done_or_log(self):
        self.handshake()
        with self.assertLogs(level='DEBUG') as logs:
            done = self.run_cmd('prp.login')
            self.pump(20)
        self.assertTrue(done['ok'], done)
        self.assertTrue(self.a.prp.get_rem_state_by_key('login_ok'))
        self.assertNotIn(self.PASSWORD, repr(self.rec.got))
        self.assertFalse([r for r in logs.output if self.PASSWORD in r])

    def test_login_without_password_fails_with_reason(self):
        self.handshake()
        self.a.prp._rights.get_auth_password = lambda call: ''
        self.a.prp._rights.get_prp_secret = lambda call: None       # N169: no stored PRP secret
        self.a.prp._rights.get_sys_password = lambda call: ''
        done = self.run_cmd('prp.login')
        self.assertFalse(done['ok'])
        self.assertIn('no password', done['error'])

    def test_logout_resets_admin_answer(self):
        from prp.prp_admin.prpAdmin_client import get_admin_client
        self.handshake()
        self.run_cmd('prp.login')
        self.pump(20)
        get_admin_client(self.a.prp).admin_ok = True
        self.assertTrue(self.run_cmd('prp.logout')['ok'])
        self.pump(20)
        self.assertFalse(self.a.prp.get_rem_state_by_key('login_ok'))
        self.assertIsNone(get_admin_client(self.a.prp).admin_ok)

    def test_disco_needs_handshake(self):
        self.assertEqual(self.run_cmd('prp.disco', role='operator')['error'], 'no handshake')

    def test_state_update_white_list_and_send(self):
        self.handshake()
        bad = self.run_cmd('prp.state_update', updates={'login_ok': True})
        self.assertFalse(bad['ok'])
        self.assertIn('not allowed', bad['error'])
        long = self.run_cmd('prp.state_update', updates={'rem_mon_incl': ['MD1AAA'] * 65})
        self.assertFalse(long['ok'])
        self.assertTrue(self.run_cmd('prp.state_update', updates={'cli_esc': True}, own=True)['ok'])
        self.pump(10)
        self.assertTrue(self.a.prp.get_own_states['cli_esc'])
        self.assertTrue(self.b.prp.get_own_states['cli_esc'], 'the remote took it')
        same = self.run_cmd('prp.state_update', updates={'cli_esc': True})
        self.assertFalse(same['ok'], 'the remote has it: nothing sent')

    def test_rem_mon_wish(self):
        self.assertTrue(self.run_cmd('prp.rem_mon_wish', wish={'rem_mon_port': 2, 'rem_mon_incl': ['MD1AAA']})['ok'])
        self.assertEqual(self.a.prp.rem_mon_wish, {'rem_mon_port': 2, 'rem_mon_incl': ['MD1AAA']})
        self.assertFalse(self.run_cmd('prp.rem_mon_wish', wish={'cli_esc': True})['ok'])


class TestSecurityR56Step1(_Step1):
    """ SECURITY>KOORDINATION-266 (hunt DEV-Security/jagd_r53/test_sec_hunt_prp_r56.py): S1 only listed stations,
    S2 values by range, S3 values of the remote logged clean, K1 no memory address """

    def b_cmd(self, name, **args):
        return self.run_cmd(name, ch_id=2, uid=str(self.b.prp.uid), **args)

    def test_s1_commands_only_to_listed_stations(self):
        self.assertNotIn(str(self.b.prp.uid), self.rows())            # the node side controls nothing
        for name, args in (('prp.handshake', {}), ('prp.disco', {}), ('prp.login', {}), ('prp.logout', {}),
                           ('prp.state_update', {'updates': {'cli_esc': True}}),
                           ('prp.rem_mon_wish', {'wish': {'rem_mon_port': 1}}),
                           ('prp.admin_request', {'token': 'h1', 'sub_op': 'PING'})):
            with self.subTest(name):
                done = self.b_cmd(name, **args)
                self.assertFalse(done['ok'], f'{name} accepted for a link outside the station list')
                self.assertEqual(done['error'], 'not a station of the list')
        self.assertFalse(self.b.prp.is_handshake_pending or self.b.prp.is_handshake)

    def test_s1_unreadable_station_is_refused(self):
        from unittest import mock
        from core.ui_port.jobs import JobFailed
        with mock.patch.object(prp.prp_ui_port, 'is_station', side_effect=AttributeError('x')), \
                self.assertLogs(level='WARNING'), self.assertRaises(JobFailed) as ctx:
            prp.prp_ui_port._target(self.core, 1, str(self.a.prp.uid))      # not via a core round: the snapshot
        self.assertEqual(str(ctx.exception), 'not a station of the list')   # would throttle its own warning

    def test_s2_values_by_range(self):
        self.handshake()
        bad = [{'rem_mon_port': -10 ** 12}, {'rem_mon_port': 20}, {'log_src': 'x' * 100000}, {'log_src': 256},
               {'log_level': 25}, {'log_wait': 601}, {'batch_wait': -1}, {'batch_mode': 'turbo'},
               {'cli_esc': 1}, {'rem_mon_incl': ['A' * 100000]}, {'rem_mon_incl': ['MD1AAA\r//ECHO x']},
               {'rem_mon_excl': ['md1aaa']}, {'rem_mon_incl': [3]}]
        for updates in bad:
            with self.subTest(updates=repr(updates)[:40]):
                self.assertFalse(self.run_cmd('prp.state_update', updates=updates)['ok'])
        self.assertNotIn(PRP_OPT_STATE_UPDATE_KEY, self.a.prp.prp_state_manager.pending_states)
        done = self.run_cmd('prp.state_update', updates={'rem_mon_incl': ['MD1AAA\r//ECHO x']})
        self.assertNotIn('\r', done['error'])
        good = {'rem_mon_port': 19, 'log_level': 40, 'log_src': 255, 'log_wait': 600, 'batch_wait': 45,
                'batch_mode': 'on', 'rem_mon_incl': ['MD1AAA', 'MD2BBB-15']}
        self.assertTrue(self.run_cmd('prp.state_update', updates=good)['ok'])
        self.assertFalse(self.run_cmd('prp.rem_mon_wish', wish={'rem_mon_port': -1})['ok'])

    def test_s3_values_of_the_remote_logged_clean(self):
        sm = self.a.prp.prp_state_manager
        with self.assertLogs(level='ERROR') as logs:
            sm.update_own({'batch_mode': 'x\r\n2026-12-24 ERROR fake line' + 'y' * 500})
        line = '\n'.join(logs.output)
        self.assertNotIn('\r', line)
        self.assertEqual(line.count('\n'), 0, 'one line, no injected one')
        self.assertLess(len(line), 300)
        from tests.log_assert import assert_no_logs
        with assert_no_logs(self, level='ERROR'):                 # the same link and key again: throttled
            sm.update_own({'batch_mode': 'again'})

    def test_k1_inst_is_a_running_number(self):
        row = self.rows()[str(self.a.prp.uid)]
        self.assertNotEqual(row['inst'], id(self.a.prp))
        self.assertEqual(row['inst'], self.rows()[str(self.a.prp.uid)]['inst'], 'stable for the same link')


PRP_OPT_STATE_UPDATE_KEY = 26       # prp_const.PRP_OPT_STATE_UPDATE


class TestStationProxy(_Step1):
    """ gui/prp/admin/station_proxy.py: the tabs' reads from the row, their writes as commands """

    def proxy(self):
        from gui.prp.admin.station_proxy import StationProxy
        owner = SimpleNamespace(ui_client=self.client('admin'), ui_collector=SimpleNamespace(job_waiters={}))
        return StationProxy(owner, self.rows()[str(self.a.prp.uid)])

    def test_reads_and_pending(self):
        from prp.prp_const import PRP_OPT_STATE_UPDATE
        self.handshake()
        p = self.proxy()
        self.assertTrue(p.is_handshake)
        cur = p.get_rem_state_by_key('cli_esc')
        self.assertFalse(p.send_remote_state_update({'cli_esc': cur}), 'no difference: nothing sent')
        self.assertTrue(p.send_remote_state_update({'batch_wait': 45}))
        self.assertIn('batch_wait', p.prp_state_manager.pending_states[PRP_OPT_STATE_UPDATE])
        tasker_round(self.core)                            # the command runs
        self.pump(10)
        p.update(self.rows()[p.uid])
        self.assertEqual(p.get_rem_state_by_key('batch_wait'), 45)
        self.assertNotIn(PRP_OPT_STATE_UPDATE, p.prp_state_manager.pending_states)

    def test_wish_sent_only_when_changed(self):
        p = self.proxy()
        p.rem_mon_wish = {'rem_mon_port': 3}
        tasker_round(self.core)
        p.rem_mon_wish = {'rem_mon_port': 3}               # the same: no second command
        tasker_round(self.core)
        self.assertEqual(len([f for k, f in self.rec.got if k == 'job_done']), 1)
        self.assertEqual(self.a.prp.rem_mon_wish, {'rem_mon_port': 3})

def setUpModule():
    """ PRP-137: every core round of these tests builds every due snapshot - with the round's REFRESH_BUDGET_S
    (0.1 s) a slow host left the newest one for the next round and the test read the old state (flake) """
    from unittest import mock as budget_mock
    patch = budget_mock.patch('core.ui_port.queries.REFRESH_BUDGET_S', 60.0)
    patch.start()
    unittest.addModuleCleanup(patch.stop)


if __name__ == '__main__':
    unittest.main()
