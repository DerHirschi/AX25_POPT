"""DEV-TNC T5: TF monitor headers of the TNC2 emulator from real PoPT frames."""
import threading
import unittest

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.tnc_emu.hostmode import HostReader, build_block
from ax25.ax25_ports.tnc_emu.monitor import MonitorFeed, tf_header, frame_info, frame_kind, frame_calls
from ax25.ax25_ports.tnc_emu.session import TncSession, MODE_HOST
from tests.tnc_emu_fake import FakeAdapter, FIXED_TS


def conf(flag, frm='MD1ABC', to='MD2XYZ', via=(), cmd=True, pf=False, nr=0, ns=0, payload=b'',
         port=1, repeated=()):
    frame = AX25Frame(dict(from_call_str=frm, to_call_str=to, via_calls=list(via)))
    getattr(frame.ctl_byte, f'{flag}cByte')()
    frame.ctl_byte.cmd, frame.ctl_byte.pf, frame.ctl_byte.nr, frame.ctl_byte.ns = cmd, pf, nr, ns
    if flag in ('I', 'UI'):
        frame.pid_byte.text()
        frame.payload = payload
    frame.encode_ax25frame()
    raw = bytearray(frame.data_bytes)
    for i in repeated:                  # set the H bit of digi i (address field 2 + i)
        raw[14 + 7 * i + 6] |= 0x80
    rx = AX25Frame()
    rx.decode_ax25frame(bytes(raw))
    out = rx.get_frame_conf()
    out['port'] = port
    out['tx'] = False
    return out


class TestHeader(unittest.TestCase):
    def test_i_frame(self):
        c = conf('I', via=['MD3DIG'], nr=2, ns=1, payload=b'hello\r', repeated=[0])
        self.assertEqual(tf_header(c), 'fm MD1ABC to MD2XYZ via MD3DIG* ctl I21^ pid F0')
        self.assertEqual(frame_info(c), b'hello\r')
        self.assertEqual(frame_kind(c), 'I')
        self.assertEqual(frame_calls(c), ['MD1ABC', 'MD2XYZ', 'MD3DIG'])

    def test_star_only_after_last_repeated(self):
        c = conf('UI', via=['MD3DIG', 'MD4DIG', 'MD5DIG'], payload=b'x', repeated=[0, 1])
        self.assertIn(' via MD3DIG MD4DIG* MD5DIG ctl UI^ pid F0', tf_header(c))

    def test_signs(self):
        self.assertTrue(tf_header(conf('SABM', pf=True)).endswith('ctl SABM+'))
        self.assertTrue(tf_header(conf('UA', cmd=False, pf=True)).endswith('ctl UA-'))
        self.assertTrue(tf_header(conf('RR', cmd=False, nr=5)).endswith('ctl RR5v'))
        self.assertTrue(tf_header(conf('RR', cmd=True, nr=3)).endswith('ctl RR3^'))
        self.assertTrue(tf_header(conf('DISC', pf=True)).endswith('ctl DISC+'))
        self.assertTrue(tf_header(conf('DM', cmd=False, pf=True)).endswith('ctl DM-'))

    def test_version_1_sign(self):
        c = conf('RR', nr=1, pf=True)
        raw = bytearray(c['ax25_raw'])
        raw[6] |= 0x80
        raw[13] |= 0x80                 # both C bits equal: AX.25 version 1
        c['ax25_raw'] = bytes(raw)
        self.assertTrue(tf_header(c).endswith('ctl RR1!'))
        c['ctl_pf'] = False
        self.assertTrue(tf_header(c).endswith('ctl RR1'))

    def test_no_info_for_s_frames(self):
        c = conf('RNR', cmd=False, nr=4)
        self.assertIsNone(frame_info(c))
        self.assertEqual(frame_kind(c), 'S')
        self.assertNotIn('pid', tf_header(c))

    def test_dama_and_unknown(self):
        c = conf('UI', payload=b'x')
        c['dama'] = True
        self.assertTrue(tf_header(c).endswith('pid F0 [DAMA]'))
        c = conf('UA', cmd=False)
        c['ctl_flag'], c['ctl_hex'] = 'XID', '0xaf'
        self.assertTrue(tf_header(c).endswith('ctl ?AFv'))


class TestEax(unittest.TestCase):
    def test_sabme_named(self):
        """ [PoPT] EAX.25 connect request: 'SABME' instead of TF's ?7F (KOORDINATION>TNC-9 test run) """
        self.assertTrue(tf_header(conf('SABME', pf=True)).endswith('ctl SABME+'))


class TestFeed(unittest.TestCase):
    def setUp(self):
        self.s = TncSession(FakeAdapter(), {'channels': 2, 'start_mode': MODE_HOST}, clock=lambda: FIXED_TS)
        self.s.client_connected(True)
        self.feed = MonitorFeed(radio_port=1)
        self.reader = HostReader()

    def cmd(self, text):
        self.s.feed(build_block(0, True, text.encode()))
        return self.reader.feed(self.s.take_output())

    def test_only_radio_port_and_only_with_m(self):
        self.feed.process(self.s)               # M = N: feed switched off
        self.feed.on_frame(conf('UI', payload=b'x'))
        self.assertEqual(len(self.feed._frames), 0)
        self.cmd('M IUS')
        self.feed.process(self.s)
        self.feed.on_frame(conf('UI', payload=b'beacon'))
        self.feed.on_frame(conf('UI', payload=b'other', port=2))
        self.feed.process(self.s)
        self.assertEqual(self.cmd('G'), [(0, 5, b'fm MD1ABC to MD2XYZ ctl UI^ pid F0')])
        self.assertEqual(self.cmd('G'), [(0, 6, b'beacon')])
        self.assertEqual(self.cmd('G'), [(0, 0, b'')])

    def test_bad_frame_does_not_escape(self):
        self.cmd('M IUS')
        self.feed.process(self.s)
        self.feed.on_frame({'port': 'x'})        # broken dict: logged only
        self.feed.on_frame({'port': 1})          # missing keys: shown as well as possible
        self.feed.process(self.s)

    def test_queue_bounded_and_thread_safe(self):
        self.cmd('M U')
        self.feed.process(self.s)
        frame = conf('UI', payload=b'x')
        threads = [threading.Thread(target=lambda: [self.feed.on_frame(frame) for _ in range(400)])
                   for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(self.feed._frames), 512)


if __name__ == '__main__':
    unittest.main()
