"""
B24 (audit group B, R82): the MH data name the port group a station was heard on. mh.list rows carry
group None or {name, primary}; LMH at the prompt shows a column Group only when a grouped port was heard.
Invented calls MD<n>xxx.
"""
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import cli  # noqa: F401
from cli_fake import make_cli
from log_assert import assert_no_logs

from ax25.ax25_ports.port_group import PortGroup, group_of_ports
from ax25.ax25_util import mh_ui_port
from ax25.ax25_util.ax25MHList import MyHeard


def ports():
    group = PortGroup(dict(name='GRP2M', primary=1, members=[1, 2]))
    return {0: SimpleNamespace(port_group=None), 1: SimpleNamespace(port_group=group),
            2: SimpleNamespace(port_group=group), 3: SimpleNamespace()}


class TestGroupOfPorts(unittest.TestCase):
    def test_members(self):
        self.assertEqual(group_of_ports(ports()), {1: {'name': 'GRP2M', 'primary': 1},
                                                   2: {'name': 'GRP2M', 'primary': 1}})

    def test_no_ports(self):
        for value in (None, {}, MagicMock()):
            self.assertEqual(group_of_ports(value), {})

    def test_port_left_the_group(self):
        """ a port still pointing at a group it is no member of any more: no group """
        p = ports()
        p[0] = SimpleNamespace(port_group=p[1].port_group)
        self.assertNotIn(0, group_of_ports(p))


class TestMhListRow(unittest.TestCase):
    def _row(self, port_id):
        ent = MyHeard()
        ent.own_call, ent.port_id, ent.port = 'MD2XYZ', port_id, str(port_id)
        core = SimpleNamespace(get_userDB=lambda: None, get_aprs_ais=lambda: None,
                               port_manager=SimpleNamespace(ax25_ports=ports()))
        mh = SimpleNamespace(proto_label=lambda e: '', is_dx_alarm_f_call=lambda c: False)
        with assert_no_logs(self):
            return mh_ui_port.row(core, mh, ent, fresh=True, live={})

    def test_grouped(self):
        self.assertEqual(self._row(2)['group'], {'name': 'GRP2M', 'primary': 1})

    def test_not_grouped(self):
        self.assertIsNone(self._row(0)['group'])


class TestLmh(unittest.TestCase):
    def _out(self, port_ids):
        mh = {f'MD{i + 1}ABC': SimpleNamespace(own_call=f'MD{i + 1}ABC', port_id=p, route=[], last_seen=datetime.now(),
                                               pac_n=1) for i, p in enumerate(port_ids)}
        c, _ = make_cli('NODE')
        mod = c._my_heard_cmds
        mod._popt_handler = MagicMock()
        mod._popt_handler.port_manager.ax25_ports = ports()
        mod._mh = MagicMock()
        mod._mh.get_sort_mh_entry.return_value = mh
        mod._user_db = MagicMock()
        mod._user_db.get_entry.return_value = None
        return mod._get_mh_long_out_cli(max_ent=20)

    def test_group_column(self):
        out = self._out([0, 2])
        self.assertIn('Group', out)
        self.assertIn('GRP2M', out)

    def test_no_group_no_column(self):
        self.assertNotIn('Group', self._out([0, 0]))


if __name__ == '__main__':
    unittest.main()
