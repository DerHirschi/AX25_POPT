"""
B26 follow-up (KOORDINATION, R82): an old digi config without max_n2 / last_rx_fail_sec runs with the factory
values of getNew_digi_cfg (4 / 60 s), no longer with the older literals 5 / 20 s.
"""
import cli  # noqa: F401  (import order of the PoPT modules)
import unittest

from cfg.default_config import getNew_digi_cfg
from ax25.ax25_l3.ax25Digi import AX25DigiConnection


class TestFallback(unittest.TestCase):
    def _conn(self, conf):
        obj = AX25DigiConnection.__new__(AX25DigiConnection)
        try:
            AX25DigiConnection.__init__(obj, conf)
        except Exception:       # noqa: BLE001  the rest of __init__ needs a port; the two values are read first
            pass
        return obj

    def test_old_config_gets_factory_values(self):
        conn = self._conn({})
        self.assertEqual(conn._conf_max_n2, 4)
        self.assertEqual(conn._conf_last_rx_fail, 60)
        self.assertEqual((conn._conf_max_n2, conn._conf_last_rx_fail),
                         (getNew_digi_cfg()['max_n2'], getNew_digi_cfg()['last_rx_fail_sec']))

    def test_stored_values_win(self):
        conn = self._conn(dict(max_n2=7, last_rx_fail_sec=30))
        self.assertEqual((conn._conf_max_n2, conn._conf_last_rx_fail), (7, 30))


if __name__ == '__main__':
    unittest.main()
