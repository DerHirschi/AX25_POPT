"""DEV-TNC T7: KISS mode of the TNC2 emulator (ESC @K, C0 FF C0, SMACK, bridge and virtual mode)."""
import socket
import time
import unittest
from unittest.mock import MagicMock

import cli  # noqa: F401  import order (circular imports in PoPT)
from ax25.ax25_l2.ax25Kiss import crc16_smack, Kiss
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.tnc_emu.kissmode import KissHandler, RawFeed
from cfg.default_config import getNew_port_cfg
from cfg.popt_config import POPT_CFG
from tests.test_tnc_emu_port import setup_port_cfg, make_handler, PORT_ID, RADIO

POPT_CALL = 'MD1POP'


def raw_frame(frm='MD5ABC', to='MD2XYZ', payload=b'hi\xc0\xdb'):
    frame = AX25Frame(dict(from_call_str=frm, to_call_str=to, via_calls=[]))
    frame.ctl_byte.UIcByte()
    frame.pid_byte.text()
    frame.payload = payload
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


def kiss(raw: bytes, cmd: int = 0) -> bytes:
    body = bytes([cmd]) + raw
    return b'\xc0' + body.replace(b'\xdb', b'\xdb\xdd').replace(b'\xc0', b'\xdb\xdc') + b'\xc0'


def smack(raw: bytes) -> bytes:
    block = b'\x80' + raw
    block += crc16_smack(block).to_bytes(2, 'little')
    return b'\xc0' + block.replace(b'\xdb', b'\xdb\xdd').replace(b'\xc0', b'\xdb\xdc') + b'\xc0'


def mon_conf(raw: bytes, port=RADIO, tx=False):
    return dict(port=port, tx=tx, ax25_raw=raw)


class TestKissHandler(unittest.TestCase):
    def setUp(self):
        self.frames, self.params, self.exits = [], [], []
        self.h = KissHandler(self.frames.append, lambda n, v: self.params.append((n, v)),
                             lambda: self.exits.append(1))

    def test_data_frame_split_over_reads(self):
        data = b'\xc0\xc0' + kiss(raw_frame())
        for i in range(0, len(data), 5):
            self.h.feed(data[i:i + 5])
        self.assertEqual(self.frames, [raw_frame()])
        self.assertFalse(self.h.smack)

    def test_params_and_exit(self):
        self.h.feed(b'\xc0\x01\x28\xc0\xc0\x02\x3f\xc0\xc0\x05\x01\xc0\xc0\x04\x02\xc0')
        self.assertEqual(self.params, [('T', 40), ('P', 63), ('@D', 1), ('TAIL', 2)])
        self.h.feed(b'\xc0\xff\xc0' + kiss(raw_frame()))
        self.assertEqual(self.exits, [1])
        self.assertEqual(self.frames, [])           # bytes after the exit belong to the next mode

    def test_text_and_garbage_ignored(self):
        self.h.feed(b'hello\r\xc0\x00abc\xc0')
        self.assertEqual(self.frames, [])

    def test_smack_switches_answer(self):
        self.assertEqual(self.h.encode(raw_frame()), kiss(raw_frame()))
        self.h.feed(smack(raw_frame()))
        self.assertEqual(self.frames, [raw_frame()])
        self.assertTrue(self.h.smack)
        self.assertEqual(self.h.encode(raw_frame()), smack(raw_frame()))
        # bad CRC: dropped
        bad = bytearray(smack(raw_frame()))
        bad[-2] ^= 0x01
        self.h.feed(bytes(bad))
        self.assertEqual(len(self.frames), 1)
        self.h.reset()
        self.assertFalse(self.h.smack)

    def test_encode_decodes_with_popt_codec(self):
        codec = Kiss(dict(parm_kiss_init_cmd=[], parm_kiss_end_cmd=[]))
        self.assertEqual(codec.decode_tnc_multi_ch(self.h.encode(raw_frame()))[0], raw_frame())


class TestRawFeed(unittest.TestCase):
    def test_filter(self):
        feed = RawFeed(RADIO, maxlen=2)
        feed.on_frame(mon_conf(b'a' * 20))
        self.assertEqual(feed.take_all(), [])           # not enabled
        feed.enabled = True
        feed.on_frame(mon_conf(b'b' * 20, port=RADIO + 1))
        feed.on_frame(mon_conf(b'c' * 20, tx=True))
        feed.on_frame({'port': 'x'})                    # never raises
        for x in b'def':
            feed.on_frame(mon_conf(bytes([x]) * 20))
        self.assertEqual(feed.take_all(), [b'e' * 20, b'f' * 20])


class FakeRadio:
    def __init__(self):
        self.sent = []

    def send_app_frame(self, frame):
        self.sent.append(bytes(frame.data_bytes))
        return True


class PortCase(unittest.TestCase):
    KISS_MODE = 'bridge'

    def setUp(self):
        from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
        radio_cfg = getNew_port_cfg()
        radio_cfg.update(parm_PortNr=RADIO, parm_PortTyp='KISSTCP', parm_StationCalls=[POPT_CALL])
        self._old_radio_cfg = POPT_CFG.get_port_CFG_fm_id(RADIO)
        POPT_CFG.set_port_CFG_fm_id(RADIO, radio_cfg)
        setup_port_cfg({'start_mode': 'terminal', 'kiss_mode': self.KISS_MODE})
        self.radio = FakeRadio()
        handler = make_handler()
        handler.port_manager.ax25_ports = {RADIO: self.radio}
        self.port = TNC2EMUPort(PORT_ID, handler)
        self.assertTrue(self.port.device_is_running)
        self.sock = socket.create_connection(self.port.transport.local_address, timeout=2)
        self.sock.settimeout(0.02)
        self.loop(lambda: self.port.transport.connected)
        self.got = b''
        self.recv_until(b'\r\n')                    # sign-on
        self.sock.sendall(b'\x1b@K\r')
        self.loop(lambda: self.port.session.mode == 'kiss')
        self.got = b''

    def tearDown(self):
        self.sock.close()
        self.port.close_device()
        if self._old_radio_cfg:
            POPT_CFG.set_port_CFG_fm_id(RADIO, self._old_radio_cfg)
        else:
            POPT_CFG.del_port_CFG_fm_id(RADIO)

    def loop(self, cond, limit=2.0):
        end = time.monotonic() + limit
        while time.monotonic() < end and not cond():
            self.port._rx()

    def recv_until(self, wanted: bytes, limit=2.0):
        end = time.monotonic() + limit
        while wanted not in self.got and time.monotonic() < end:
            self.port._rx()
            try:
                self.got += self.sock.recv(4096)
            except socket.timeout:
                pass
        return wanted in self.got


class TestBridge(PortCase):
    def test_client_frame_goes_to_radio(self):
        self.sock.sendall(kiss(raw_frame()))
        self.loop(lambda: self.radio.sent)
        self.assertEqual(self.radio.sent, [raw_frame()])

    def test_popt_call_and_x0_dropped(self):
        self.sock.sendall(kiss(raw_frame(frm=POPT_CALL)))
        self.loop(lambda: self.port.bridge_dropped, 1.0)
        self.port.session.state.v['X'] = 0
        self.sock.sendall(kiss(raw_frame()))
        self.loop(lambda: self.port.bridge_dropped >= 2, 1.0)
        self.assertEqual(self.radio.sent, [])
        self.assertEqual(self.port.bridge_dropped, 2)

    def test_radio_frames_go_to_client(self):
        self.loop(lambda: self.port.bridge.enabled)
        self.port._on_monitor_frame(mon_conf(raw_frame(payload=b'rx')))
        self.port._on_monitor_frame(mon_conf(raw_frame(payload=b'own'), tx=True))
        self.assertTrue(self.recv_until(kiss(raw_frame(payload=b'rx'))))
        self.assertNotIn(b'own', self.got)

    def test_param_and_exit(self):
        self.sock.sendall(b'\xc0\x01\x28\xc0')
        self.loop(lambda: self.port.session.state.v['T'] == 40)
        self.assertEqual(self.port.session.state.v['T'], 40)
        self.sock.sendall(b'\xc0\xff\xc0')
        self.assertTrue(self.recv_until(b'PoPT TNC2-Emulator'))
        self.assertEqual(self.port.session.mode, 'terminal')
        self.assertFalse(self.port.bridge.enabled or self.port._kiss_mode())
        self.assertEqual(self.port.session.state.v['T'], 40)     # TF parameters stay


class TestVirtual(PortCase):
    KISS_MODE = 'virtual'

    def test_client_frame_is_port_rx(self):
        self.sock.sendall(kiss(raw_frame()))
        buf = None
        end = time.monotonic() + 2
        while buf is None and time.monotonic() < end:
            buf = self.port._rx()
        self.assertEqual(buf.raw_data, raw_frame())
        self.assertEqual(self.radio.sent, [])

    def test_port_tx_goes_to_client(self):
        frame = AX25Frame()
        frame.decode_ax25frame(raw_frame(payload=b'tx'))
        self.port._tx_device(frame)
        self.assertTrue(self.recv_until(kiss(raw_frame(payload=b'tx'))))


if __name__ == '__main__':
    unittest.main()


class TestSendAppFrame(unittest.TestCase):
    """ T7 shared part: AX25Port.send_app_frame() puts the frame on the UI TX buffer of the radio port """

    def port(self, running=True):
        from ax25.ax25_ports.ax25Port import AX25Port
        from classes.CLbuffers import ListBuffer
        port = AX25Port.__new__(AX25Port)
        port._loop_is_running = running
        port.device_is_running = running
        port._unProto_buf = ListBuffer()
        return port

    def test_queued(self):
        port = self.port()
        frame = AX25Frame()
        frame.decode_ax25frame(raw_frame())
        self.assertTrue(port.send_app_frame(frame))
        self.assertIs(port._unProto_buf.buffer_read, frame)

    def test_refused_when_not_running_or_empty(self):
        frame = AX25Frame()
        frame.decode_ax25frame(raw_frame())
        port = self.port(running=False)
        self.assertFalse(port.send_app_frame(frame))
        self.assertTrue(port._unProto_buf.is_empty)
        self.assertFalse(self.port().send_app_frame(AX25Frame()))
