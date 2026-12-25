"""R61 (DEV-TNC, KOORDINATION>TNC-31): what the port group window and the mesh page need, in pure modules.
port_group_model holds the config defaults, normalizing and the core check of the groups (from port_group),
mesh.config holds looks_like_call (from mesh.text_bridge). The old modules keep every name as the same object;
the pure modules load no PoPT module beyond their own constants, so the GUI imports them without the group
lock, the mesh bridge threads or the logger.
"""
import unittest

from tests.test_ax25_ports_lazy_r59 import run

GROUP_MODEL_NAMES = ('TX_GUARD_S', 'default_group_cfg', 'normalize_group_cfg', 'validate_groups', '_dist_bands',
                     '_int')
POPT_PACKAGES = ("ax25", "cfg", "core", "UserDB", "fnc", "cli", "classes", "bbs", "gui")


def _loaded(mod):
    return run(f'import {mod}\nprint(json.dumps(sorted(m for m in sys.modules '
               f'if m.split(".")[0] in {POPT_PACKAGES!r})))')


class TestSameObjects(unittest.TestCase):
    def test_port_group(self):
        from ax25.ax25_ports import port_group, port_group_model
        for name in GROUP_MODEL_NAMES:
            self.assertIs(getattr(port_group, name), getattr(port_group_model, name), name)
        self.assertFalse(hasattr(port_group_model, 'GROUP_CHANGE_LOCK'))
        self.assertEqual(port_group_model.default_group_cfg()['tx_guard_ms'], 150)
        valid, errors = port_group_model.validate_groups({1: dict(primary=1, members=[1, 2])},
                                                         {1: 'KISSTCP', 2: 'KISSSER'})
        self.assertEqual((sorted(valid), errors), ([1], []))

    def test_mesh(self):
        from ax25.ax25_ports.mesh import config, text_bridge
        self.assertIs(text_bridge.looks_like_call, config.looks_like_call)
        self.assertIs(text_bridge._CALL_RE, config._CALL_RE)
        self.assertTrue(config.looks_like_call('md1abc-7'))
        self.assertFalse(config.looks_like_call('hello'))


class TestPureModulesLoadNothing(unittest.TestCase):
    def test_port_group_model(self):
        self.assertEqual(_loaded('ax25.ax25_ports.port_group_model'),
                         ['ax25', 'ax25.ax25_ports', 'ax25.ax25_ports.port_group_const',
                          'ax25.ax25_ports.port_group_model', 'fnc', 'fnc.os_fnc'])  # fnc: ax25_ports/__init__

    def test_mesh_config(self):
        loaded = _loaded('ax25.ax25_ports.mesh.config')
        self.assertNotIn('ax25.ax25_ports.mesh.text_bridge', loaded)
        self.assertFalse([m for m in loaded if m.split('.')[0] in ('cfg', 'core', 'UserDB', 'gui')], loaded)


if __name__ == '__main__':
    unittest.main()
