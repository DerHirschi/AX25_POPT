import cli  # noqa: F401  (import order of the CLI package, as the station does)
"""
N128 (doc/protokolle/aprs_bulletins.md) A1 and A6 of SPEC_CODE_ABGLEICH_R66: independent tests of DEV-Testwache from
the spec, against ax25aprs/aprs_bln_core.BlnService with a fake station, fake config, fake runtime store and a fake
clock. Never over the air.

A1 (4.2, 4.4, 7.2): the start of a sysop line survives a restart; the lifetime counts from that start; a line whose
lifetime ended (while running or while PoPT was down) is not sent and becomes inactive, stays in the list and does
not count against the 10 active sysop lines.
A6 (4.2): after an off switch (master switch, beacon switch, remote lock, user switch) the start rules apply again:
no frame in the first 120 s, then spread. Calls MD<n>xxx only.
"""
import copy
import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ax25aprs import aprs_bln_core as core

H = 3600
# A6 for user lines is not delivered yet (DEV-Rechte): run with POPT_FUNK_TW_A6=1 (red today, green after the fix)
A6_USER = bool(os.environ.get('POPT_FUNK_TW_A6'))
A6_WHY = 'A6 user lines not built yet (SPEC_CODE_ABGLEICH_R66); POPT_FUNK_TW_A6=1 runs it'


def line(bid='3', text='Net tonight', duration_min=240, interval_min=30, ports=(1,), active=True):
    return {'id': bid, 'group': '', 'text': text, 'ports': list(ports), 'interval_min': interval_min,
            'duration_min': duration_min, 'active': active}


class Cfg:
    def __init__(self, aprs):
        self.aprs, self.beacon = aprs, True
        self._cfg_lock = threading.RLock()

    def get_CFG_aprs_ais(self):
        return copy.deepcopy(self.aprs)

    def set_CFG_aprs_ais(self, data):
        self.aprs = copy.deepcopy(data)

    def get_guiPARM_main_param_by_key(self, key):
        return self.beacon if key == 'gui_cfg_beacon' else None

    @staticmethod
    def get_stat_CFG_keys():
        return ['MD1XYZ-1']


class Station:
    def __init__(self, clock):
        self.clock, self.sent = clock, []
        self._port_handler = SimpleNamespace(get_all_ports=lambda: {1: object(), 2: object()})
        self.aprs_sms = SimpleNamespace(_bulletin_rx=lambda pack: 'new')

    def send_APRS_as_UI(self, pack):
        self.sent.append((self.clock.t, pack))
        return True


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        self.cfg = Cfg({'ais_call': 'MD1XYZ-1', 'aprs_bln_tx_active': True, 'aprs_bln_tx': [line()],
                        'aprs_bln_user_tx': True, 'aprs_bln_user_ports': [1]})
        self.locked = False
        self.store = {}                     # the runtime store on disk: survives a restart
        self.clock = Clock()
        self.mono = Clock()
        for p in (patch.object(core, '_cfg', lambda: self.cfg),
                  patch.object(core, '_remote_locked', lambda: self.locked),
                  patch('ax25aprs.aprs_runtime.get_runtime',
                        lambda key, default=None: copy.deepcopy(self.store.get(key, default))),
                  patch('ax25aprs.aprs_runtime.put_if_changed',
                        lambda **kv: self.store.update(copy.deepcopy(kv)) or True),
                  patch('ax25aprs.aprs_msg_store.msg_default_path', lambda port, cfg=None: ['WIDE1-1'])):
            p.start()
            self.addCleanup(p.stop)
        self.start_popt()

    def start_popt(self):
        """ a (re)start of PoPT: a new station and service, the config and runtime store as they were """
        self.station = Station(self.clock)
        self.svc = core.BlnService(self.station, clock=self.clock, mono=self.mono)

    def run_for(self, seconds, step=5):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.svc.task()
            self.clock.t += step
            self.mono.t += step

    def down_for(self, seconds):
        self.clock.t += seconds
        self.mono.t += seconds

    def sysop_rows(self):
        return [r for r in self.svc.tx_list() if r['kind'] == 'sysop']

    def frames(self, since=None):
        return [t for t, p in self.station.sent if since is None or t >= since]


class A1Lifetime(Base):
    def test_lifetime_counts_from_the_first_start_over_a_restart(self):
        t0 = self.clock.t
        self.run_for(3 * H)
        self.assertTrue(self.frames())
        self.down_for(600)
        self.start_popt()
        self.run_for(2 * H)                         # until t0 + 5 h 10 min
        late = [t for t in self.frames() if t >= t0 + 4 * H]
        self.assertEqual(late, [], 'no frame after started + 4 h, also after a restart')
        self.assertTrue([t for t in self.frames() if t < t0 + 4 * H], 'it went on until the end of its lifetime')

    def test_left_s_after_a_restart_from_the_first_start(self):
        self.run_for(H)
        self.start_popt()
        self.svc.task()
        (row,) = self.sysop_rows()
        self.assertTrue(row['active'])
        self.assertAlmostEqual(row['left_s'], 3 * H, delta=60)

    def test_ended_while_down_not_sent_and_inactive(self):
        self.run_for(H)
        self.down_for(4 * H)                        # the lifetime ends while PoPT is down
        self.start_popt()
        self.run_for(1800)
        self.assertEqual(self.frames(), [], 'not sent after the restart')
        (row,) = self.sysop_rows()
        self.assertEqual((row['active'], row['left_s']), (False, 0))
        self.assertIs(self.cfg.aprs['aprs_bln_tx'][0]['active'], False, 'inactive in the config (4.4)')

    def test_ended_while_running_inactive_stays_in_the_list(self):
        self.run_for(4 * H + 300)
        (row,) = self.sysop_rows()
        self.assertEqual((row['active'], row['left_s']), (False, 0))
        self.assertEqual(len(self.cfg.aprs['aprs_bln_tx']), 1, 'stays in the list (sysop lines)')

    def test_expired_line_does_not_count_against_the_10(self):
        self.run_for(4 * H + 300)
        others = [line(bid=str(i % 10) if i < 9 else 'A', text='t%d' % i) for i in range(10)]
        others = [ln for ln in others if ln['id'] != '3'] + [line(bid='B', text='t10')]
        self.assertEqual(len(others), 10)
        self.assertEqual(self.svc.sysop_set([self.cfg.aprs['aprs_bln_tx'][0]] + others), 11,
                         '10 active plus the expired one')

    def test_change_keeps_the_start_over_a_restart(self):
        t0 = self.clock.t
        self.run_for(H)
        data = self.cfg.get_CFG_aprs_ais()
        data['aprs_bln_tx'][0]['text'] = 'Net moved to 21:00'
        self.cfg.set_CFG_aprs_ais(data)
        self.run_for(60)
        self.start_popt()
        self.run_for(4 * H)
        self.assertEqual([t for t in self.frames() if t >= t0 + 4 * H], [])

    def test_restart_holds_120s_then_sends(self):
        self.run_for(H)
        t1 = self.clock.t
        self.start_popt()
        self.run_for(900)
        got = self.frames(t1)
        self.assertTrue(got)
        self.assertGreaterEqual(got[0] - t1, 120)

    def test_a_new_line_after_a_restart_gets_its_own_start(self):
        """ counter case: a line first seen after the restart starts then, not at an old time """
        self.run_for(3 * H)
        data = self.cfg.get_CFG_aprs_ais()
        data['aprs_bln_tx'].append(line(bid='4', text='new one'))
        self.cfg.set_CFG_aprs_ais(data)
        self.start_popt()
        self.svc.task()
        row = [r for r in self.sysop_rows() if r['id'] == '4'][0]
        self.assertAlmostEqual(row['left_s'], 4 * H, delta=60)


class A6AfterOff(Base):
    """ 4.2: after switching on again the spreading of "after the start" applies (120 s, then spread) """

    def user_line(self):
        got = self.svc.user_start('MD2ABC', '5', '', 'Suche Yagi', True, lambda p: True, 'MD1XYZ-1')
        self.assertEqual(got[0] if isinstance(got, tuple) else got, 'started', got)

    def off_on(self, off, on):
        self.run_for(1800)
        off()
        self.run_for(1800)
        t_on = self.clock.t
        on()
        self.run_for(900)
        return t_on

    def first_after(self, t_on, user=None):
        got = [t for t, p in self.station.sent if t >= t_on
               and (user is None or (p['from'] == 'MD2ABC') == user)]
        self.assertTrue(got, 'sends again after switching on')
        return got[0] - t_on

    def test_master_and_beacon_switch_hold_120s(self):
        for name, off, on in (('master', lambda: self.cfg.aprs.__setitem__('aprs_bln_tx_active', False),
                               lambda: self.cfg.aprs.__setitem__('aprs_bln_tx_active', True)),
                              ('beacon', lambda: setattr(self.cfg, 'beacon', False),
                               lambda: setattr(self.cfg, 'beacon', True))):
            with self.subTest(switch=name):
                self.setUp()
                t_on = self.off_on(off, on)
                self.assertGreaterEqual(self.first_after(t_on), 120)

    @unittest.skipUnless(A6_USER, A6_WHY)
    def test_remote_lock_end_user_lines_hold_120s(self):
        self.user_line()
        t_on = self.off_on(lambda: setattr(self, 'locked', True), lambda: setattr(self, 'locked', False))
        self.assertGreaterEqual(self.first_after(t_on, user=True), 120)

    @unittest.skipUnless(A6_USER, A6_WHY)
    def test_user_switch_on_again_user_lines_hold_120s(self):
        self.user_line()
        t_on = self.off_on(lambda: self.cfg.aprs.__setitem__('aprs_bln_user_tx', False),
                           lambda: self.cfg.aprs.__setitem__('aprs_bln_user_tx', True))
        self.assertGreaterEqual(self.first_after(t_on, user=True), 120)


if __name__ == '__main__':
    unittest.main()
