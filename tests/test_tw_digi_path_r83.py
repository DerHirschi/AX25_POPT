"""
DEV-Testwache R83, digipeater test (KOORDINATION>TESTWACHE-237, user point 1 and the L2 part of point 7),
against doc/protokolle/digipeater.md sections 1 and 2 (AX.25 2.2 3.12, 6.1):
- the digi acts only when its entry is the first one without H bit, everything in front repeated (1.2);
- it sets the H bit of its entry and nothing else; the L2 digi sends the frame byte for byte as received apart
  from that bit (1.3, 1.4): C bits of destination and source, reserved bits, extension bit, control field,
  PID and information field - also modulo-128 control fields (EAX, 1.6);
- L3 digi in a path of three digis (two foreign plain digis around PoPT): the links come up, data flows both
  ways, every frame has the right H bits on every hop, also with SABME (2.1 to 2.3).
Frames are built byte by byte from the spec (tests/tw_digi_helpers.raw_frame), not with PoPT's encoder.
Bank and simulator only (tests/digi_sim.py). Calls MD<n>xxx.
"""
import unittest

from digi_sim import CALL_A, CALL_C, DIGI, DigiSim
from tw_digi_helpers import (FOREIGN_A, FOREIGN_B, MultiHopSim, ctl_i8, ctl_i128, ctl_rr8, ctl_rr128, ctl_u,
                             raw_frame, set_h, vias_of)
from portgroup_sim import decode

ME = f'{DIGI}-1'


def _inject(sim, raw, seconds=10):
    port = sim.ports[sim.mh_port]
    sent = []
    for p in sim.ports.values():
        p.tx_out = lambda fr, ch=0: sent.append(bytes(fr.data_bytes))
    port.rx_handler(decode(raw))
    sim.run_for(seconds)
    return sent


# frames the L2 digi passes: (name, control, pid, info, command)
L2_FRAMES = [
    ('UI', ctl_u('UI', pf=False), 0xF0, b'hello', True),
    ('SABM', ctl_u('SABM'), None, b'', True),
    ('SABME', ctl_u('SABME'), None, b'', True),
    ('UA', ctl_u('UA'), None, b'', False),
    ('DM', ctl_u('DM'), None, b'', False),
    ('DISC', ctl_u('DISC'), None, b'', True),
    ('I', ctl_i8(3, 5, p=True), 0xF0, b'data 123', True),
    ('RR', ctl_rr8(4, pf=True), None, b'', False),
]

# modulo-128 frames after a SABME (AX.25 2.2 4.3.1 fig. 4.2b): two control octets
EAX_FRAMES = [
    ('I128', ctl_i128(77, 100, p=True), 0xF0, b'eax data', True),
    ('RR128', ctl_rr128(101, pf=False), None, b'', False),
]

PATHS = [
    # (vias, H bits in front, index of our entry)
    ([ME], (), 0),
    ([FOREIGN_A, ME, FOREIGN_B], (0,), 1),
    ([FOREIGN_A, FOREIGN_B, ME], (0, 1), 2),
    ([f'MD4XX{i}' for i in range(7)] + [ME], tuple(range(7)), 7),
]


class TestL2DigiByteForByte(unittest.TestCase):
    """ 1.2 to 1.4: simple (L2) digi, every frame type, several paths: out == in with our H bit set """

    def _check(self, frames):
        for vias, h, me in PATHS:
            for name, ctl, pid, info, cmd in frames:
                with self.subTest(frame=name, vias=vias):
                    with DigiSim(digi_cfg=dict(managed_digi=False), a_connects=False) as sim:
                        raw = raw_frame(CALL_A, CALL_C, vias, h, ctl, pid, info, cmd=cmd)
                        sent = _inject(sim, raw)
                        self.assertEqual(sent, [set_h(raw, me)])

    def test_modulo_8_frames(self):
        self._check(L2_FRAMES)

    def test_modulo_128_frames(self):
        # EAX (1.6): the L2 digi does not know the link's modulus, it must pass the two control octets untouched
        self._check(EAX_FRAMES)

    def test_reserved_and_c_bits_kept(self):
        # a response (DM): destination C bit 0, source C bit 1; reserved bits 1 on every address
        with DigiSim(digi_cfg=dict(managed_digi=False), a_connects=False) as sim:
            raw = raw_frame(CALL_C, CALL_A, [FOREIGN_B, ME, FOREIGN_A], (0,), ctl_u('DM'), None, cmd=False)
            sent = _inject(sim, raw)
            self.assertEqual(len(sent), 1)
            out = sent[0]
            self.assertEqual((out[6] & 0x80, out[13] & 0x80), (0, 0x80))
            for i in range(5):
                self.assertEqual(out[7 * i + 6] & 0x60, 0x60, i)
            # extension bit only on the last address
            self.assertEqual([out[7 * i + 6] & 1 for i in range(5)], [0, 0, 0, 0, 1])
            self.assertEqual(vias_of(out), [(FOREIGN_B, True), (ME, True), (FOREIGN_A, False)])


class TestNotOurTurn(unittest.TestCase):
    """ 1.2: our entry behind an unrepeated entry, or ours already repeated: nothing goes out (both modes) """

    CASES = [
        ([FOREIGN_A, ME], ()),                  # MD4XXA has not repeated yet
        ([FOREIGN_A, FOREIGN_B, ME], (0,)),     # MD4XXB has not repeated yet
        ([ME, FOREIGN_B], (0,)),                # ours already repeated (heard after us)
        ([FOREIGN_A, ME], (0, 1)),              # fully repeated
        ([FOREIGN_A, 'MD2DIG-9', FOREIGN_B], (0,)),     # another SSID of our call, not a digi SSID of ours
    ]

    def test_nothing_out(self):
        for managed in (False, True):
            for vias, h in self.CASES:
                for name, ctl, pid, info, cmd in (L2_FRAMES[0], L2_FRAMES[1], L2_FRAMES[6]):
                    with self.subTest(managed=managed, vias=vias, frame=name):
                        with DigiSim(digi_cfg=dict(managed_digi=managed), a_connects=False) as sim:
                            sent = _inject(sim, raw_frame(CALL_A, CALL_C, vias, h, ctl, pid, info, cmd=cmd))
                            self.assertEqual(sent, [])
                            self.assertEqual(sim.d_conns(), [])
                            self.assertEqual(sim.digi_entries(), 0)


class TestL3DigiUiAndSetup(unittest.TestCase):
    """ 1.5: the managed digi repeats a UI like the L2 digi; its onward SABM keeps the path with H up to us """

    def test_ui_byte_for_byte(self):
        for vias, h, me in PATHS:
            with self.subTest(vias=vias), DigiSim(a_connects=False) as sim:
                raw = raw_frame(CALL_A, CALL_C, vias, h, ctl_u('UI', pf=False), 0xF0, b'ui text')
                self.assertEqual(_inject(sim, raw), [set_h(raw, me)])

    def test_onward_sabm_path(self):
        for vias, h, me in PATHS:
            with self.subTest(vias=vias), DigiSim(a_connects=False, c_present=False) as sim:
                raw = raw_frame(CALL_A, CALL_C, vias, h, ctl_u('SABM'), None)
                sent = _inject(sim, raw, seconds=3)
                self.assertTrue(sent)
                first = sent[0]
                self.assertEqual(first, set_h(raw, me))     # SABM, P=1, command, same path, H up to us


class TestL3DigiThreeDigiPath(unittest.TestCase):
    """ 2.1 to 2.3: A - MD4XXA - D(MD2DIG-1) - MD4XXB - C with the real managed digi """

    def _run(self, eax):
        with MultiHopSim() as sim:
            if eax:
                sim.a._port_cfg['parm_eax_mode'] = 'try'
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=240))
            if eax:
                self.assertEqual((sim.a.modulo, sim.c.modulo), (128, 128))
            sim.a.tx_raw += bytes(range(256)) * 4
            sim.c.tx_raw += bytes(reversed(range(256))) * 4
            self.assertTrue(sim.run_until(lambda: len(sim.c.rx_data) >= 1024 and len(sim.a.rx_data) >= 1024,
                                          max_s=1800))
            self.assertEqual(bytes(sim.c.rx_data), bytes(range(256)) * 4)
            self.assertEqual(bytes(sim.a.rx_data), bytes(reversed(range(256))) * 4)
            # every frame of D: from A's side to C with H up to us, from C's side to A the same mirrored
            for _s, f in sim.medium.frames('D1'):
                vias = [(ca.call_str, bool(ca.c_bit)) for ca in f.via_calls]
                if f.to_call.call_str == CALL_C:
                    self.assertEqual(vias, [(FOREIGN_A, True), (ME, True), (FOREIGN_B, False)], f.ctl_byte.flag)
                else:
                    self.assertEqual(f.to_call.call_str, CALL_A)
                    self.assertEqual(vias, [(FOREIGN_B, True), (ME, True), (FOREIGN_A, False)], f.ctl_byte.flag)
            # A and C get everything fully repeated (they take only such frames)
            self.assertTrue(sim.a_rx_frames and sim.c_rx_frames)
            sim.a.conn_disco()
            self.assertTrue(sim.run_until(lambda: sim.a.closed and sim.c.closed and not sim.d_conns(), max_s=300))
            self.assertEqual(sim.digi_entries(), 0)

    def test_sabm(self):
        self._run(eax=False)

    def test_sabme(self):
        self._run(eax=True)


class TestL2DigiEaxEndToEnd(unittest.TestCase):
    """ 1.6: SABME, modulo-128 I and S frames through the simple (L2) digi, data both ways """

    def test_data_both_ways_modulo_128(self):
        with DigiSim(digi_cfg=dict(managed_digi=False)) as sim:
            sim.a._port_cfg['parm_eax_mode'] = 'try'
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=120))
            self.assertEqual((sim.a.modulo, sim.c.modulo), (128, 128))
            sim.a.tx_raw += bytes(range(256)) * 8
            sim.c.tx_raw += bytes(reversed(range(256))) * 8
            self.assertTrue(sim.run_until(lambda: len(sim.c.rx_data) >= 2048 and len(sim.a.rx_data) >= 2048,
                                          max_s=1200))
            self.assertEqual(bytes(sim.c.rx_data), bytes(range(256)) * 8)
            self.assertEqual(bytes(sim.a.rx_data), bytes(reversed(range(256))) * 8)
            self.assertEqual(sim.d_conns(), [])


if __name__ == '__main__':
    unittest.main()
