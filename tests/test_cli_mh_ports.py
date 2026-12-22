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
    PORTS = [0, 1, 2]
    MH = {'MD1AAA': ('MD1AAA', 0), 'MD1BBB': ('MD1BBB', 1)}

    def run_cmd(self, fnc, args=''):
        c, _sent = make_cli('NODE')
        mod = c._my_heard_cmds
        mod._popt_handler = MagicMock()
        mod._popt_handler.get_all_port_ids.return_value = list(self.PORTS)
        mod._mh = MagicMock()
        mod._mh.get_sort_mh_entry.return_value = {k: entry(*v) for k, v in self.MH.items()}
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


class TestMhPortIds(unittest.TestCase):
    """ TNN check 2026-12-22 (M1): a number is a port if it is a port id, not if it is below the number of
        ports. Ports 0, 1, 5: 'MH 5' was 5 entries of all ports, 'MH 2' 'no data'. """
    PORTS = [0, 1, 5]
    MH = {f'MD{n}AAA': (f'MD{n}AAA', port) for n, port in ((1, 0), (2, 1), (3, 5), (4, 5), (5, 0), (6, 1))}
    run_cmd = TestMhAllPorts.run_cmd

    def test_port_5_is_a_port(self):
        for fnc in ('cmd_mh', 'cmd_mhl'):
            out = self.run_cmd(fnc, '5')
            self.assertIn('MD3AAA', out, fnc)
            self.assertIn('MD4AAA', out, fnc)
            for call in ('MD1AAA', 'MD2AAA', 'MD5AAA', 'MD6AAA'):
                self.assertNotIn(call, out, (fnc, call))

    def test_2_is_a_count(self):
        out = self.run_cmd('cmd_mh', '2')
        self.assertEqual(sum(f'MD{n}AAA' in out for n in range(1, 7)), 2)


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
