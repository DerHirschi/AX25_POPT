"""
DEV-Automation S4c: the rule core in PoPT (automation/manager.py) with fake GPIO, fake port handler
and an own sensor store. Hooks in core_tasker/popt_core are checked as text (popt_core needs
optional packages to import).
"""
import unittest
from datetime import datetime
from unittest.mock import MagicMock

from automation import rules as R
from automation.manager import AutomationManager, VAR_MAX_LEN, var_text
from automation.sensors import SensorStore, TEXT, TEMPERATURE, replace_vars, sensor_lookup
from cfg.default_config import getNew_gpio_pin_cfg
from cfg.logger_config import logger


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeGpio:
    def __init__(self, conf=None):
        self.conf = conf or {}
        self.cfg_generation = 1
        self.val = {}
        self.writes = []
        self.pms = False
        self.closed = False

    def get_gpio_conf(self):
        return self.conf

    def get_pin_val(self, pin):
        if pin not in self.val:
            raise IOError(f"pin_{pin} not in Config")
        return self.val[pin]

    def set_pin_val(self, pin, value):
        if self.closed:
            raise IOError('GPIO closed')
        self.val[pin] = bool(value)
        self.writes.append((pin, bool(value)))
        return True

    def get_pms_alarm(self):
        return self.pms


class FakePH:
    def __init__(self):
        self.api = MagicMock()
        self.api.get_dxAlarm.return_value = False
        self.conns = {}
        self.bbs = MagicMock()
        self.bbs.fwd_active.return_value = False

    def get_all_connections(self):
        return self.conns

    def get_bbs(self):
        return self.bbs


def own_rule(rid, trigger, actions, **kw):
    r = R.new_rule(rid, trigger, actions)
    r.update(kw)
    return r


class Base(unittest.TestCase):
    def make(self, gpio=None, rules=()):
        self.clock = Clock()
        self.store = SensorStore(clock=self.clock)
        self.gpio = gpio
        self.ph = FakePH()
        self.mgr = AutomationManager(get_gpio=lambda: self.gpio, get_port_handler=lambda: self.ph,
                                     store=self.store, clock=self.clock, now=lambda: datetime(2026, 12, 21, 12, 0))
        self.mgr.set_user_rules(list(rules))
        return self.mgr

    def step(self, n=1):
        for _ in range(n):
            self.clock.t += 0.5
            self.mgr.tick()


class BuiltinTest(Base):
    def test_alarm_rule_from_gpio_cfg(self):
        key, cfg = getNew_gpio_pin_cfg(17)
        cfg.update(task_name='pms_alarm', blink=0, hold_timer=None, task_timer=0)
        gpio = FakeGpio({key: cfg})
        gpio.val[17] = False
        self.make(gpio)
        self.step()
        self.assertEqual(gpio.writes, [(17, False)])            # init value
        self.mgr.set_alarm('pms', True)                         # S4d2: flag in the rule core
        self.step()
        self.assertTrue(gpio.val[17])
        self.mgr.set_alarm('pms', False)
        self.step()
        self.assertFalse(gpio.val[17])

    def test_new_generation_reloads(self):
        gpio = FakeGpio({})
        self.make(gpio)
        self.step()
        self.assertEqual(self.mgr.engine.rules(), [])
        key, cfg = getNew_gpio_pin_cfg(5)
        cfg['task_name'] = 'conn_alarm'
        gpio.conf = {key: cfg}
        gpio.val[5] = False
        self.step()
        self.assertEqual(self.mgr.engine.rules(), [])            # same generation: no reload
        gpio.cfg_generation += 1
        self.step()
        self.assertEqual([r['id'] for r in self.mgr.engine.rules()], ['gpio_alarm_conn_alarm_5'])

    def test_own_rule_cannot_take_a_builtin_id(self):
        key, cfg = getNew_gpio_pin_cfg(5)
        cfg['task_name'] = 'conn_alarm'
        gpio = FakeGpio({key: cfg})
        gpio.val[5] = False
        fake = own_rule('gpio_alarm_conn_alarm_5', {'type': 'cli', 'command': 'X'}, [{'type': 'var', 'name': 'x'}])
        self.make(gpio, [fake, own_rule('b', {'type': 'cli', 'command': 'Y'}, [{'type': 'var', 'name': 'y'}],
                                        builtin=True)])
        self.step()
        rules = self.mgr.engine.rules()
        self.assertEqual([r['id'] for r in rules], ['gpio_alarm_conn_alarm_5'])
        self.assertEqual(rules[0]['trigger']['type'], 'alarm')


class FactsTest(Base):
    def test_alarms(self):
        self.make(FakeGpio())
        self.assertFalse(self.mgr._fact_alarm('dx'))
        self.ph.api.get_dxAlarm.return_value = True
        self.ph.conns = {1: object()}
        self.ph.bbs.fwd_active.return_value = True
        self.gpio.pms = True                                    # S4d2: GPIO flags are not read any more
        self.assertFalse(self.mgr._fact_alarm('pms'))
        self.mgr.set_alarm('pms', True)
        for name in ('dx', 'conn', 'fwd', 'pms'):
            self.assertTrue(self.mgr._fact_alarm(name), name)
        self.assertFalse(self.mgr._fact_alarm('aprs'))

    def test_without_gpio(self):
        self.make(None, [own_rule('s', {'type': 'sensor', 'name': 'cpuTemp', 'above': 60},
                                  [{'type': 'var', 'name': 'hot', 'on': 'yes', 'off': 'no'}])])
        self.assertIsNone(self.mgr._fact_gpio(17))
        self.assertFalse(self.mgr._fact_alarm('pms'))
        self.store.set('cpuTemp', 70.0, TEMPERATURE, 'cpu')
        self.step()
        self.assertEqual(self.store.value('hot'), 'yes')
        self.store.set('cpuTemp', 50.0, TEMPERATURE, 'cpu')
        self.step()
        self.assertEqual(self.store.value('hot'), 'no')


class ActionTest(Base):
    def test_var_in_text(self):
        self.make(None, [own_rule('d', {'type': 'cli', 'command': 'DOOR'},
                                  [{'type': 'var', 'name': 'door', 'on': 'open'}])])
        self.mgr.engine.fire('cli', 'door')
        self.step(3)
        self.assertEqual(self.store.get('door').kind, TEXT)
        self.assertEqual(replace_vars('Door: $door, T $cpuX', sensor_lookup(self.store)), 'Door: open, T $cpuX')

    def test_var_does_not_overwrite_a_sensor(self):
        self.make(None, [own_rule('d', {'type': 'cli', 'command': 'X'},
                                  [{'type': 'var', 'name': 'cpuTemp', 'on': 'hacked'}])])
        self.store.set('cpuTemp', 40.0, TEMPERATURE, 'cpu')
        self.mgr.engine.fire('cli', 'X')
        with self.assertLogs(logger, level='WARNING'):
            self.step()
        self.assertEqual(self.store.value('cpuTemp'), 40.0)

    def test_var_text_is_clean(self):
        self.assertEqual(var_text('a\rb\nc\x00'), 'a b c')
        self.assertEqual(len(var_text('x' * 100)), VAR_MAX_LEN)
        self.assertEqual(var_text(None), '')

    def test_var_name_validated(self):
        for bad in ('', '$x', 'a b', '1abc', 'x' * 17):
            r = own_rule('v', {'type': 'cli', 'command': 'X'}, [{'type': 'var', 'name': bad}])
            self.assertTrue(R.validate_rule(r)[0], bad)

    def test_gpio_set(self):
        gpio = FakeGpio()
        gpio.val[4] = False
        gpio.val[17] = False
        self.make(gpio, [own_rule('g', {'type': 'gpio_level', 'pin': 4},
                                  [{'type': 'gpio_set', 'pin': 17, 'on': True, 'off': False}])])
        gpio.val[4] = True
        self.step()
        gpio.val[4] = False
        self.step()
        self.assertEqual(gpio.writes, [(17, True), (17, False)])

    def test_gpio_pulse(self):
        gpio = FakeGpio()
        gpio.val[17] = False
        self.make(gpio, [own_rule('p', {'type': 'cli', 'command': 'P'},
                                  [{'type': 'gpio_pulse', 'pin': 17, 'seconds': 2}])])
        self.mgr.engine.fire('cli', 'P')
        self.step()
        self.assertTrue(gpio.val[17])
        self.step(3)                    # 1.5 s
        self.assertTrue(gpio.val[17])
        self.step()                     # 2 s
        self.assertFalse(gpio.val[17])
        self.assertEqual(gpio.writes, [(17, True), (17, False)])

    def test_gpio_pulse_limits(self):
        gpio = FakeGpio()
        gpio.val[17] = False
        self.make(gpio, [own_rule('p', {'type': 'cli', 'command': 'P'},
                                  [{'type': 'gpio_pulse', 'pin': 17, 'seconds': 10 ** 9}])])
        self.mgr.engine.fire('cli', 'P')
        self.step()
        self.assertEqual(self.mgr._pulses[('p', 17)], self.clock.t + 3600.0)
        bad = own_rule('q', {'type': 'cli', 'command': 'P'}, [{'type': 'gpio_pulse', 'pin': 17, 'seconds': 'nan'}])
        self.assertTrue(R.validate_rule(bad)[0])

    def test_sysop_msg(self):
        self.make(None, [own_rule('m', {'type': 'cli', 'command': 'M'},
                                  [{'type': 'sysop_msg', 'on': 'Door open\r!'}])])
        self.mgr.engine.fire('cli', 'M')
        with self.assertLogs(logger, level='INFO') as logs:
            self.step()
        self.assertTrue(any("rule 'm': Door open !" in line for line in logs.output))
        self.ph.api.sysmsg_to_gui.assert_called_once_with('Automation: Door open !')

    def test_radio_action_without_executor_is_logged(self):
        self.make(None, [own_rule('b', {'type': 'cli', 'command': 'B'}, [{'type': 'beacon', 'beacon_id': 'b1'}])])
        self.mgr.engine.fire('cli', 'B')
        with self.assertLogs(logger, level='WARNING'):
            self.step()

    def test_stop(self):
        gpio = FakeGpio()
        gpio.val[4] = False
        gpio.val[17] = False
        self.make(gpio, [own_rule('g', {'type': 'gpio_level', 'pin': 4}, [{'type': 'gpio_set', 'pin': 17}])])
        self.step()
        self.mgr.stop()
        gpio.val[4] = True
        self.step()
        self.assertEqual(gpio.writes, [])

    def test_closed_gpio_does_not_stop_other_rules(self):
        gpio = FakeGpio()
        gpio.val[4] = False
        gpio.val[17] = False
        self.make(gpio, [own_rule('g', {'type': 'gpio_level', 'pin': 4}, [{'type': 'gpio_set', 'pin': 17}]),
                         own_rule('v', {'type': 'gpio_level', 'pin': 4}, [{'type': 'var', 'name': 'k', 'on': 'x'}])])
        gpio.closed = True
        gpio.val[4] = True
        with self.assertLogs(logger, level='ERROR'):
            self.step()
        self.assertEqual(self.store.value('k'), 'x')


class CoreHookTest(unittest.TestCase):
    def test_core_tasker_ticks_after_gpio(self):
        with open('core/core_tasker.py', encoding='utf-8') as fh:
            src = fh.read()
        body = src[src.index('def _gpio_task(self):'):]
        body = body[:body.index('\n    def ')]
        self.assertLess(body.index('gpio.gpio_tasker()'), body.index('automation.tick()'))
        self.assertNotIn('gpio_tasker_q', src)

    def test_popt_core_stops_rules_before_gpio_close(self):
        with open('core/popt_core.py', encoding='utf-8') as fh:
            src = fh.read()
        self.assertIn('AutomationManager(get_gpio=self.get_GPIO', src)
        close = src[src.index('def close_popt'):]                      # steps since a8fdb153 (_close_step)
        self.assertLess(close.index('automation.stop'), close.index('close_gpio_pins'))
        init = src[src.index('self._automation = AutomationManager'):]
        self.assertIn('self._automation = None', init[:400])      # init error does not stop the core


if __name__ == '__main__':
    unittest.main()
