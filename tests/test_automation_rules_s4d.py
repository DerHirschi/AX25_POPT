import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Automation S4d: radio actions of the rule core (beacon, APRS beacon, AutoMail) behind the
send brake, and the time window of the scheduler (PoPTSchedule.is_active).
"""
import shutil
import tempfile
import unittest
from datetime import datetime
from unittest import mock

from automation import rules as R
from automation.manager import AutomationManager, beacon_key
from automation.sensors import SensorStore
from cfg.logger_config import logger
from schedule.popt_sched import PoPTSchedule, getNew_schedule_config


class Clock:
    def __init__(self):
        self.t = 50000.0

    def __call__(self):
        return self.t


class FakeCfg:
    def __init__(self):
        self.beacon_on = True
        self.beacons = [
            {'port_id': 0, 'is_enabled': True, 'typ': 'Text', 'own_call': 'MD1XXX', 'dest_call': 'BEACON',
             'via_calls': [], 'text': 'T $cpuTemp', 'cmd_poll': (False, False), 'pid': 0xF0},
            {'port_id': 1, 'is_enabled': False, 'typ': 'Text', 'own_call': 'MD1XXX', 'dest_call': 'INFO',
             'via_calls': [], 'text': 'x', 'cmd_poll': (False, False), 'pid': 0xF0},
        ]
        self.aprs = {'MD2XXX': {'be_enabled': True, 'be_from': 'MD2XXX', 'be_ports': [0]},
                     'MD3XXX': {'be_enabled': False, 'be_from': 'MD3XXX', 'be_ports': [0]}}
        self.mails = [{'msg_conf': {'subject': 'Door open', 'raw_msg': 'x', 'receiver': 'MD1XXX'}}]

    def get_guiPARM_main_param_by_key(self, key):
        assert key == 'gui_cfg_beacon'
        return self.beacon_on

    def get_Beacon_tasks(self):
        return [dict(b) for b in self.beacons]

    def get_APRS_beacon_cfg(self):
        return {k: dict(v) for k, v in self.aprs.items()}

    def get_BBS_AutoMail_cfg(self):
        return [dict(m) for m in self.mails]


class PH:
    def __init__(self):
        self.api = mock.MagicMock()
        self.bbs = mock.MagicMock()

    def get_all_connections(self):
        return {}

    def get_bbs(self):
        return self.bbs


def rule(rid, actions, **kw):
    r = R.new_rule(rid, {'type': 'cli', 'command': 'GO'}, actions)
    r.update(kw)
    return r


class RadioBase(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.cfg = FakeCfg()
        self.ph = PH()
        self.sent = []
        self.aprs_ports = []
        p1 = mock.patch('schedule.tasks.BeaconTask.BeaconTask.send_it',
                        autospec=True, side_effect=lambda task: self.sent.append(('beacon', task._conf['dest_call'])))
        p2 = mock.patch('schedule.tasks.APRSbeaconTask.APRSbeaconTask.send_it',
                        autospec=True, side_effect=lambda task: (self.sent.append(('aprs', 'x')),
                                                                 self.aprs_ports.append(list(task._conf['be_ports']))))
        for p in (p1, p2):
            p.start()
            self.addCleanup(p.stop)

    def make(self, rules):
        tmp = tempfile.mkdtemp(prefix='auto_s4d_')        # own send brake file per test (decision b)
        self.addCleanup(shutil.rmtree, tmp, True)
        self.mgr = AutomationManager(get_port_handler=lambda: self.ph, store=SensorStore(clock=self.clock),
                                     clock=self.clock, cfg=self.cfg, now=lambda: datetime(2026, 12, 21, 12, 0),
                                     data_dir=tmp)
        self.mgr.set_user_rules(rules)
        return self.mgr

    def fire(self):
        self.mgr.engine.fire('cli', 'GO')
        self.clock.t += 0.5
        self.mgr.tick()
        self.clock.t += 0.5
        self.mgr.tick()


class BeaconTest(RadioBase):
    def test_key(self):
        self.assertEqual(beacon_key(self.cfg.beacons[0]), '0:MD1XXX>BEACON')

    def test_send_by_key(self):
        self.make([rule('b', [{'type': 'beacon', 'beacon_id': '0:md1xxx>beacon'}])])
        self.fire()
        self.assertEqual(self.sent, [('beacon', 'BEACON')])

    def test_brake_applies(self):
        self.make([rule('b', [{'type': 'beacon', 'beacon_id': '0:MD1XXX>BEACON'}])])
        for _ in range(5):
            self.fire()
            self.clock.t += 60
        self.assertEqual(len(self.sent), 1)              # 600 s interval
        self.clock.t += 600
        self.fire()
        self.assertEqual(len(self.sent), 2)

    def test_gates(self):
        self.make([rule('a', [{'type': 'beacon', 'beacon_id': '1:MD1XXX>INFO'}]),
                   rule('b', [{'type': 'beacon', 'beacon_id': '9:MD9XXX>NONE'}])])
        with self.assertLogs(logger, level='WARNING') as logs:
            self.fire()
        self.assertEqual(self.sent, [])
        self.assertTrue(any('disabled' in line for line in logs.output))
        self.assertTrue(any('not found' in line for line in logs.output))

    def test_global_switch_off(self):
        self.cfg.beacon_on = False
        self.make([rule('b', [{'type': 'beacon', 'beacon_id': '0:MD1XXX>BEACON'}])])
        with self.assertLogs(logger, level='WARNING'):
            self.fire()
        self.assertEqual(self.sent, [])

    def test_off_event_does_not_send(self):
        r = R.new_rule('l', {'type': 'gpio_level', 'pin': 4}, [{'type': 'beacon', 'beacon_id': '0:MD1XXX>BEACON'}])
        self.make([r])
        self.mgr._exec_beacon(r['actions'][0], 'off', r)
        self.assertEqual(self.sent, [])


class DxQuietAndSwitchTest(RadioBase):
    """ bug hunt R42: rule beacons keep the DX mode quiet ports and the one beacon switch (GUI-103) """

    def dx(self, quiet):
        self.ph.get_dx_mode = lambda: mock.Mock(beacons_quiet=lambda port: port in quiet)

    def test_beacon_on_quiet_port(self):
        self.dx({0})
        self.make([rule('b', [{'type': 'beacon', 'beacon_id': '0:MD1XXX>BEACON'}])])
        with self.assertLogs(logger, level='WARNING') as logs:
            self.fire()
        self.assertEqual(self.sent, [])
        self.assertIn('DX mode on port 0', '\n'.join(logs.output))

    def test_beacon_other_port(self):
        self.dx({1})
        self.make([rule('b', [{'type': 'beacon', 'beacon_id': '0:MD1XXX>BEACON'}])])
        self.fire()
        self.assertEqual(self.sent, [('beacon', 'BEACON')])

    def test_aprs_only_free_ports(self):
        self.cfg.aprs['MD2XXX']['be_ports'] = [0, 1]
        self.dx({0})
        self.make([rule('a', [{'type': 'aprs_beacon', 'from_call': 'MD2XXX'}])])
        self.fire()
        self.assertEqual(self.aprs_ports, [[1]])
        self.assertEqual(self.cfg.aprs['MD2XXX']['be_ports'], [0, 1])      # the config stays

    def test_aprs_all_quiet(self):
        self.dx({0})
        self.make([rule('a', [{'type': 'aprs_beacon', 'from_call': 'MD2XXX'}])])
        with self.assertLogs(logger, level='WARNING') as logs:
            self.fire()
        self.assertEqual(self.sent, [])
        self.assertIn('DX mode on port(s) 0', '\n'.join(logs.output))

    def test_broken_dx_mode_sends(self):
        def broken(port):
            raise RuntimeError('dx kaputt')
        self.ph.get_dx_mode = lambda: mock.Mock(beacons_quiet=broken)
        self.make([rule('b', [{'type': 'beacon', 'beacon_id': '0:MD1XXX>BEACON'}])])
        with self.assertLogs(logger, level='ERROR'):
            self.fire()
        self.assertEqual(self.sent, [('beacon', 'BEACON')])

    def test_aprs_switch_off(self):
        self.cfg.beacon_on = False
        self.make([rule('a', [{'type': 'aprs_beacon', 'from_call': 'MD2XXX'}])])
        with self.assertLogs(logger, level='WARNING') as logs:
            self.fire()
        self.assertEqual(self.sent, [])
        self.assertIn('switched off', '\n'.join(logs.output))


class AprsAndMailTest(RadioBase):
    def test_aprs_beacon(self):
        self.make([rule('a', [{'type': 'aprs_beacon', 'from_call': 'md2xxx'}]),
                   rule('b', [{'type': 'aprs_beacon', 'from_call': 'MD3XXX'}])])
        with self.assertLogs(logger, level='WARNING'):
            self.fire()
        self.assertEqual(self.sent, [('aprs', 'x')])

    def test_automail(self):
        self.make([rule('m', [{'type': 'automail', 'subject': 'Door open'}])])
        self.fire()
        self.ph.bbs.send_scheduled_mail.assert_called_once()
        conf = self.ph.bbs.send_scheduled_mail.call_args[1]['conf']
        self.assertEqual(conf['msg_conf']['subject'], 'Door open')
        conf['msg_conf']['subject'] = 'changed'                   # a copy: the config stays
        self.assertEqual(self.cfg.mails[0]['msg_conf']['subject'], 'Door open')

    def test_automail_missing(self):
        self.make([rule('m', [{'type': 'automail', 'subject': 'nope'}])])
        with self.assertLogs(logger, level='WARNING'):
            self.fire()
        self.ph.bbs.send_scheduled_mail.assert_not_called()

    def test_validation(self):
        for act in ({'type': 'aprs_beacon'}, {'type': 'automail'}, {'type': 'beacon'}):
            self.assertTrue(R.validate_rule(rule('x', [act]))[0], act)


class ScheduleWindowTest(unittest.TestCase):
    def test_no_window_always_active(self):
        s = PoPTSchedule(getNew_schedule_config(intervall=10))
        self.assertTrue(s.is_active(datetime(2026, 12, 21, 3, 0)))

    def test_window(self):
        conf = getNew_schedule_config(intervall=10)
        conf.update(window_from='06:00', window_to='22:00', window_days=[0, 1, 2, 3, 4])
        s = PoPTSchedule(conf)
        self.assertTrue(s.is_active(datetime(2026, 12, 21, 12, 0)))          # Monday noon
        self.assertFalse(s.is_active(datetime(2026, 12, 21, 23, 0)))         # Monday night
        self.assertFalse(s.is_active(datetime(2026, 12, 20, 12, 0)))         # Sunday

    def test_is_schedule_skips_outside_window(self):
        conf = getNew_schedule_config(intervall=1)
        conf.update(window_from='22:00', window_to='06:00')
        s = PoPTSchedule(conf)
        s._next_run = 1.0                                      # due now
        with mock.patch.object(s, 'is_active', return_value=False):
            self.assertFalse(s.is_schedule())
        self.assertGreater(s._next_run, 1.0)                  # next run computed anyway
        s._next_run = 1.0
        with mock.patch.object(s, 'is_active', return_value=True):
            self.assertTrue(s.is_schedule())


if __name__ == '__main__':
    unittest.main()
