"""
DEV-Automation S4d2: the alarm flags PMS mail, APRS mail and sysop bell live in the rule core
(AutomationManager.set_alarm), set by core_api. Behaviour with a fake handler (get_automation
missing / None / raising / set), the rule sees the flag without a GPIO device, and text checks
of core_api (no GPIO setter left).
"""
import inspect
import threading
import unittest
from datetime import datetime
from unittest.mock import MagicMock

import cli  # noqa: F401  (import order: avoids circular imports)
from automation import rules as R
from automation.manager import AutomationManager, SET_ALARMS
from automation.sensors import SensorStore
from core import core_api
from core.core_api import CoreAPI


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeHandler:
    """ what CoreAPI.__init__ and the alarm setters touch """
    def __init__(self, automation=None, get_automation=True, raises=False):
        self.port_manager = None
        self._automation = automation
        self._raises = raises
        self.gpio = MagicMock()
        if get_automation:
            self.get_automation = self._get

    def _get(self):
        if self._raises:
            raise RuntimeError('broken')
        return self._automation

    def get_gui(self):
        return None

    def get_GPIO(self):
        return self.gpio

    def get_all_connections(self):
        return {}


def manager(clock=None, ph=None):
    clock = clock or Clock()
    return AutomationManager(get_gpio=lambda: None, get_port_handler=lambda: ph or MagicMock(),
                             store=SensorStore(clock=clock), clock=clock,
                             now=lambda: datetime(2026, 12, 21, 12, 0))


class ManagerFlagTest(unittest.TestCase):
    def test_default_off(self):
        mgr = manager()
        for name in SET_ALARMS:
            self.assertFalse(mgr.get_alarm(name), name)

    def test_set_and_reset(self):
        mgr = manager()
        for name in SET_ALARMS:
            mgr.set_alarm(name, True)
            self.assertTrue(mgr.get_alarm(name))
            self.assertTrue(mgr._fact_alarm(name))
            mgr.set_alarm(name, False)
            self.assertFalse(mgr._fact_alarm(name))

    def test_unknown_name_ignored(self):
        mgr = manager()
        mgr.set_alarm('dx', True)                  # read from the core, not settable
        mgr.set_alarm('bogus', True)
        mgr.set_alarm(None, True)
        self.assertNotIn('bogus', mgr._alarms)
        self.assertFalse(mgr.get_alarm('bogus'))

    def test_set_alarm_runs_no_rule(self):
        mgr = manager()
        calls = []
        mgr.engine.executors['var'] = lambda *a: calls.append(a)
        mgr.set_user_rules([R.new_rule('p', {'type': 'alarm', 'alarm': 'pms'},
                                       [{'type': 'var', 'name': 'x', 'on': '1', 'off': '0'}])])
        mgr.set_alarm('pms', True)
        self.assertEqual(calls, [])                # only in the next tick

    def test_rule_sees_flag_without_gpio(self):
        clock = Clock()
        mgr = manager(clock)
        mgr.set_user_rules([R.new_rule('p', {'type': 'alarm', 'alarm': 'pms'},
                                       [{'type': 'var', 'name': 'pmsflag', 'on': 'yes', 'off': 'no'}])])
        mgr.tick()
        mgr.set_alarm('pms', True)
        clock.t += 0.5
        mgr.tick()
        self.assertEqual(mgr._store.value('pmsflag'), 'yes')
        mgr.set_alarm('pms', False)
        clock.t += 0.5
        mgr.tick()
        self.assertEqual(mgr._store.value('pmsflag'), 'no')

    def test_threads(self):
        mgr = manager()
        def run():
            for i in range(2000):
                mgr.set_alarm('aprs', i % 2 == 0)
        ts = [threading.Thread(target=run) for _ in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertIn(mgr.get_alarm('aprs'), (True, False))

    def test_reload_error_does_not_raise(self):
        mgr = manager()
        mgr._reload = MagicMock(side_effect=ValueError('bad config'))
        mgr.tick()                                  # logged, core loop goes on
        mgr.set_alarm('sysop', True)
        self.assertTrue(mgr.get_alarm('sysop'))


class CoreApiTest(unittest.TestCase):
    def api(self, **kw):
        h = FakeHandler(**kw)
        return CoreAPI(h), h

    def test_set(self):
        mgr = manager()
        api, h = self.api(automation=mgr)
        api.set_pmsMailAlarm(True)
        api.set_aprsMailAlarm_PH(True)
        api.set_noty_bell_PH(3, 'hi')
        self.assertTrue(all(mgr.get_alarm(n) for n in SET_ALARMS))
        api.set_pmsMailAlarm(False)
        api.set_aprsMailAlarm_PH(False)
        api.reset_noty_bell_PH()
        self.assertFalse(any(mgr.get_alarm(n) for n in SET_ALARMS))
        h.gpio.set_pms_alarm.assert_not_called()    # the GPIO object holds no flag any more
        h.gpio.set_sysop_alarm.assert_not_called()

    def test_get_automation_missing(self):
        api, _ = self.api(get_automation=False)
        api.set_pmsMailAlarm(True)                  # no exception
        api.set_noty_bell_PH(1)

    def test_get_automation_none_logs_once(self):
        api, _ = self.api(automation=None)
        with self.assertLogs('PoPT', level='DEBUG') as cm:
            api.set_pmsMailAlarm(True)
            api.set_aprsMailAlarm_PH(True)
            core_api.logger.debug('end')
        self.assertEqual(sum('no rule core' in m for m in cm.output), 1)

    def test_get_automation_raises(self):
        api, _ = self.api(raises=True)
        api.set_pmsMailAlarm(True)                  # logged, not raised
        api.reset_noty_bell_PH()

    def test_set_alarm_raises(self):
        broken = MagicMock()
        broken.set_alarm.side_effect = RuntimeError('x')
        api, _ = self.api(automation=broken)
        api.set_aprsMailAlarm_PH(True)

    def test_text_no_gpio_setter(self):
        src = inspect.getsource(core_api.CoreAPI)
        for old in ('set_pms_alarm', 'set_aprs_alarm', 'set_sysop_alarm'):
            self.assertNotIn(old, src)
        self.assertIn("getattr(self._popt_handler, 'get_automation', None)", src)
        self.assertIn("getattr(automation, 'set_alarm', None)", src)



class GpioNoFlagsTest(unittest.TestCase):
    def test_gpio_main_has_no_alarm_flags(self):
        import os
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            'poptGPIO', 'poptGPIO_main.py')
        with open(path, encoding='utf-8') as f:
            src = f.read()
        for old in ('_is_pms_alarm', '_is_aprs_alarm', '_is_sysop_alarm', 'def set_pms_alarm',
                    'def get_pms_alarm', 'def set_sysop_alarm', 'def get_aprs_alarm'):
            self.assertNotIn(old, src)


if __name__ == '__main__':
    unittest.main()
