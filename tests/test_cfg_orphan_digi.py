import cli  # noqa: F401  (import order: avoids circular imports)
"""
CONFIG-15 (field bug): digi_cfg entries of deleted stations stayed for ever and the port still
digipeated for those calls. Now: cleaned when the config is loaded; deleting a station saves at once.

Callsigns are made up (MD<n>xxx); the port is a stand-in, no device.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.default_config import getNew_digi_cfg, getNew_station_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

OLD, KEEP = 'MD9OLD', 'MD1ABC'


def enabled_simple_digi():
    cfg = getNew_digi_cfg()
    cfg.update(digi_enabled=True, managed_digi=False)
    return cfg


def make_station(cfg, call):
    stat = getNew_station_cfg()
    stat['stat_parm_Call'] = call
    assert cfg.set_stat_CFG_fm_conf(stat)      # writes data/userdata/<call>/stat<call>.popt


class FakeFrame:
    """ A UI frame from MD2XYZ to CQ via <call> (not yet digipeated). """
    def __init__(self, call):
        self.via_calls = [SimpleNamespace(call=call, call_str=call, ssid=0)]
        self.from_call = SimpleNamespace(call='MD2XYZ', call_str='MD2XYZ')
        self.ctl_byte = SimpleNamespace(flag='UI')
        self._conf = dict(uid='MD2XYZ:CQ:' + call, via_calls_str_c_bit=[(call, False)])

    def get_frame_conf(self):
        return dict(self._conf)

    @staticmethod
    def digi_check_and_encode(call, h_bit_enc=True):
        return True


def port_digipeats(cfg, call) -> bool:
    """ Runs the real AX25Port digi entry point on a stand-in port; True = the frame was digipeated. """
    from ax25.ax25_ports import ax25Port
    port = SimpleNamespace(_digi_connections={}, connections={}, _block_incoming_conn=0, port_id=0,
                           _logTag='test', buffered=[])
    port._cleanup_digi_conn = lambda: None
    port.add_frame_to_digiBuff = port.buffered.append
    port._rx_managed_digi = lambda frame: ax25Port.AX25Port._rx_managed_digi(port, frame)
    with patch.object(ax25Port, 'POPT_CFG', cfg):
        handled = ax25Port.AX25Port._rx_digi_handler(port, FakeFrame(call))
    return bool(handled and port.buffered)


class OrphanDigiTest(TmpDataDirMixin, unittest.TestCase):
    def _cfg_with_orphan(self):
        cfg = Main_CFG()
        make_station(cfg, KEEP)
        cfg.set_digi_CFG({KEEP: enabled_simple_digi(), OLD: enabled_simple_digi()})
        cfg.save_MAIN_CFG_to_file()             # MD9OLD has a digi entry but no station folder
        return cfg

    def test_orphan_digipeats_before_the_fix(self):
        cfg = self._cfg_with_orphan()
        self.assertTrue(port_digipeats(cfg, OLD))       # the field bug, in memory
        self.assertTrue(port_digipeats(cfg, KEEP))

    def test_cleaned_on_load(self):
        self._cfg_with_orphan()
        with self.assertLogs('PoPT', level='INFO') as logs:
            cfg = Main_CFG()
        self.assertEqual(sorted(cfg.get_digi_CFG()), [KEEP])
        self.assertTrue(any('removed digi config of deleted station ' + OLD in line for line in logs.output))
        self.assertFalse(port_digipeats(cfg, OLD))
        self.assertTrue(port_digipeats(cfg, KEEP))

    def test_delete_station_saves_at_once(self):
        cfg = self._cfg_with_orphan()
        self.assertTrue(cfg.del_stat_CFG_fm_call(KEEP))
        self.assertFalse(os.path.isdir(os.path.join('data', 'userdata', KEEP)))
        on_disk = Main_CFG()                    # what a crash right after deleting would leave
        self.assertNotIn(KEEP, on_disk.get_digi_CFG())


if __name__ == '__main__':
    unittest.main()
