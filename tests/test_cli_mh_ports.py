import cli  # noqa: F401
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cli.cli_units import fmt_distance
from cli_fake import make_cli


def entry(call, port):
    return SimpleNamespace(own_call=call, port_id=port, last_seen=datetime.now(), route=[], pac_n=1)


class TestMhAllPorts(unittest.TestCase):
    """ MH / LMH without parameters: all ports (user decision 2026-12-19), was port 0 only. """
    def run_cmd(self, fnc, args=''):
        c, _sent = make_cli('NODE')
        mod = c._my_heard_cmds
        mod._popt_handler = MagicMock()
        mod._popt_handler.get_all_port_ids.return_value = [0, 1, 2]
        mod._mh = MagicMock()
        mod._mh.get_sort_mh_entry.return_value = {'MD1AAA': entry('MD1AAA', 0), 'MD1BBB': entry('MD1BBB', 1)}
        mod._user_db = MagicMock()
        mod._user_db.get_entry.return_value = SimpleNamespace(LOC='JO40AA', Distance=12.6, TYP='')
        c.set_parameter([a.encode() for a in args.split()])
        return getattr(mod, fnc)()

    def test_mh_without_parameters_all_ports(self):
        out = self.run_cmd('cmd_mh')
        self.assertIn('MD1AAA', out)
        self.assertIn('MD1BBB', out)

    def test_mh_with_port(self):
        out = self.run_cmd('cmd_mh', '1')
        self.assertNotIn('MD1AAA', out)
        self.assertIn('MD1BBB', out)

    def test_lmh_without_parameters_all_ports_and_distance(self):
        out = self.run_cmd('cmd_mhl')
        self.assertIn('MD1AAA', out)
        self.assertIn('MD1BBB', out)
        self.assertIn('13 km', out)


class TestUnits(unittest.TestCase):
    def test_fmt_distance(self):
        self.assertEqual(fmt_distance(12.6, 'metric'), '13 km')
        self.assertEqual(fmt_distance(12.6, 'imperial'), '8 mi')
        self.assertEqual(fmt_distance(0.85, 'metric'), '850 m')
        for unknown in (0, -1, None, 'x'):
            self.assertEqual(fmt_distance(unknown, 'metric'), '', unknown)

    def test_default_follows_config(self):
        with patch('cfg.popt_config.POPT_CFG.get_unit_cfg', return_value={'unit_system': 'imperial'}):
            self.assertEqual(fmt_distance(16.1), '10 mi')


if __name__ == '__main__':
    unittest.main()
