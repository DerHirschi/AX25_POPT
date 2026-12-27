"""
PRIO 107 (WEB>CORE-11 point 4, KOORDINATION): net_admin.OPEN_LOCAL_ONLY - a switch the net may never turn on
(mqtt_cfg enabled / commands): cfg.set or cfg.set_many from a remote admin that turns one on is refused with
CORE_ONLY_TEXT, also with gui.remote_system; turning it off, leaving it off or leaving it on stays open.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.ui_port import net_admin as N


class TestOpening(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(N.OPEN_LOCAL_ONLY['mqtt_cfg'], frozenset({'enabled', 'commands'}))

    def test_opening_local_only(self):
        off = {'enabled': False, 'commands': False, 'host': 'broker.example'}
        on = {'enabled': True, 'commands': True}
        f = N.opening_local_only
        self.assertEqual(f('mqtt_cfg', off, dict(off, enabled=True)), ['enabled'])
        self.assertEqual(f('mqtt_cfg', off, dict(off, enabled=True, commands=1)), ['commands', 'enabled'])
        self.assertEqual(f('mqtt_cfg', on, dict(on, commands=False)), [])         # off: always
        self.assertEqual(f('mqtt_cfg', on, on), [])                                # on stays on
        self.assertEqual(f('mqtt_cfg', off, {'host': 'other.example'}), [])       # left out: stored value
        self.assertEqual(f('mqtt_cfg', None, {'enabled': True}), ['enabled'])     # nothing stored yet
        self.assertEqual(f('mqtt_cfg', off, 'garbage'), ['commands', 'enabled'])  # unknown shape: closed
        self.assertEqual(f('planner_cfg', {}, {'enabled': True}), [])             # other areas: not here


class TestCfgSetRule(unittest.TestCase):
    OFF = {'enabled': False, 'commands': False, 'host': 'broker.example', 'port': 1883}

    def rule(self, name, args, stored=None):
        with mock.patch.object(N, '_stored', return_value=dict(stored if stored is not None else self.OFF)):
            return N._cfg_rule(name)(args, None)

    def test_switch_on_refused(self):
        for key in ('enabled', 'commands'):
            with self.subTest(key):
                self.assertEqual(self.rule('cfg.set', {'area': 'mqtt_cfg', 'value': dict(self.OFF, **{key: True})}),
                                 N.CORE_ONLY_TEXT)
                self.assertEqual(self.rule('cfg.set_many', {'items': [
                    {'area': 'mqtt_cfg', 'value': dict(self.OFF, **{key: True})}]}), N.CORE_ONLY_TEXT)

    def test_off_and_other_fields_open(self):
        on = dict(self.OFF, enabled=True, commands=True)
        self.assertEqual(self.rule('cfg.set', {'area': 'mqtt_cfg', 'value': dict(on, commands=False)}, on), '')
        self.assertEqual(self.rule('cfg.set', {'area': 'mqtt_cfg', 'value': dict(self.OFF, publish_interval_s=60)}),
                         '')

    def test_remote_system_does_not_open_it(self):
        from core.ui_port.commands import COMMANDS
        import core.ui_port  # noqa: F401
        entry = COMMANDS['cfg.set']
        args = {'area': 'mqtt_cfg', 'value': dict(self.OFF, enabled=True)}
        with mock.patch.object(N, '_stored', return_value=dict(self.OFF)), \
                mock.patch.object(N, 'remote_system_on', return_value=True):
            self.assertEqual(N.refusal(entry, 'net', 'admin', args), N.CORE_ONLY_TEXT)
            self.assertEqual(N.refusal(entry, 'local', 'admin', args), '')         # the core's computer


if __name__ == '__main__':
    unittest.main()
