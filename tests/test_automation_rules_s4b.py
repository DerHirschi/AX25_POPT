"""
DEV-Automation S4b: the five alarm outputs as predefined rules.
Table test: old GPIO task (poptGPIO_fnc) and new rule (rule engine + gpio_follow) run side by side
on the same fake pins and alarm sequence; the pin writes must be the same, tick for tick.
"""
import itertools
import types
import unittest
from unittest import mock

from automation import rules as R
from automation.gpio_actions import ALARM_TASKS, GpioFollowExecutor, rules_from_gpio_cfg
from cfg.default_config import getNew_gpio_pin_cfg
from poptGPIO import poptGPIO_fnc as F

TICK = 0.5


class Clock:
    def __init__(self):
        self.t = 5000.0

    def __call__(self):
        return self.t


class Pins:
    """ fake pins (logical values) with a write log; fail_read_at: tick index with read None """

    def __init__(self, clock):
        self.clock = clock
        self.val = {}
        self.log = []
        self.tick = -1
        self.fail_read_at = None

    def get(self, pin):
        if self.tick == self.fail_read_at:
            return None
        return self.val.get(pin, False)

    def set(self, pin, value):
        self.val[pin] = bool(value)
        self.log.append((self.tick, pin, bool(value)))
        return True


class OldGpio:
    """ the object the old GPIO_*AlarmOUT classes talk to (poptGPIO_main) """

    def __init__(self, pins, alarm):
        self._pins = pins
        self._alarm = alarm

    def get_gpioPH(self):
        return None

    def get_pin_val(self, pin):
        return self._pins.get(pin)

    def set_pin_val(self, pin, val):
        return self._pins.set(pin, val)

    def get_pms_alarm(self):
        return self._alarm()


def pattern(name):
    """ alarm on/off per tick (60 ticks = 30 s) """
    if name == 'short':
        return [False] * 4 + [True] * 6 + [False] * 50
    if name == 'long':
        return [False] * 2 + [True] * 40 + [False] * 18
    if name == 'twice':
        return [False] * 2 + [True] * 10 + [False] * 6 + [True] * 20 + [False] * 22
    if name == 'flutter':
        return [bool(i % 3 == 0) for i in range(60)]
    raise ValueError(name)


def pin_cfg(pin, blink, hold, task_timer, value):
    _key, cfg = getNew_gpio_pin_cfg(pin)
    cfg.update(task_name='pms_alarm', blink=blink, hold_timer=hold, task_timer=task_timer, value=value)
    return cfg


def run_old(cfg, alarms, fail_at=None):
    clock = Clock()
    pins = Pins(clock)
    pins.fail_read_at = fail_at
    idx = {'i': 0}
    # only the name 'time' inside poptGPIO_fnc, not time.time of the whole process (other threads)
    with mock.patch.object(F, 'time', types.SimpleNamespace(time=clock)):
        task = F.GPIO_PMSAlarmOUT(gpio=OldGpio(pins, lambda: alarms[idx['i']]), pin_cfg=cfg)
        for i in range(len(alarms)):
            clock.t += TICK
            pins.tick = idx['i'] = i
            if task.gpioFNC_get_e_state():          # poptGPIO_main.gpio_tasker drops a task with error
                continue
            task.gpioFNC_tasker()
    return pins.log


def run_new(cfg, alarms, fail_at=None):
    clock = Clock()
    pins = Pins(clock)
    pins.fail_read_at = fail_at
    idx = {'i': 0}
    rules = rules_from_gpio_cfg({f"pin_{cfg['pin']}": cfg})
    execu = GpioFollowExecutor(pins.get, pins.set, clock=clock)
    execu.prepare(rules)
    facts = R.Facts(alarms=lambda name: name == 'pms' and alarms[idx['i']])
    eng = R.RuleEngine(rules, facts=facts, executors={'gpio_follow': execu}, clock=clock)
    for i in range(len(alarms)):
        clock.t += TICK
        pins.tick = idx['i'] = i
        eng.tick()
    return pins.log


class MigrationTest(unittest.TestCase):
    def test_every_offered_task_has_an_alarm(self):
        """ the pin setup window offers exactly the five task names the rule core knows
        (since S4c poptGPIO_main has no task table any more) """
        import re
        with open('gui/settings/guiGPIO_PinSetup.py', encoding='utf-8') as fh:
            src = fh.read()
        offered = set(re.findall(r'^\s+(\w+_alarm)\s*=self\._setup_output_pins', src, re.M))
        self.assertEqual(offered, set(ALARM_TASKS))
        self.assertEqual(set(ALARM_TASKS.values()) - set(R.ALARMS), set())
        self.assertEqual(len(ALARM_TASKS), 5)

    def test_rules_from_cfg(self):
        cfg = {}
        for pin, task in ((17, 'dx_alarm'), (27, 'conn_alarm'), (22, ''), (23, 'sysop_alarm'), (24, 'nope')):
            key, c = getNew_gpio_pin_cfg(pin)
            c['task_name'] = task
            cfg[key] = c
        cfg['pin_23']['pin_dir_in'] = True          # input: no alarm output
        cfg['other'] = {'x': 1}
        rules = rules_from_gpio_cfg(cfg)
        self.assertEqual([r['id'] for r in rules], ['gpio_alarm_dx_alarm_17', 'gpio_alarm_conn_alarm_27'])
        for r in rules:
            self.assertEqual(R.validate_rule(r), ([], []))
            self.assertTrue(r['builtin'])
        self.assertEqual(rules[0]['trigger'], {'type': 'alarm', 'alarm': 'dx'})
        act = rules[0]['actions'][0]
        self.assertEqual((act['pin'], act['blink'], act['hold'], act['task_timer'], act['value']),
                         (17, 1, 0, 1, False))

    def test_empty(self):
        self.assertEqual(rules_from_gpio_cfg({}), [])
        self.assertEqual(rules_from_gpio_cfg(None), [])


class SameBehaviourTest(unittest.TestCase):
    """ table: blink x hold x task_timer x init value x alarm sequence """

    def test_table(self):
        cases = 0
        for blink, hold, task_timer, value, pat in itertools.product(
                (0, 1, 2.5), (0, 2, 3.7), (0, 1, 1.2), (False, True), ('short', 'long', 'twice', 'flutter')):
            cfg = pin_cfg(17, blink, hold, task_timer, value)
            alarms = pattern(pat)
            with self.subTest(blink=blink, hold=hold, task_timer=task_timer, value=value, pattern=pat):
                old = run_old(dict(cfg), alarms)
                new = run_new(dict(cfg), alarms)
                self.assertEqual(new, old)
                self.assertTrue(old)               # the case does something
            cases += 1
        self.assertEqual(cases, 216)

    def test_read_error_stops_both(self):
        cfg = pin_cfg(17, 1, 0, 0, False)
        alarms = pattern('long')
        with self.assertLogs('', level='ERROR'):
            old = run_old(dict(cfg), alarms, fail_at=10)
        with self.assertLogs('', level='ERROR'):
            new = run_new(dict(cfg), alarms, fail_at=10)
        self.assertEqual(new, old)
        self.assertTrue(all(tick < 10 for tick, _pin, _val in new))

    def test_behaviour_samples(self):
        """ readable spot checks of the table """
        follow = run_new(pin_cfg(17, 0, 0, 0, False), pattern('short'))
        self.assertEqual(follow, [(-1, 17, False), (4, 17, True), (10, 17, False)])
        pulse = run_new(pin_cfg(17, 0, 2, 0, False), pattern('long'))
        self.assertEqual(pulse, [(-1, 17, False), (2, 17, True), (6, 17, False)])   # 2 s on, then off
        blink = run_new(pin_cfg(17, 1, 0, 0, False), pattern('short'))
        self.assertEqual([v for _t, _p, v in blink], [False, True, False, True, False])


if __name__ == '__main__':
    unittest.main()
