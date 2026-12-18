"""Monitor: NET/ROM frames PoPT sends itself are decoded like received ones (TX was <BIN>)."""
import unittest

import cli  # noqa: F401  (import order: cfg.popt_config <-> core.routing)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_netrom import codec
from ax25.ax25_util.ax25monitor import monitor_frame_inp

MON = dict(port_name='AXIP', distance=False, aprs_dec=False, nr_dec=True, hex_out=False, decoding='Auto')


def tx_frame(payload: bytes, ui: bool = False, to_call: str = 'TEST01') -> dict:
    frame = AX25Frame(dict(from_call_str='MD1TES', to_call_str=to_call, via_calls=[], axip_add=('', 0)))
    if ui:
        frame.ctl_byte.UIcByte()
    else:
        frame.ctl_byte.IcByte()
    frame.pid_byte.pac_types[0xCF]()
    frame.payload = payload
    frame.encode_ax25frame()
    conf = frame.get_frame_conf()
    conf['tx'] = True
    return conf


class TestMonitorNetromTx(unittest.TestCase):
    def test_l4_info_tx_is_decoded(self):
        text = (b'Hallo \xe4\xf6\xfc ' * 30)[:236]           # 8-bit text: was UnicodeDecodeError
        payload = codec.encode_info('MD1TES', 'TEST03', 16, 0x01, 0xE6, 3, 4, text)
        conf = tx_frame(payload)
        self.assertTrue(conf['netrom_cfg'])
        out = monitor_frame_inp(conf, MON)
        self.assertNotIn('<BIN>', out)
        self.assertNotIn('UnicodeDecodeError', out)
        self.assertIn('MD1TES', out.split('\n', 2)[2])
        self.assertIn('TEST03', out)

    def test_rif_tx_is_decoded(self):
        rips = [dict(call=f'NOD{i:03d}', hop_count=2, transport_time=100 + i, alias=f'AL{i}') for i in range(20)]
        conf = tx_frame(codec.encode_RIF(rips))
        out = monitor_frame_inp(conf, MON)
        self.assertNotIn('<BIN>', out)
        self.assertIn('NOD019', out)

    def test_undecodable_tx_still_encodes(self):
        conf = tx_frame(b'\x00\x01garbage')                    # < 20 bytes, not a RIF
        self.assertEqual(conf['netrom_cfg'], {})
        self.assertIn('<BIN>', monitor_frame_inp(conf, MON))

    def test_non_netrom_pid_untouched(self):
        frame = AX25Frame(dict(from_call_str='MD1TES', to_call_str='TEST01', via_calls=[], axip_add=('', 0)))
        frame.ctl_byte.IcByte()
        frame.pid_byte.text()
        frame.payload = b'\xff' * 30
        frame.encode_ax25frame()
        self.assertEqual(frame.get_frame_conf()['netrom_cfg'], {})


class TestRoutingMonitorNrr(unittest.TestCase):
    def test_nrr_is_readable(self):
        from core.routing.frame_text import describe
        head = bytes([0x00, 0x01, 0x12, 0x34, 0x00])
        entries = [(codec.encode_ax25call('MD1TES'), 2), (codec.encode_ax25call('DB0OST'), 0x80 | 3)]
        frame = codec.encode_nrr('DB0OST', 'MD1TES', 25, head, entries)
        text = describe('RX', frame)
        self.assertIn('NRR uid=4660', text)
        self.assertIn('MD1TES DB0OST*', text)


if __name__ == '__main__':
    unittest.main()
