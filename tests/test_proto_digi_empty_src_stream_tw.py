"""
CORE-114 MUSS (KOORDINATION 26.12., finding f4782dca2): a dense stream of foreign frames with an EMPTY sender,
beyond LOOP_ERROR_MAX, at a port with the digi on: the port stays open (the loop runs every round, no loop
error), monitor and MH still get every frame, nothing is repeated.
Independent test of DEV-Testwache: the real port loop (AX25Port._port_loop) with LOOP_ERROR_WINDOW_S = 0 (so
LOOP_ERROR_MAX errors in a row would close it at once); its RX step is the order of _process_rx_buf - decode,
monitor, MH, then the digi - with the real UI digi (AX25DigiConnection._UI_digi). Calls made up.
skipUnless the fix is in (an empty sender no longer raises out of the digi); POPT_FUNK_TW_DIGI_STREAM=1 runs it
anyway (counter-check on the tree before the fix: red).
"""
import cli  # noqa: F401  (import order)
import logging
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3 import ax25Digi
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.ax25Port_Classes import RxBuf
from tests.test_proto_digi_short_src_tw import DIGI, heard

N = port_mod.LOOP_ERROR_MAX + 50


def make_digi(sent):
    d = ax25Digi.AX25DigiConnection.__new__(ax25Digi.AX25DigiConnection)
    port = SimpleNamespace(add_frame_to_digiBuff=lambda f: sent.append(bytes(f.data_bytes)))
    d.__dict__.update(_conf_UI_short_via=False, _digi_call=DIGI, _digi_ssid=0, _tag='T ',
                      _port_handler=SimpleNamespace(port_manager=SimpleNamespace(get_port_by_id=lambda i: port)))
    d._tx_port_id = lambda ui=False: 0
    d._ui_entry = lambda f: DIGI
    d._count = lambda *a, **k: None
    return d


def fixed():
    try:
        logging.disable(logging.CRITICAL)
        make_digi([])._UI_digi(heard(b''))
        return True
    except Exception:            # noqa: BLE001
        return False
    finally:
        logging.disable(logging.NOTSET)


RUN = os.environ.get('POPT_FUNK_TW_DIGI_STREAM') == '1' or fixed()


@unittest.skipUnless(RUN, 'CORE-114 MUSS not built yet: an empty sender still raises out of the digi')
class EmptySenderStream(unittest.TestCase):
    def test_port_stays_open_monitor_and_mh_get_all(self):
        raw = bytes(heard(b'').data_bytes) if False else None
        f0 = heard(b'')
        import ax25.ax25_l2.ax25dec_enc as enc
        # the heard frame's bytes as they came over the air
        src = enc.AX25Frame(dict(from_call_str='MD1AAA', to_call_str='MD3CCC', via_calls=[DIGI]))
        src.ctl_byte.UIcByte()
        src.pid_byte.text()
        src.ctl_byte.cmd = True
        src.payload = b'x'
        src.encode_ax25frame()
        raw = bytearray(src.data_bytes)
        raw[7:13] = bytes(b << 1 for b in b'      ')
        raw = bytes(raw)
        del f0

        port = AX25Port.__new__(AX25Port)
        port.port_id = 1
        port._loop_is_running = True
        port._TXD = 0.0
        monitor, mh, sent, n = [], [], [], {'round': 0}
        digi = make_digi(sent)

        def rx():
            buf = RxBuf()
            buf.raw_data = raw
            return buf

        def process(buf):            # the order of _process_rx_buf: decode, monitor, MH, then L2 (digi)
            fr = enc.AX25Frame()
            fr.decode_ax25frame(bytes(buf.raw_data))
            monitor.append(fr.from_call.call)
            mh.append(fr.from_call.call)
            digi.digi_rx_handle(fr)

        def sleep(_s):
            n['round'] += 1
            if n['round'] >= N:
                port._loop_is_running = False

        port._rx = rx
        port._process_rx_buf = process
        port._task_Port = lambda: None
        port._tx_handler = lambda: False
        with mock.patch.object(port_mod.time, 'sleep', sleep), mock.patch.object(port_mod, 'LOOP_ERROR_WINDOW_S', 0):
            logging.disable(logging.CRITICAL)
            try:
                port._port_loop()
            finally:
                logging.disable(logging.NOTSET)
        self.assertEqual(n['round'], N, f'the port loop ended after {n["round"]} of {N} frames')
        self.assertEqual(getattr(port, 'loop_errors', 0), 0, getattr(port, 'loop_last_error', ''))
        self.assertEqual((len(monitor), len(mh)), (N, N), 'monitor and MH get every frame')
        self.assertEqual(set(monitor), {''})
        self.assertEqual(sent, [], 'an empty sender is not repeated')


if __name__ == '__main__':
    unittest.main()
