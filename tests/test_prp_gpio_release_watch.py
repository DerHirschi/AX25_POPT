"""
SECURITY>KOORDINATION-540 SOLL 4 at the PRP side (KOORDINATION, DEV-Direwolf's RemoteGpio.release_all): a running
time of a SET or PULSE over PRP ends when ui_gpio_enabled (or PRP-UI) goes off, when the caller loses gpio_set
(also by the remote lock) and when the hub stops (prp/prp_gpio/wiring.ReleaseWatch, PRPDatagramHub.add_ticker).
"""
import unittest
from unittest import mock

from prp.prp_gpio import wiring
from prp.prp_ui import hub as hub_mod


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeGpio:
    def __init__(self):
        self.calls = []
        self.fail = None

    def release_all(self, way=None, call=None):
        if self.fail:
            raise self.fail
        self.calls.append((way, call))
        return [(17, way, call or 'MD1OPR', 'ok')]


class WatchTest(unittest.TestCase):
    def setUp(self):
        self.gpio = FakeGpio()
        self.on = True
        self.rights = {'MD1OPR': True, 'MD2OPR': True}
        self.audits = []
        self.clock = Clock()
        self.locked = False
        self.watch = wiring.ReleaseWatch(lambda: self.gpio, self._right, lambda: self.on, self._audit,
                                         clock=self.clock, locked=lambda: self.locked)

    def _right(self, call, name):
        assert name == 'gpio_set'
        right = self.rights[call]
        if isinstance(right, Exception):
            raise right
        return right

    def _audit(self, action, call, **detail):
        self.audits.append((action, call, detail))
        return True

    def tick(self):
        self.clock.now += wiring.RELEASE_CHECK_S
        self.watch.tick()

    def test_switched_off_ends_all_prp_times_once(self):
        self.tick()
        self.assertEqual(self.gpio.calls, [])                       # on, nobody switched: nothing to do
        self.on = False
        with self.assertLogs(level='WARNING'):
            self.tick()
        self.assertEqual(self.gpio.calls, [('prp', None)])
        self.tick()
        self.assertEqual(self.gpio.calls, [('prp', None)])          # stays off: once
        self.assertEqual(self.audits[0][0], 'gpio_release')
        self.assertEqual(self.audits[0][2]['why'], 'switched off')

    def test_right_withdrawn_ends_only_that_callers_times(self):
        self.watch.note('MD1OPR')
        self.watch.note('MD2OPR')
        self.tick()
        self.assertEqual(self.gpio.calls, [])
        self.rights['MD1OPR'] = False
        with self.assertLogs(level='WARNING'):
            self.tick()
        self.assertEqual(self.gpio.calls, [('prp', 'MD1OPR')])
        self.tick()
        self.assertEqual(self.gpio.calls, [('prp', 'MD1OPR')])      # forgotten after its release

    def test_unreadable_right_or_switch_counts_as_gone(self):
        self.watch.note('MD1OPR')
        self.rights['MD1OPR'] = RuntimeError('db')
        with self.assertLogs(level='WARNING'):
            self.tick()
        self.assertEqual(self.gpio.calls, [('prp', 'MD1OPR')])
        self.watch.enabled = mock.Mock(side_effect=OSError('cfg'))
        with self.assertLogs(level='WARNING'):
            self.tick()
        self.assertEqual(self.gpio.calls[-1], ('prp', None))

    def test_rights_checked_every_release_check_s(self):
        self.watch.note('MD1OPR')
        self.watch.tick()                                           # rights checked, next check in 2 s
        self.rights['MD1OPR'] = False
        self.clock.now += wiring.RELEASE_CHECK_S / 2
        self.watch.tick()
        self.assertEqual(self.gpio.calls, [])                       # not due yet
        with self.assertLogs(level='WARNING'):
            self.tick()
        self.assertEqual(self.gpio.calls, [('prp', 'MD1OPR')])

    def test_switch_off_and_lock_act_in_the_same_round(self):
        """ SECURITY>PRP-81 KANN 1: no waiting for the 2 s check: the next hub round (0.2 s) ends the times """
        self.watch.note('MD1OPR')
        self.watch.note('MD2OPR')
        self.watch.tick()                                           # rights checked just now
        self.locked = True
        with self.assertLogs(level='WARNING'):
            self.watch.tick()                                       # same clock: the lock acts at once
        self.assertEqual(sorted(self.gpio.calls), [('prp', 'MD1OPR'), ('prp', 'MD2OPR')])
        self.assertEqual({a[2]['why'] for a in self.audits}, {'remote lock'})
        self.watch.tick()
        self.assertEqual(len(self.gpio.calls), 2)                   # once: the callers are forgotten
        self.locked = False
        self.on = False
        with self.assertLogs(level='WARNING'):
            self.watch.tick()                                       # same clock: the switch acts at once
        self.assertEqual(self.gpio.calls[-1], ('prp', None))

    def test_lock_without_callers_releases_nothing_and_unreadable_lock_counts(self):
        self.locked = True
        self.watch.tick()
        self.assertEqual(self.gpio.calls, [])                       # local times (no PRP caller) stay
        self.locked = False
        self.watch.note('MD1OPR')
        self.watch._locked = mock.Mock(side_effect=OSError('lock file'))
        with self.assertLogs(level='WARNING'):
            self.watch.tick()
        self.assertEqual(self.gpio.calls, [('prp', 'MD1OPR')])

    def test_stop_ends_all_and_errors_never_raise(self):
        with self.assertLogs(level='WARNING'):
            self.watch.stop()
        self.assertEqual(self.gpio.calls, [('prp', None)])
        self.gpio.fail = RuntimeError('hw')
        with self.assertLogs(level='ERROR'):
            self.watch.stop()
        self.gpio = None                                            # no GPIO side: nothing PRP could have started
        self.watch.stop()

    def test_has_right_notes_the_granted_setter(self):
        watch = mock.Mock()
        rights = mock.Mock()
        rights.is_cli_right.side_effect = lambda call, name, _default: call == 'MD1OPR'
        with mock.patch.object(wiring, 'is_remote_locked', return_value=False), \
                mock.patch('UserDB.rights_manager.PRPRightsManager', return_value=rights):
            has_right = wiring.make_has_right(mock.Mock(), watch)
            self.assertTrue(has_right('MD1OPR', 'gpio_set'))
            self.assertTrue(has_right('MD1OPR', 'gpio_read'))
            self.assertFalse(has_right('MD9XXX', 'gpio_set'))
        watch.note.assert_called_once_with('MD1OPR')


class HubTickerTest(unittest.TestCase):
    def test_ticker_runs_off_too_and_stop_calls_on_stop(self):
        hub = hub_mod.PRPDatagramHub(mock.Mock(), lambda *f: None, lambda port: 100.0, enabled=lambda: False)
        ticks, stops = [], []
        hub.add_ticker(lambda: ticks.append(1), on_stop=lambda: stops.append(1))
        hub.add_ticker(mock.Mock(side_effect=RuntimeError('x')))    # one failing timer stops nothing
        with mock.patch.object(hub, '_stop') as stop_event, self.assertLogs(level='ERROR'):
            stop_event.wait.side_effect = [False, True]             # one round, then stop
            hub._run()
        self.assertEqual(ticks, [1])
        hub.stop()
        self.assertEqual(stops, [1])

    def test_register_adds_the_watch(self):
        hub = mock.Mock()
        svc = mock.Mock()
        with mock.patch.object(wiring, 'get_service', return_value=svc):
            wiring.register(hub, mock.Mock())
        hub.add_ticker.assert_called_once_with(svc.release_watch.tick, on_stop=svc.release_watch.stop)
        hub._is_on = lambda: False                                  # PRP-UI off counts as the service off
        with mock.patch.object(wiring, 'gpio_enabled', return_value=True):
            self.assertFalse(svc.release_watch.enabled())
        hub._is_on = lambda: True
        with mock.patch.object(wiring, 'gpio_enabled', return_value=True):
            self.assertTrue(svc.release_watch.enabled())


if __name__ == '__main__':
    unittest.main()
