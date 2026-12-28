"""
PRIO 158 (KOORDINATION>BBS-207, SECURITY>BBS-98): the reachability profile wired into the BBS - the notes of
AutoConnTask and of an incoming partner session, the weekly probe outside an adopted window (it passes the window
and nothing else), taking a suggestion over (only the current one, only conn_window / reach_window / reach_probe of
that partner, through the one save path) and the facade. Invented calls MD<n>xxx, RFC 5737 addresses.
"""
import copy
import datetime
import unittest
from types import SimpleNamespace as NS
from unittest import mock
from unittest.mock import MagicMock, patch

import cli  # noqa: F401  (import order)
from bbs import bbs_fwd_backoff as bo
from bbs import bbs_fwd_reach as fr
from bbs import bbs_main
from bbs.bbs_main import BBS
from schedule.tasks import AutoConnTask as act
from tests import test_bbs_autoconn_script_fail_r49 as sf
from tests import test_bbs_status as ts
from tests.log_assert import assert_no_logs

A = ts.A
NIGHT = {'window_from': '22:00', 'window_to': '06:00', 'window_days': []}
NOON = datetime.datetime(2026, 12, 21, 12, 0).timestamp()           # Monday 12:00, outside NIGHT


def night(dt):
    return dt.hour >= 22 or dt.hour < 6


def filled_reach(call=A, weeks=6):
    reach = fr.FwdReach(persist=False)
    dt = datetime.datetime(2026, 11, 2, 0, 30)
    end = dt + datetime.timedelta(weeks=weeks)
    while dt < end:
        reach.note(call, night(dt), 'a', dt.timestamp())
        dt += datetime.timedelta(hours=1)
    return reach, end.timestamp()


class Notes(unittest.TestCase):
    def setUp(self):
        for p in (patch.object(bo, 'BACKOFF', bo.FwdBackoff()), patch.object(act, 'BBS_LOG'),
                  patch.object(act, 'logger')):
            p.start()
            self.addCleanup(p.stop)
        for target, new in ((act.NoneCLI, '__init__'), (act.NoneCLI, 'cli_exec')):
            p = patch.object(target, new, sf._light_init if new == '__init__' else (lambda cli_self, inp=b'': None))
            p.start()
            self.addCleanup(p.stop)

    def test_reached_once_then_no_fail_at_the_end(self):
        task, conn, bbs = sf.make_task()
        conn.cli.cli_exec(b'*** connected to MD2BBS\r')
        conn.to_call_str = 'MD2BBS'
        conn.bbsFwd_init = MagicMock(return_value=True)
        conn.bbs_connection = MagicMock()
        conn.rx_buf_rawData = b''
        task.crone()
        task.crone()
        conn.l3_state_id = 0
        self.assertFalse(task.crone())
        bbs.note_fwd_reach.assert_called_once_with('MD2BBS', True, 'r')

    def test_failed_try_noted_once(self):
        task, conn, bbs = sf.make_task()
        task._conn_script_to = 0
        task.crone()                                    # the step times out, disconnect
        conn.l3_state_id = 0
        self.assertFalse(task.crone())
        self.assertFalse(task.crone())
        bbs.note_fwd_reach.assert_called_once_with('MD2BBS', False, 'r')

    def test_no_note_without_a_try_on_air(self):
        task = act.AutoConnTask.__new__(act.AutoConnTask)
        task._port_handler = MagicMock()
        task._conf = {'dest_call': 'MD2BBS'}
        task._connection = None
        task._reach_note(False)
        task._port_handler.get_bbs.assert_not_called()

    def test_way(self):
        task = act.AutoConnTask.__new__(act.AutoConnTask)
        for conf, way in (({'via_node': True, 'axip_add': ('192.0.2.7', 10093)}, 'n'),
                          ({'axip_add': ('192.0.2.7', 10093)}, 'a'), ({'axip_add': ('', 0)}, 'r'), ({}, 'r')):
            task._conf = conf
            self.assertEqual(task._reach_way(), way, conf)


class BoxNotes(unittest.TestCase):
    def test_only_configured_partners_and_never_raises(self):
        box = ts.bare_bbs()
        box._fwd_reach = fr.FwdReach(persist=False)
        self.assertTrue(box.note_fwd_reach(A + '-2', True, 'a'))
        self.assertFalse(box.note_fwd_reach('MD9ZZZ', True, 'a'))
        self.assertEqual(box._fwd_reach.calls(), [A])
        box._fwd_reach = MagicMock(note=MagicMock(side_effect=RuntimeError('x')))
        with self.assertLogs('BBS', 'ERROR'):
            self.assertFalse(box.note_fwd_reach(A, True, 'a'))

    def test_incoming_session_counts_as_reached(self):
        b = object.__new__(BBS)
        b._logTag = 'T: '
        b._fwd_cfg = {'MD5BOX': dict(dest_call='MD5BOX', port_id=3, axip_add=('192.0.2.7', 10093))}
        b._fwd_connections = []
        b._fwd_reach = fr.FwdReach(persist=False)
        b.is_fwd_stopping = lambda _p=None: False
        b._update_fwd_alarm = lambda: None
        conn = NS(to_call_str='MD5BOX-3', port_id=3, axip_add=('192.0.2.7', 10093), rx_buf_last_data=b'',
                  own_port=NS(port_kind='', port_typ='AXIP'), is_local_link=lambda: False, is_incoming_conn=True)
        with mock.patch.object(bbs_main, 'BBSConnection', return_value=mock.Mock(e=False)), \
                mock.patch.object(bbs_main, 'BBS_LOG'):
            self.assertIsNotNone(b.init_fwd_conn(conn))
        self.assertEqual(b._fwd_reach.grid('MD5BOX', way='a')['reached'], 1)


def probe_box(cfg_extra=None):
    box = ts.bare_bbs()
    box._fwd_cfg[A].update(dict(dict(conn_window=dict(NIGHT), reach_window=dict(NIGHT), reach_probe=True),
                                **(cfg_extra or {})))
    box._fwd_reach = fr.FwdReach(persist=False)
    box._fwd_reach._data[A] = {'h': {}, 'd': {}, 'p': NOON - 60}       # due
    box.is_fwd_enabled = lambda: True
    box.is_fwd_stopping = lambda port_id: False
    box._is_block_limit = lambda port_id: False
    box.outgoing_calls_on = lambda: True
    box._port_cfg = lambda port_id: {}
    box._is_bbs_connected = lambda call: False
    box._autoconn_running = lambda call: False
    box._get_port_connections = lambda port_id: []
    box.set_bbs_timeout = MagicMock()
    box._port_handler = MagicMock()
    box._port_handler.start_SchedTask_man.return_value = object()
    return box


class Probe(unittest.TestCase):
    def setUp(self):
        for p in (patch.object(bo, 'BACKOFF', bo.FwdBackoff()), patch.object(bbs_main, 'BBS_LOG')):
            p.start()
            self.addCleanup(p.stop)

    def test_weekly_probe_outside_the_adopted_window(self):
        box = probe_box()
        self.assertEqual(box._fwd_reach_task(NOON), 1)
        box._port_handler.start_SchedTask_man.assert_called_once()
        self.assertEqual(box._fwd_reach._data[A]['p'], NOON + fr.PROBE_EVERY_S)
        box._fwd_reach_next = 0
        self.assertEqual(box._fwd_reach_task(NOON + 3600), 0, 'once a week')

    def test_no_probe_inside_the_window_or_for_a_window_set_by_hand(self):
        box = probe_box()
        self.assertEqual(box._fwd_reach_task(NOON - 13 * 3600), 0)          # Monday 23:00: inside, normal tries
        box = probe_box({'conn_window': {'window_from': '21:00', 'window_to': '06:00', 'window_days': []}})
        self.assertEqual(box._fwd_reach_task(NOON), 0)
        box = probe_box({'reach_probe': False})
        self.assertEqual(box._fwd_reach_task(NOON), 0)
        box = probe_box()
        del box._fwd_cfg[A]['reach_window']                                 # an older config: no probe
        self.assertEqual(box._fwd_reach_task(NOON), 0)

    def test_probe_keeps_every_gate_but_the_window(self):
        """ SECURITY>BBS-98 MUSS 2 """
        for name, change in (('outgoing calls off', lambda b: setattr(b, 'outgoing_calls_on', lambda: False)),
                             ('forward paused', lambda b: setattr(b, 'is_fwd_enabled', lambda: False)),
                             ('DX / shutdown', lambda b: setattr(b, 'is_fwd_stopping', lambda p: True)),
                             ('port send limit', lambda b: setattr(b, '_is_block_limit', lambda p: True)),
                             ('no connect', lambda b: b._fwd_cfg[A].update(noConnect=True)),
                             ('blocked', lambda b: b._st().block(A)),
                             ('backoff', lambda b: [bo.BACKOFF.failed(A) for _ in range(3)])):
            with self.subTest(gate=name):
                box = probe_box()
                change(box)
                self.assertEqual(box._fwd_reach_task(NOON), 0)
                box._port_handler.start_SchedTask_man.assert_not_called()
                self.assertEqual(box._fwd_reach._data[A]['p'], NOON - 60, 'still due: not used up')
                bo.BACKOFF.ok(A)

    def test_probe_passes_only_the_window_in_start_auto_fwd(self):
        box = probe_box()
        with mock.patch.object(bbs_main.time, 'time', return_value=NOON):
            self.assertIsNone(box.start_autoFwd(A))
            self.assertIsNotNone(box.start_autoFwd(A, probe=True))
            box.outgoing_calls_on = lambda: False
            self.assertIsNone(box.start_autoFwd(A, probe=True))

    def test_partners_no_longer_configured_dropped(self):
        box = probe_box()
        box._fwd_reach.note('MD9OLD', True, 'a', NOON)
        box._fwd_reach_task(NOON)
        self.assertEqual(box._fwd_reach.calls(), [A])


class Apply(unittest.TestCase):
    def setUp(self):
        p = patch.object(bbs_main, 'BBS_LOG')
        p.start()
        self.addCleanup(p.stop)
        self.box = ts.bare_bbs()
        self.box._fwd_cfg[A]['conn_window'] = {'window_from': '', 'window_to': '', 'window_days': []}
        self.box._fwd_reach, self.now = filled_reach()
        self.stored = {'user': 'MD1BBS', 'fwd_bbs_cfg': copy.deepcopy(self.box._fwd_cfg),
                       'other': 1}
        self.box.apply_cfg = MagicMock(return_value=(True, [], False))
        p = patch.object(bbs_main, 'POPT_CFG', MagicMock(get_BBS_cfg=lambda: copy.deepcopy(self.stored)))
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(fr.FwdReach, 'suggest', autospec=True,
                         side_effect=lambda r, call, way=None, now=None, _o=fr.FwdReach.suggest: _o(r, call, way,
                                                                                                   self.now))
        p.start()
        self.addCleanup(p.stop)

    def key(self):
        return self.box.reach_profile(A)['suggestion']['key']

    def test_profile_has_times_and_counts_only(self):
        prof = self.box.reach_profile(A + '-1')
        self.assertEqual((prof['call'], prof['suggestion']['state'], prof['probe']), (A, fr.SUGGEST, False))
        self.assertEqual(prof['suggestion']['window'], NIGHT)
        self.assertNotIn('192.0.2', repr(prof))
        self.assertEqual(self.box.reach_profile('MD9ZZZ'), {})

    def test_takes_over_only_the_three_keys_of_this_partner(self):
        self.assertEqual(self.box.reach_apply(A, self.key()), (True, ''))
        (new,), _kw = self.box.apply_cfg.call_args
        want = copy.deepcopy(self.stored)
        want['fwd_bbs_cfg'][A].update(conn_window=NIGHT, reach_window=NIGHT, reach_probe=True)
        self.assertEqual(new, want)

    def test_refused_without_the_current_key(self):
        for call, key in ((A, '22:00-06:00-all'), (A, ''), ('MD9ZZZ', 'x'), (A, self.key() + 'x')):
            with self.subTest(call=call, key=key):
                self.assertFalse(self.box.reach_apply(call, key)[0])
        self.box.apply_cfg.assert_not_called()

    def test_not_saved_is_told(self):
        self.box.apply_cfg.return_value = (False, [['fwd_bbs_cfg', 'bbs_err_window', '']], False)
        ok, reason = self.box.reach_apply(A, self.key())
        self.assertFalse(ok)
        self.assertIn('not saved', reason)

    def test_decline(self):
        key = self.key()
        self.assertTrue(self.box.reach_decline(A, key))
        self.assertEqual(self.box.reach_profile(A)['suggestion']['state'], fr.DECLINED)
        self.assertFalse(self.box.reach_apply(A, key)[0])
        self.assertFalse(self.box.reach_decline('MD9ZZZ', key))

    def test_adopted_partner_probes(self):
        self.box._fwd_cfg[A].update(conn_window=dict(NIGHT), reach_window=dict(NIGHT), reach_probe=True)
        prof = self.box.reach_profile(A)
        self.assertEqual((prof['adopted'], prof['probe']), (NIGHT, True))


class Facade(unittest.TestCase):
    def core(self, bbs):
        return NS(get_bbs=lambda: bbs, ui_events=MagicMock())

    def test_names_roles_and_args(self):
        from bbs import bbs_ui_port_settings as ps
        bbs = MagicMock()
        bbs.reach_profile.return_value = {'call': A}
        bbs.reach_apply.return_value = (True, '')
        bbs.reach_decline.return_value = True
        core = self.core(bbs)
        self.assertEqual(ps._reach_profile(core, A.lower(), ''), {'call': A})
        with self.assertRaises(ValueError):
            ps._reach_profile(core, A, 'x')
        self.assertEqual(ps._reach_apply(core, A, 'k#1'), [True, ''])
        bbs.reach_apply.assert_called_once_with(A, 'k#1')
        self.assertTrue(ps._reach_decline(core, A, 'k#1'))
        for bad in ('', 'x' * 65, 'a\nb'):
            with self.assertRaises(ValueError):
                ps._reach_apply(core, A, bad)
        core.ui_events.publish.assert_called_once_with('bbs_changed', what='partners')

    def test_registered_admin_local_only(self):
        from core.ui_port import commands, queries
        import bbs.bbs_ui_port_settings  # noqa: F401  (registers)
        for name, reg in (('bbs.reach_profile', queries), ('bbs.reach_apply', commands),
                          ('bbs.reach_decline', commands)):
            spec = _spec(reg, name)
            self.assertIsNotNone(spec, name)
            self.assertEqual((spec.role, spec.local_only), ('admin', True), name)

    def test_no_log_on_a_quiet_profile_read(self):
        box = ts.bare_bbs()
        box._fwd_reach = fr.FwdReach(persist=False)
        with assert_no_logs(self, 'BBS'):
            self.assertEqual(box.reach_profile(A)['suggestion']['state'], fr.NO_DATA)


class Cli(unittest.TestCase):
    """ FWDINFO <call> REACH (agreed WEB>BBS-18): <= 79 columns, 7-bit, no address, sysop only """
    def profile(self, cfg_window=None, probe=False):
        box = ts.bare_bbs()
        box._fwd_cfg[A]['conn_window'] = cfg_window or {'window_from': '', 'window_to': '', 'window_days': []}
        if probe:
            box._fwd_cfg[A].update(reach_window=dict(cfg_window), reach_probe=True)
        box._fwd_reach, now = filled_reach()
        with patch.object(fr.FwdReach, 'suggest', autospec=True,
                          side_effect=lambda r, call, way=None, now_=None, _o=fr.FwdReach.suggest: _o(r, call, way,
                                                                                                    now)):
            return box.reach_profile(A)

    def check(self, lines):
        for line in lines:
            self.assertLessEqual(len(line), 79, line)
            self.assertTrue(line.isascii(), line)
            self.assertNotIn('192.0.2', line)

    def test_grid_and_suggestion(self):
        lines = fr.format_cli(self.profile())
        self.check(lines)
        self.assertEqual(len([ln for ln in lines if ln[:2] in fr.CLI_DAYS and ln[2:4] == '  ']), 7)
        monday = next(ln for ln in lines if ln.startswith('Mo'))
        self.assertEqual(monday[4:].split(' ')[:6], ['#', '#', '#', '#', '#', '#'])
        self.assertEqual(monday[4:].split(' ')[12], '.')
        self.assertIn('Suggest: call window 22:00-06:00 all days (inside 100 %, outside 0 % reached)', lines)
        self.assertIn('Call window now: always', lines)

    def test_adopted_window_and_outside(self):
        lines = fr.format_cli(self.profile(dict(NIGHT), probe=True))
        self.check(lines)
        self.assertIn('Call window now: 22:00-06:00 all days  (taken over, weekly probe on)', lines)

    def test_window_texts(self):
        for win, text in (({'window_from': '23:00', 'window_to': '05:00', 'window_days': [5, 6]}, '23:00-05:00 Sa,Su'),
                          ({'window_from': '', 'window_to': '', 'window_days': [5, 6]}, 'Sa,Su all day'),
                          (None, 'always')):
            self.assertEqual(fr.window_text_en(win), text)

    def test_states_without_suggestion(self):
        for state, part in ((fr.NO_DATA, 'needs 3 weeks'), (fr.NO_WINDOW, 'fits no single'),
                            (fr.MOSTLY_REACHED, 'reached 95 %')):
            prof = {'call': A, 'grid': {'n': [[0] * 24] * 7, 'k': [[0] * 24] * 7}, 'hours': 0, 'reached': 0,
                    'conn_window': None, 'suggestion': {'state': state, 'quota': .95}}
            lines = fr.format_cli(prof)
            self.check(lines)
            self.assertIn(part, lines[-1])
        self.assertEqual(fr.format_cli({}), ['REACH: no such forward partner'])

    def test_command_sysop_only(self):
        from cli.cli_frontends import cliBOX
        cli_box = cliBOX.BoxCLI.__new__(cliBOX.BoxCLI)
        cli_box._bbs = MagicMock()
        cli_box._bbs.reach_profile.return_value = {}
        cli_box._logTag = 'T: '
        with patch.object(type(cli_box), 'is_sysop_auth', new_callable=mock.PropertyMock, return_value=False):
            self.assertIn('sysop only', cli_box._fwdinfo_reach(A))
            cli_box._bbs.reach_profile.assert_not_called()
        with patch.object(type(cli_box), 'is_sysop_auth', new_callable=mock.PropertyMock, return_value=True):
            self.assertIn('way is', cli_box._fwdinfo_reach(A, 'X'))
            self.assertIn('no such forward partner', cli_box._fwdinfo_reach(A, 'AXIP'))
            cli_box._bbs.reach_profile.assert_called_once_with(A, 'a')


def _spec(registry, name):
    for attr in ('REGISTRY', 'COMMANDS', 'QUERIES', '_REGISTRY', '_COMMANDS', '_QUERIES'):
        table = getattr(registry, attr, None)
        if isinstance(table, dict) and name in table:
            return table[name]
    get = getattr(registry, 'get', None) or getattr(registry, 'spec', None)
    return get(name) if callable(get) else None


if __name__ == '__main__':
    unittest.main()
