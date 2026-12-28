"""
Testwache PRIO 151: the twin repair of the channel table (core/connection_manager.repair_channel_twins) moves the
connection found SECOND in the scan (AX.25 ports in port order, then the L4 sessions) - not the newer one. An
established QSO can so be moved to another channel while the newcomer takes its number: the QSO window of that
channel (one QSO ring per channel number, core/ui_port/streams.py) goes on with the other station's lines - what
the user describes as "data of other channels land on the chosen channel". Expected: the connection that sat on the
channel first keeps it (time_start), whatever its port or kind. Fakes of test_core_ch0_twins_r48; calls MD<n>xxx.
"""
import unittest
from datetime import datetime, timedelta

import cli  # noqa: F401
from test_core_ch0_twins_r48 import _Conn, _manager

T0 = datetime(2026, 12, 28, 8, 0)


def conn(ch, minutes, call):
    c = _Conn(ch)
    c.time_start = T0 + timedelta(minutes=minutes)
    c.to_call_str = call
    return c


class TwinKeepsTheOlder(unittest.TestCase):
    def repair(self, cm):
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(cm.repair_channel_twins(), 1)

    def test_older_on_a_later_port(self):
        """ QSO with MD2AAA on port 2 since 08:00, a new link on port 1 at 08:30 got channel 3 too """
        old, new = conn(3, 0, 'MD2AAA'), conn(3, 30, 'MD3BBB')
        cm, _p = _manager({1: {'new': new}, 2: {'old': old}})
        self.repair(cm)
        self.assertEqual((old.ch_index, new.ch_index != 3), (3, True),
                         f'the established QSO was moved to channel {old.ch_index}')

    def test_older_l4_session(self):
        """ an L4 session since 08:00 and a new AX.25 link at 08:30 on channel 3 """
        old, new = conn(3, 0, 'MD2AAA'), conn(3, 30, 'MD3BBB')
        cm, _p = _manager({1: {'new': new}}, l4={'L4-1': old})
        self.repair(cm)
        self.assertEqual(old.ch_index, 3, f'the established L4 session was moved to channel {old.ch_index}')

    def test_counter_check_older_first_in_the_scan(self):
        """ the order the repair happens to get right today: the older one is scanned first """
        old, new = conn(3, 0, 'MD2AAA'), conn(3, 30, 'MD3BBB')
        cm, _p = _manager({1: {'old': old}, 2: {'new': new}})
        self.repair(cm)
        self.assertEqual(old.ch_index, 3)
        self.assertNotEqual(new.ch_index, 3)


if __name__ == '__main__':
    unittest.main()
