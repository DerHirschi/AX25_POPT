"""
KOORDINATION>CORE-496 follow-up (CORE-273): the live area with time values is conn_history - a list of dicts
(cfg/default_config.getNew_ConnHistory_struc) with 'time' a datetime and 'duration' a timedelta. cfg.get serves it
in the wire form (cfg_mirror tags), JSON over the net, set_area takes it back with the same types; GCV-13 expect on
an entry's time compares the core's datetime with the client's tag. Inflated live form (x50 of a busy day).
Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (test convention: import cli first)
import datetime
import json
import unittest

from cfg_tmpdir import TmpDataDirMixin

from cfg import cfg_mirror as M
from cfg.default_config import getNew_ConnHistory_struc
from core.ui_port import wire
from core.ui_port.plain import plain

RESULT_MAX_DEFAULT = 16 * 1024 * 1024      # web.gui.result_max default (help fern_gui)
T0 = datetime.datetime(2026, 12, 30, 7, 55, 19, 250000)


def entries(n: int) -> list:
    return [getNew_ConnHistory_struc(ch_id=i % 10 + 1, port_id=i % 4, from_call=f'MD{i % 9 + 1}AB{chr(65 + i % 26)}',
                                     own_call='MD9OWN-1', via=['MD8DIG'] if i % 3 else [], locator='JO40AA',
                                     distance=i % 300, typ='USER', conn_incoming=bool(i % 2),
                                     time=T0 + datetime.timedelta(minutes=i), disco=bool(i % 2),
                                     inter_connect=False, duration=datetime.timedelta(seconds=17 * i, microseconds=i),
                                     tx_bytes_n=i, rx_bytes_n=2 * i, tx_pack_n=i % 7, rx_pack_n=i % 5,
                                     image_typ='USER-CONN-IN')
            for i in range(n)]


class ConnHistory(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from cfg.popt_config import Main_CFG
        self.cfg = Main_CFG()
        self.cfg.request_save = lambda: True

    def test_get_set_round_trip_same_types(self):
        hist = entries(2000)
        self.cfg.set_conn_hist(hist)
        version, value = self.cfg.get_area('conn_history')
        # the live failure was in plain(): not plain data. A remote login takes a result this size in parts
        # (fern_gui.md 5.3, up to its result_max), each part JSON - one wire message is at most 256 KiB
        text = json.dumps(plain(value))
        back = json.loads(text)
        self.cfg.set_area('conn_history', back, version)
        got = self.cfg.get_conn_hist()
        self.assertEqual(got, hist)
        self.assertIs(type(got[5]['time']), datetime.datetime)
        self.assertIs(type(got[5]['duration']), datetime.timedelta)
        self.assertIs(type(got[5]['via']), list)
        size = len(text.encode('utf-8'))
        self.assertLess(size / len(hist), 600, f'{size / len(hist):.0f} bytes per entry on the wire')
        self.assertLess(size, RESULT_MAX_DEFAULT)
        self.assertGreater(size, wire.MAX_TEXT_BYTES)          # more than one message: the parts are needed

    def test_counter_check_without_wire_form(self):
        with self.assertRaises(TypeError):
            plain(entries(1))

    def test_expect_on_an_entrys_time(self):
        from core.ui_port.cfg_port import Conflict, check_expect
        hist = entries(3)
        current = {str(i): e for i, e in enumerate(hist)}
        sent = plain(M.to_wire(current))
        check_expect(current, {'1.time': sent['1']['time'], '1.duration': 5},
                     {'1.time': sent['1']['time'], '1.duration': sent['1']['duration']})
        with self.assertRaises(Conflict):
            check_expect(current, {'1.time': sent['2']['time']}, {'1.time': sent['2']['time']})
        with self.assertRaises(Conflict):
            check_expect(current, {'1.duration': 0}, {'1.duration': sent['2']['duration']})


if __name__ == '__main__':
    unittest.main()
