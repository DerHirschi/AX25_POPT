"""
PRIO 38 D4 (DEV-AX25/berichte/BERICHT_DIGI_L2.md S4-S6): digi values settable, defaults as before.
- digi wait after RX: parm_TXD x parm_digi_TXD_factor (port key, default 4 = before), clamped to PORT_LIMITS.
- max_n2: the TX side compares like the RX side (>=; before: >).
- RNR threshold in frames (decision KOORDINATION-31): more than rnr_frames_factor x MaxFrame frames waiting
  (default 2); factor 0 = the old byte limit max_buff (default 10).
Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3.ax25Digi import AX25DigiConnection
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.port_limits import PORT_LIMITS
from cfg.default_config import getNew_port_cfg
from cfg.schema import ax25 as schema_ax25


class TestDigiWait(unittest.TestCase):
    def test_default_as_before(self):
        self.assertEqual(port_mod.digi_txd_ms(getNew_port_cfg()), 400 * 4)
        self.assertEqual(port_mod.digi_txd_ms({'parm_TXD': 250}), 250 * 4)     # old configs without the key

    def test_factor_and_limits(self):
        self.assertEqual(port_mod.digi_txd_ms({'parm_TXD': 400, 'parm_digi_TXD_factor': 0}), 0)
        self.assertEqual(port_mod.digi_txd_ms({'parm_TXD': 400, 'parm_digi_TXD_factor': 1}), 400)
        self.assertEqual(port_mod.digi_txd_ms({'parm_TXD': 100, 'parm_digi_TXD_factor': 99}), 100 * 20)
        self.assertEqual(port_mod.digi_txd_ms({'parm_TXD': 100, 'parm_digi_TXD_factor': -3}), 0)
        self.assertEqual(port_mod.digi_txd_ms({'parm_TXD': 100, 'parm_digi_TXD_factor': 'x'}), 400)
        self.assertEqual(port_mod.digi_txd_ms({'parm_TXD': None}), 400 * 4)

    def test_schema_entry(self):
        entry = [e for e in schema_ax25.ENTRIES if e['path'].endswith('.parm_digi_TXD_factor')]
        self.assertEqual(len(entry), 1)
        self.assertEqual(tuple(entry[0]['range']), PORT_LIMITS['parm_digi_TXD_factor'])
        self.assertTrue(entry[0]['restart'])


class TestRnrN2(unittest.TestCase):
    def _digi(self, rx_n2, tx_n2, max_n2=4, **cfg):
        rx_port = SimpleNamespace(popt_handler=object(), delete_digi_conn=mock.Mock())
        conf = dict(ax25_conf={'uid': 'MD1AAA:MD3CCC:MD2DIG'}, digi_call='MD2DIG', rx_port=rx_port,
                    max_n2=max_n2, max_buff=0)
        conf.update(cfg)
        digi = AX25DigiConnection(conf)
        digi._rx_conn = SimpleNamespace(n2=rx_n2, get_tx_buff_len=0, parm_PacLen=100, parm_MaxFrame=3)
        digi._tx_conn = SimpleNamespace(n2=tx_n2, get_tx_buff_len=0, parm_PacLen=100, parm_MaxFrame=3)
        return digi

    def test_same_compare_both_sides(self):
        digi = self._digi(rx_n2=4, tx_n2=4)
        self.assertTrue(digi._check_buffer_limit_RxConn())
        self.assertTrue(digi._check_buffer_limit_TxConn())         # before: False (n2 > max_n2)
        digi = self._digi(rx_n2=3, tx_n2=3)
        self.assertFalse(digi._check_buffer_limit_RxConn())
        self.assertFalse(digi._check_buffer_limit_TxConn())

    def test_frames_default_two_times_maxframe(self):
        digi = self._digi(rx_n2=0, tx_n2=0, max_n2=0)
        digi._tx_conn.get_tx_buff_len = 600                         # 6 frames of 100 bytes = 2 x MaxFrame 3
        self.assertFalse(digi._check_buffer_limit_TxConn())
        digi._tx_conn.get_tx_buff_len = 601                         # 7 frames
        self.assertTrue(digi._check_buffer_limit_TxConn())
        digi._rx_conn.parm_MaxFrame = 7                             # the side the data waits on counts
        digi._rx_conn.get_tx_buff_len = 1400
        self.assertFalse(digi._check_buffer_limit_RxConn())
        digi = self._digi(rx_n2=0, tx_n2=0, max_n2=0, rnr_frames_factor=1)
        digi._tx_conn.get_tx_buff_len = 301
        self.assertTrue(digi._check_buffer_limit_TxConn())
        digi = self._digi(rx_n2=0, tx_n2=0, max_n2=0, rnr_frames_factor='x')     # broken value: default
        self.assertEqual(digi._conf_rnr_factor, 2)

    def test_factor_0_old_byte_limit(self):
        digi = self._digi(rx_n2=0, tx_n2=0, max_n2=0, rnr_frames_factor=0)
        digi._conf_max_buff = 10
        digi._tx_conn.get_tx_buff_len = 11                          # bytes in the raw TX buffer
        self.assertTrue(digi._check_buffer_limit_TxConn())
        digi._tx_conn.get_tx_buff_len = 10
        self.assertFalse(digi._check_buffer_limit_TxConn())
        digi._conf_max_buff = 0                                     # factor 0, max_buff 0: no limit
        digi._tx_conn.get_tx_buff_len = 100000
        self.assertFalse(digi._check_buffer_limit_TxConn())

    def test_defaults_in_new_config(self):
        from cfg.default_config import getNew_digi_cfg
        cfg = getNew_digi_cfg()
        self.assertEqual((cfg['rnr_frames_factor'], cfg['max_buff'], cfg['digi_dm_on_fail']), (2, 10, True))


if __name__ == '__main__':
    unittest.main()
