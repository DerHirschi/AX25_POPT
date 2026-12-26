import cli  # noqa: F401
"""N128 own bulletins in the station (ax25aprs/aprs_bln_core.BlnService, DEV-Rechte): switches, RF only,
sources and paths, user lines through the core, the sysop interface. Fake station, fake config, fake clocks."""
import copy
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ax25aprs import aprs_bln_core as core
from ax25aprs.aprs_bln_tx import BlnError

LINE = {'id': '3', 'group': '', 'text': 'Net tonight', 'ports': [1], 'interval_min': 30, 'duration_min': 240,
        'active': True}


class FakeCfg:
    def __init__(self, aprs, beacon=True):
        self.aprs = aprs
        self.beacon = beacon
        self._cfg_lock = threading.RLock()

    def get_CFG_aprs_ais(self):
        return copy.deepcopy(self.aprs)

    def set_CFG_aprs_ais(self, data):
        self.aprs = copy.deepcopy(data)

    def get_guiPARM_main_param_by_key(self, key):
        return self.beacon if key == 'gui_cfg_beacon' else None

    @staticmethod
    def get_stat_CFG_keys():
        return ['MD1XYZ-1', 'MD1XYZ']


class FakeStation:
    def __init__(self):
        self.sent, self.board = [], []
        self._port_handler = SimpleNamespace(get_all_ports=lambda: {1: object(), 2: object(), 'I-NET': object()})
        self.aprs_sms = SimpleNamespace(_bulletin_rx=lambda pack: self.board.append(pack) or 'new')

    def send_APRS_as_UI(self, pack):
        self.sent.append(pack)
        return True


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeCfg({'ais_call': 'MD1XYZ-1', 'aprs_bln_tx_active': True, 'aprs_bln_tx': [dict(LINE)],
                            'aprs_bln_user_tx': True, 'aprs_bln_user_ports': [1]})
        self.locked = False
        self.store = {}
        self.station = FakeStation()
        self.clock = Clock()
        patches = [patch.object(core, '_cfg', lambda: self.cfg),
                   patch.object(core, '_remote_locked', lambda: self.locked),
                   patch('ax25aprs.aprs_runtime.get_runtime', lambda key, default=None: copy.deepcopy(self.store.get(key, default))),
                   patch('ax25aprs.aprs_runtime.put_if_changed', lambda **kv: self.store.update(copy.deepcopy(kv)) or True),
                   patch('ax25aprs.aprs_msg_store.msg_default_path', lambda port, cfg=None: ['WIDE1-1'])]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.svc = core.BlnService(self.station, clock=self.clock, mono=self.clock)

    def run_for(self, seconds, step=5):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.svc.task()
            self.clock.t += step


class TestSending(Base):
    def test_sysop_line_after_the_start_hold(self):
        self.run_for(119)
        self.assertEqual(self.station.sent, [])
        self.run_for(600)
        self.assertEqual(len(self.station.sent), 1)
        pack = self.station.sent[0]
        self.assertEqual(pack['from'], 'MD1XYZ-1')
        self.assertEqual(pack['raw_message_text'], ':BLN3     :Net tonight')
        self.assertEqual(pack['path'], ['WIDE1-1'])
        self.assertFalse(pack['digi'])
        self.assertEqual(self.station.board[0]['unread'], False)

    def test_never_aprs_is(self):
        self.cfg.aprs['aprs_bln_tx'] = [dict(LINE, ports=['I-NET'])]
        self.run_for(900)
        self.assertEqual(self.station.sent, [])
        self.cfg.aprs['aprs_bln_tx'] = [dict(LINE, ports=[1])]      # counter-check: the RF port gets it
        self.run_for(900)
        self.assertEqual([p['tx_port'] for p in self.station.sent], [1])

    def test_master_switch_and_beacon_switch(self):
        self.cfg.aprs['aprs_bln_tx_active'] = False
        self.run_for(900)
        self.assertEqual(self.station.sent, [])
        self.cfg.aprs['aprs_bln_tx_active'] = True
        self.cfg.beacon = False
        self.run_for(900)
        self.assertEqual(self.station.sent, [])
        self.cfg.beacon = True                  # on again: the start hold applies again
        self.run_for(115)
        self.assertEqual(self.station.sent, [])
        self.run_for(700)
        self.assertEqual(len(self.station.sent), 1)

    def test_nocall_sends_nothing(self):
        self.cfg.aprs['ais_call'] = 'NOCALL'
        self.run_for(900)
        self.assertEqual(self.station.sent, [])


class TestUserLines(Base):
    def _start(self, call='MD2ABC-7', proven=True, ports_ok=lambda p: True, token=('3', '')):
        return self.svc.user_start(call, token[0], token[1], 'Looking for a yagi', proven, ports_ok, 'MD1XYZ-1')

    def test_user_line_path_and_source(self):
        self.cfg.aprs['aprs_bln_tx'] = []
        self._start()
        self.run_for(900)
        pack = self.station.sent[0]
        self.assertEqual(pack['from'], 'MD2ABC')
        self.assertEqual(pack['path'], ['MD1XYZ-1*', 'WIDE1-1'])
        self.assertTrue(pack['digi'])               # keeps the H-bit of the station call
        self.assertEqual(pack['to'], 'APZPOP')
        self.assertIn('aprs_bln_tx_state', self.store)

    def test_core_checks_again(self):
        for kwargs, why in (({'proven': False}, 'unproven'), ({'call': 'MD1XYZ-3'}, 'own call'),
                            ({'ports_ok': lambda p: False}, 'no port')):
            with self.subTest(why=why):
                with self.assertRaises(BlnError) as ctx:
                    self._start(**kwargs)
                self.assertEqual(str(ctx.exception), why)
        self.cfg.aprs['aprs_bln_user_tx'] = False
        with self.assertRaises(BlnError):
            self._start()

    def test_remote_lock_stops_user_lines_only(self):
        self._start(token=('5', ''))
        self.locked = True
        self.run_for(1500)
        self.assertEqual({p['from'] for p in self.station.sent}, {'MD1XYZ-1'})
        with self.assertRaises(BlnError):
            self._start(token=('6', ''))
        self.locked = False
        self.run_for(900)
        self.assertIn('MD2ABC', {p['from'] for p in self.station.sent})

    def test_stop_and_sysop_interface(self):
        self._start()
        self.assertRaises(BlnError, self.svc.user_stop, 'MD2ABC', '3', '', False)
        self.svc.sysop_stop('MD2ABC', '3', '')
        rows = self.svc.tx_list()
        self.assertEqual({(r['kind'], r['active']) for r in rows}, {('sysop', True), ('user', False)})
        self.svc.sysop_delete('MD2ABC', '3', '')
        self.assertEqual([r['kind'] for r in self.svc.tx_list()], ['sysop'])


class TestSysopSet(Base):
    def test_set_checks_every_line(self):
        self.assertEqual(self.svc.sysop_set([dict(LINE), dict(LINE, id='A', interval_min=60, duration_min=120)]), 2)
        self.assertEqual(len(self.cfg.aprs['aprs_bln_tx']), 2)
        for bad in ([dict(LINE, text='x{1')], [dict(LINE), dict(LINE)], [dict(LINE, ports=['I-NET'])],
                    [dict(LINE, id=str(i)) for i in range(10)] + [dict(LINE, id='A', interval_min=60)], 'x'):
            with self.subTest(bad=str(bad)[:40]):
                self.assertRaises(BlnError, self.svc.sysop_set, bad)
        self.assertEqual(len(self.cfg.aprs['aprs_bln_tx']), 2)       # unchanged by a refused list

    def test_stop_then_delete(self):
        self.assertRaises(BlnError, self.svc.sysop_line_delete, '3')
        self.svc.sysop_line_active('3', False)
        self.svc.sysop_line_delete('3')
        self.assertEqual(self.cfg.aprs['aprs_bln_tx'], [])


class TestSysopLifetimeA1(Base):
    """ SPEC_CODE_ABGLEICH_R66 A1 (spec 4.2, 4.4, 7.2): the start of a sysop line is in the runtime state, a restart
    keeps it; past its lifetime the line becomes inactive in the config and is never sent, also after a restart """
    def restart(self):
        self.svc = core.BlnService(self.station, clock=self.clock, mono=self.clock)

    def test_restart_keeps_the_start(self):
        self.run_for(10)
        started = self.store[core.STATE_KEY]['sysop']['3|']['started']
        self.clock.t += 3 * 3600
        self.restart()
        self.svc.task()
        self.assertEqual(self.store[core.STATE_KEY]['sysop']['3|']['started'], started)
        left = [r['left_s'] for r in self.svc.tx_list() if r['kind'] == 'sysop'][0]
        self.assertLessEqual(left, 3600)                       # counter-check: not a new 240 min

    def test_expired_line_after_restart_never_sent(self):
        self.run_for(10)
        self.clock.t += 241 * 60                               # PoPT was off past the lifetime
        self.restart()
        self.station.sent.clear()
        self.run_for(3600)
        self.assertEqual(self.station.sent, [])
        self.assertFalse(self.cfg.aprs['aprs_bln_tx'][0]['active'])     # 4.4: inactive, no more against the 10
        self.assertNotIn('3|', self.store[core.STATE_KEY]['sysop'])

    def test_expiry_while_running(self):
        self.run_for(240 * 60 + 60, step=30)
        sent = len(self.station.sent)
        self.assertGreater(sent, 0)
        self.assertFalse(self.cfg.aprs['aprs_bln_tx'][0]['active'])
        self.run_for(3600, step=30)
        self.assertEqual(len(self.station.sent), sent)

    def test_start_again_counts_from_now(self):
        self.run_for(240 * 60 + 60, step=30)
        self.svc.sysop_line_active('3', True)
        self.assertTrue(self.cfg.aprs['aprs_bln_tx'][0]['active'])
        self.svc.task()
        left = [r['left_s'] for r in self.svc.tx_list() if r['kind'] == 'sysop'][0]
        self.assertGreater(left, 239 * 60)

    def test_old_state_without_sysop_key(self):
        from ax25aprs import aprs_bln_users as users
        self.assertEqual(users.clean_state({'lines': [], 'counters': {}})['sysop'], {})
        self.assertEqual(users.clean_state({'sysop': {'3|': {'started': 'x'}, 'bad': {'started': 1}}})['sysop'], {})


class TestRefusalLogA2(Base):
    """ SPEC_CODE_ABGLEICH_R66 A2 (spec 8, B19): a refused ABTX / STOP / DEL gives one log line without the text """
    def test_refusals_logged_without_text(self):
        with self.assertLogs('APRSBulletins', 'INFO') as cm:
            with self.assertRaises(BlnError):
                self.svc.user_start('MD2ABC-7', '3', '', 'secret words', False, lambda p: True, 'MD1XYZ-1')
            with self.assertRaises(BlnError):
                self.svc.user_stop('MD2ABC-7', '3', '', True, 'AX25')
            with self.assertRaises(BlnError):
                self.svc.user_delete('MD2ABC-7', '3', '', False, 'AX25')
        text = '\n'.join(cm.output)
        self.assertEqual([('start' in x, 'stop' in x, 'delete' in x) for x in cm.output],
                         [(True, False, False), (False, True, False), (False, False, True)])
        self.assertTrue(all('refused' in x and 'MD2ABC-7' in x for x in cm.output))
        self.assertNotIn('secret', text)

    def test_success_is_no_refusal(self):
        """ counter-check: a start that passes logs 'new', not 'refused' """
        with self.assertLogs('APRSBulletins', 'INFO') as cm:
            self.svc.user_start('MD2ABC-7', '3', '', 'hello', True, lambda p: True, 'MD1XYZ-1')
        self.assertFalse(any('refused' in x for x in cm.output))


class TestUserHoldA6(Base):
    """ SPEC_CODE_ABGLEICH_R66 A6 (spec 4.2): after the remote lock ends or user TX is on again, user lines
    hold 120 s and are spread, not sent at once """
    def setUp(self):
        super().setUp()
        self.cfg.aprs['aprs_bln_tx'] = []
        self.run_for(200)
        for bid in ('3', '4'):
            self.svc.user_start('MD2ABC-7', bid, '', 'Looking for a yagi', True, lambda p: True, 'MD1XYZ-1')
        self.run_for(100)
        self.assertEqual(len(self.station.sent), 2)         # before the lock: as now (counter-check base)

    def _after_off(self, off, on):
        off()
        self.run_for(3600)
        self.station.sent.clear()
        on()
        self.run_for(115)
        self.assertEqual(self.station.sent, [])
        self.run_for(700)
        self.assertEqual(len(self.station.sent), 2)

    def test_remote_lock_ends(self):
        self._after_off(lambda: setattr(self, 'locked', True), lambda: setattr(self, 'locked', False))

    def test_user_tx_on_again(self):
        self._after_off(lambda: self.cfg.aprs.update(aprs_bln_user_tx=False),
                        lambda: self.cfg.aprs.update(aprs_bln_user_tx=True))


class TestIsUserLineA12(Base):
    """ SPEC_CODE_ABGLEICH_R66 A12 (spec 5): the receive side asks whether a source + id is a user line here """
    def test_user_lines_active_and_stopped(self):
        self.svc.user_start('MD2ABC-7', '3', '', 'Looking for a yagi', True, lambda p: True, 'MD1XYZ-1')
        self.svc.user_start('MD2ABC-7', '2', 'CLUB', 'Meeting', True, lambda p: True, 'MD1XYZ-1')
        self.assertTrue(self.svc.is_user_line('MD2ABC', 'BLN3'))
        self.assertTrue(self.svc.is_user_line('md2abc', 'BLN2CLUB'))
        self.svc.user_stop('MD2ABC-7', '3', '', True)
        self.assertTrue(self.svc.is_user_line('MD2ABC', 'BLN3'))           # stopped: its echo is still own

    def test_counter_checks(self):
        self.svc.user_start('MD2ABC-7', '3', '', 'Looking for a yagi', True, lambda p: True, 'MD1XYZ-1')
        self.assertFalse(self.svc.is_user_line('MD2ABC-7', 'BLN3'))        # never with an SSID
        self.assertFalse(self.svc.is_user_line('MD2ABC', 'BLN4'))
        self.assertFalse(self.svc.is_user_line('MD2ABC', 'BLN3WX'))
        self.assertFalse(self.svc.is_user_line('MD3DEF', 'BLN3'))
        self.assertFalse(self.svc.is_user_line('', 'BLN3'))
        self.assertFalse(self.svc.is_user_line(None, None))


class TestSweepLogA13(Base):
    """ SPEC_CODE_ABGLEICH_R66 A13 (spec 8): expiry, removal after 24 h and a stop by the port list of a user line
    go into the bulletin log, each once """
    def setUp(self):
        super().setUp()
        self.cfg.aprs['aprs_bln_tx'] = []

    def _log(self):
        return self.assertLogs('APRSBulletins', level='INFO')

    def test_expired_then_removed(self):
        self.svc.user_start('MD2ABC-7', '3', '', 'Looking for a yagi', True, lambda p: True, 'MD1XYZ-1')
        with self._log() as cm:
            self.run_for(240 * 60 + 30, step=60)                # lifetime 240 min
        expired = [r for r in cm.output if 'user expired' in r]
        self.assertEqual(len(expired), 1)
        self.assertIn('MD2ABC · BLN3', expired[0])
        self.assertIn('Looking for a yagi', expired[0])
        self.assertFalse([r for r in cm.output if 'user removed' in r])     # counter-check: not before 24 h
        with self._log() as cm:
            self.run_for(24 * 3600 + 60, step=600)
        self.assertEqual(len([r for r in cm.output if 'user removed' in r]), 1)
        self.assertFalse([r for r in cm.output if 'user expired' in r])     # once only
        self.assertEqual(self.svc.user_list('MD2ABC'), [])

    def test_stop_by_the_port_list(self):
        self.svc.user_start('MD2ABC-7', '3', '', 'Looking for a yagi', True, lambda p: True, 'MD1XYZ-1')
        self.cfg.aprs['aprs_bln_user_ports'] = [2]
        with self._log() as cm:
            self.run_for(20)
        self.assertEqual(len([r for r in cm.output if 'user stop no port · MD2ABC · BLN3' in r]), 1)

    def test_counter_check_a_running_line_logs_nothing(self):
        self.svc.user_start('MD2ABC-7', '3', '', 'Looking for a yagi', True, lambda p: True, 'MD1XYZ-1')
        with patch.object(core._bln_log, 'info') as info:
            self.run_for(600, step=60)
        self.assertFalse([c for c in info.call_args_list if 'user ' in str(c)])


class TestFirstFrameA10(Base):
    """ SPEC_CODE_ABGLEICH_R66 A10 (spec 6.2, 10.1): the core tells when the first frame of a line started now goes;
    the frame never goes before that time and not much later (start jitter, one tick) """
    def setUp(self):
        super().setUp()
        self.cfg.aprs['aprs_bln_tx'] = []

    def _start_and_first(self, bid='3'):
        first = self.svc.first_frame_at()
        self.svc.user_start('MD2ABC-7', bid, '', 'Looking for a yagi', True, lambda p: True, 'MD1XYZ-1')
        while not self.station.sent and self.clock.t < first + 900:
            self.svc.task()
            self.clock.t += 1
        self.assertTrue(self.station.sent)
        return first, self.clock.t - 1

    def test_before_the_first_tick_after_the_start_hold(self):
        self.assertEqual(self.svc.first_frame_at(), self.clock.t + core.START_HOLD_S)
        first, sent = self._start_and_first()
        self.assertGreaterEqual(sent, first)
        self.assertLessEqual(sent, first + core.START_HOLD_S // 4 + 1)       # START_JITTER_S 30 + one tick

    def test_while_the_hold_runs_its_rest(self):
        self.run_for(60)
        self.assertEqual(self.svc.first_frame_at(), self.clock.t + core.START_HOLD_S - 60)
        first, sent = self._start_and_first()
        self.assertGreaterEqual(sent, first)
        self.assertLessEqual(sent, first + 1)

    def test_running_at_once(self):
        self.run_for(200)
        self.assertEqual(self.svc.first_frame_at(), self.clock.t)
        first, sent = self._start_and_first()
        self.assertLessEqual(sent, first + 1)

    def test_after_the_remote_lock_the_spread_hold(self):
        self.run_for(200)
        self.locked = True
        self.run_for(10)
        self.locked = False                     # no tick yet: the next one spreads user lines again (A6)
        self.assertEqual(self.svc.first_frame_at(), self.clock.t + core.START_HOLD_S)
        first, sent = self._start_and_first()
        self.assertGreaterEqual(sent, first)

    def test_counter_check_scheduler_alone(self):
        sched = core.BlnScheduler()
        self.assertEqual(sched.first_at(100.0, 5.0), 100.0 + core.START_HOLD_S)
        sched.restart({}, 100.0, 5.0)
        self.assertEqual(sched.first_at(150.0, 55.0), 150.0 + core.START_HOLD_S - 50)
        self.assertEqual(sched.first_at(900.0, 805.0), 900.0)


if __name__ == '__main__':
    unittest.main()


class TestFacade(Base):
    def test_registered_local_only_operator(self):
        import ax25aprs.aprs_ui_port  # noqa: F401 - registers
        from core.ui_port.commands import COMMANDS
        from core.ui_port.queries import QUERIES
        for name in ('aprs.bln_tx_set', 'aprs.bln_tx_start', 'aprs.bln_tx_stop', 'aprs.bln_tx_delete'):
            with self.subTest(name=name):
                self.assertTrue(COMMANDS[name].local_only)
                self.assertEqual(COMMANDS[name].role, 'operator')
        self.assertTrue(QUERIES['aprs.bln_tx_list'].local_only)

    def test_refusal_is_a_clean_job_error(self):
        from ax25aprs import aprs_ui_port as port
        from core.ui_port.jobs import JobFailed
        fake_core = SimpleNamespace(get_aprs_ais=lambda: SimpleNamespace(bln=self.svc))
        with self.assertRaises(JobFailed) as ctx:
            port._bln_tx_set(fake_core, [dict(LINE, text='x{1')])
        self.assertEqual(str(ctx.exception), 'bulletin: line 1 invalid')
        self.assertEqual(port._bln_tx_set(fake_core, [dict(LINE)]), {'lines': 1})
        port._bln_tx_stop(fake_core, '3')
        self.assertFalse(self.cfg.aprs['aprs_bln_tx'][0]['active'])
