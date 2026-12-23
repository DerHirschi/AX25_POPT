"""PRIO 53 X-H (R42): since the station alarm (R41) the DX alarm comes for every reason (new, rare, back ...). The DX
mode starts automatically (auto_on_dx_alarm) only for the reasons in dx_mode_cfg['auto_reasons'], by default only
'dx' (X10): 'rare' or 'new' do NOT start it. The MH listener only queues, tick() decides. Fakes only; calls invented."""
import unittest

from core import dx_mode as dxm
from core.dx_mode import DxMode
from test_dx_mode import _Base


def _ev(reason, port=1, **over):
    ev = dict(event='station_alarm', ts=1.0, call='MD5DX', base='MD5DX', reason=reason, port=port, source='ax25',
              km=None, bearing=None, locator='', path=[], days=0, pattern='', more=0)
    ev.update(over)
    return ev


class _Case(_Base):
    def dx(self):
        dx = super().dx()
        dx.station_alarm_on = True
        return dx

    def auto(self, reasons=None):
        self.cfg['auto_on_dx_alarm'] = True
        if reasons is not None:
            self.cfg['auto_reasons'] = reasons


class TestDefaults(_Case):
    def test_rare_and_new_do_not_start_by_default(self):
        self.auto()
        self.cfg.pop('auto_reasons', None)                     # config without the key (old saved config)
        dx = self.dx()
        for reason in ('rare', 'new', 'back', 'unknown', 'list'):
            dx.on_station_alarm(_ev(reason))
            dx.on_dx_alarm(True)                               # the MH calls set_dxAlarm for every reason
            dx.tick()
        self.assertEqual(dx.active_ports(), frozenset())
        self.assertEqual(self.bbs.calls, [])

    def test_dx_starts_on_its_port(self):
        self.auto()
        dx = self.dx()
        dx.on_station_alarm(_ev('dx', port=2))
        self.assertEqual(dx.active_ports(), frozenset())       # only queued
        dx.tick()
        self.assertEqual(dx.active_ports(), frozenset({2}))
        self.assertEqual(dx.status()['by'], 'dx_alarm')

    def test_auto_off_nothing(self):
        dx = self.dx()
        dx.on_station_alarm(_ev('dx'))
        dx.tick()
        self.assertEqual(dx.active_ports(), frozenset())

    def test_default_value(self):
        self.assertEqual(DxMode.auto_reasons({}), frozenset({'dx'}))
        self.assertEqual(DxMode.auto_reasons({'auto_reasons': ['x', 5]}), frozenset({'dx'}))
        self.assertEqual(DxMode.auto_reasons({'auto_reasons': 'NEW'}), frozenset({'new'}))
        self.assertEqual(DxMode.auto_reasons({'auto_reasons': None}), frozenset({'dx'}))


class TestChosenReasons(_Case):
    def test_new_ticked(self):
        self.auto(['new', 'dx'])
        dx = self.dx()
        dx.on_station_alarm(_ev('rare'))
        dx.tick()
        self.assertEqual(dx.active_ports(), frozenset())
        dx.on_station_alarm(_ev('new', port=1))
        dx.tick()
        self.assertEqual(dx.active_ports(), frozenset({1}))

    def test_fixed_port_list(self):
        self.auto()
        self.cfg['ports'] = [2]
        dx = self.dx()
        dx.on_station_alarm(_ev('dx', port=1))
        dx.tick()
        self.assertEqual(dx.active_ports(), frozenset({2}))

    def test_axip_port_never(self):
        self.auto()
        dx = self.dx()
        dx.on_station_alarm(_ev('dx', port=3))
        dx.tick()
        self.assertEqual(dx.active_ports(), frozenset())

    def test_more_and_bad_events_ignored(self):
        self.auto(list(dxm.AUTO_REASONS))
        dx = self.dx()
        for ev in (None, {}, 'x', _ev('more', port=None), _ev('aprs_is'), _ev('dx', event='other')):
            dx.on_station_alarm(ev)
        dx.tick()
        self.assertEqual(dx.active_ports(), frozenset())

    def test_queue_is_bounded(self):
        dx = self.dx()
        for _ in range(dxm.ALARM_QUEUE_MAX + 50):
            dx.on_station_alarm(_ev('rare'))
        self.assertEqual(len(dx._alarms), dxm.ALARM_QUEUE_MAX)
        dx.tick()
        self.assertEqual(len(dx._alarms), 0)


class TestTail(_Case):
    def test_dx_again_restarts_tail_rare_does_not(self):
        self.auto()
        self.cfg['tail_min'] = 10
        dx = self.dx()
        dx.on_station_alarm(_ev('dx'))
        dx.tick()
        dx.on_dx_alarm(False)                                  # alarm reset: tail starts
        tail = dx.status()['tail_until']
        self.assertTrue(tail)
        dx.on_station_alarm(_ev('rare'))
        dx.tick()
        self.assertEqual(dx.status()['tail_until'], tail)      # a 'rare' alarm does not keep DX mode
        dx.on_station_alarm(_ev('dx'))
        dx.tick()
        self.assertEqual(dx.status()['tail_until'], 0.0)
        self.clock.t += 11 * 60
        dx.tick()
        self.assertEqual(dx.active_ports(), frozenset({1}))   # tail was reset: still on


class TestOldMh(_Base):
    """ an MH without the station alarm: set_dxAlarm starts it as before (no reason known) """
    def test_old_path(self):
        self.cfg['auto_on_dx_alarm'] = True
        dx = self.dx()
        self.assertFalse(dx.station_alarm_on)
        dx.on_dx_alarm(True)
        self.assertEqual(dx.active_ports(), frozenset({1}))


class TestEvent(_Case):
    """ X-G3: the automation gets on/off with by and ports """
    def test_on_more_ports_off(self):
        got = []
        dx = self.dx()
        dx.add_dx_mode_listener(got.append)
        dx.add_dx_mode_listener(got.append)                    # twice counts once
        dx.start([1], by='rule:7')
        dx.start([1, 2], by='hand')
        dx.stop(by='cli:MD1ABC')
        self.assertEqual(got, [{'event': 'dx_mode', 'on': True, 'by': 'rule:7', 'ports': [1]},
                               {'event': 'dx_mode', 'on': True, 'by': 'hand', 'ports': [2]},
                               {'event': 'dx_mode', 'on': False, 'by': 'cli:MD1ABC', 'ports': [1, 2]}])
        self.assertEqual(dx.status()['by'], '')

    def test_status_by_and_broken_listener(self):
        dx = self.dx()
        dx.add_dx_mode_listener(lambda ev: 1 / 0)
        got = []
        dx.add_dx_mode_listener(got.append)
        from unittest import mock
        with mock.patch('core.dx_mode.logger') as log:
            self.assertTrue(dx.start([1], by='rule:3'))
        log.error.assert_called()
        self.assertEqual(dx.status()['by'], 'rule:3')
        self.assertEqual(len(got), 1)
        dx.remove_dx_mode_listener(got.append)
        dx.stop()
        self.assertEqual(len(got), 1)


class TestWiring(unittest.TestCase):
    def test_popt_core_subscribes(self):
        from unittest import mock
        from types import SimpleNamespace
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)
        got = []
        core._bbs = core._routing_engine = None
        core._mh = SimpleNamespace(add_station_alarm_listener=got.append)
        with mock.patch.object(DxMode, '_read_state', return_value=0.0):
            dx = core._start_dx_mode()
        self.assertEqual(got, [dx.on_station_alarm])
        self.assertTrue(dx.station_alarm_on)
        core._mh = object()                                    # older MH
        with mock.patch.object(DxMode, '_read_state', return_value=0.0):
            self.assertFalse(core._start_dx_mode().station_alarm_on)


if __name__ == '__main__':
    unittest.main()
