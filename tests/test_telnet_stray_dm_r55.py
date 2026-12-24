"""
KOORDINATION>AX25-89 (Telnet soak R53, 2 of ~25,000: "*** Node refused the connection." at a new login): under load
the virtual station of a call's last session repeats its DISC (RETRY_SEC) before PoPT's UA arrives. The repeat
reaches PoPT when the link is gone already; PoPT answers DM, as AX.25 asks for a DISC without a link. Frames of PoPT
go to the virtual station of the call - by then the one of the new login, whose SABM is out: it took the DM as the
refusal of its connect. R42 covered such a DM only before the new SABM was taken.
Now a DM while connecting only counts after the SABM went out again once (VirtualStation: one more SABM, then the
next DM refuses): a real refusal answers every SABM with DM.
Example values only (calls MD1xxx, loopback).
"""
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet.virtual_l2 import CONNECTED, CONNECTING, CLOSED, VirtualStation
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from tests import test_telnet_dauerbetrieb as dauer

NODE = 'MD1NOD'
USER = 'MD1USR'


def popt_frame(flag, pf=True):
    """ a frame PoPT sends to the user (node -> user) """
    frame = AX25Frame(dict(from_call_str=NODE, to_call_str=USER, via_calls=[]))
    getattr(frame.ctl_byte, f'{flag}cByte')()
    frame.ctl_byte.cmd = False
    frame.ctl_byte.pf = pf
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


def flags(raw_frames):
    out = []
    for raw in raw_frames:
        frame = AX25Frame()
        frame.decode_ax25frame(bytes(raw))
        out.append(frame.ctl_byte.flag)
    return out


class TestVirtualStation(unittest.TestCase):

    def station(self):
        closed = []
        vs = VirtualStation(USER, NODE, to_client=lambda data: None, on_closed=closed.append)
        vs.connect()
        self.assertEqual(flags(vs.take_rx_frames()), ['SABM'])      # our SABM went out
        return vs, closed

    def test_stray_dm_then_ua(self):
        """ a DM of the call's last session after our SABM: one more SABM, PoPT's UA connects """
        vs, closed = self.station()
        vs.on_tx_frame(popt_frame('DM'))
        self.assertEqual((vs.state, closed), (CONNECTING, []))
        self.assertEqual(flags(vs.take_rx_frames()), ['SABM'])
        vs.on_tx_frame(popt_frame('UA'))
        self.assertEqual(vs.state, CONNECTED)

    def test_ua_to_the_first_sabm_after_the_stray_dm(self):
        """ the UA to our first SABM comes after the stray DM: connected (the second UA is ignored) """
        vs, closed = self.station()
        vs.on_tx_frame(popt_frame('DM'))
        vs.on_tx_frame(popt_frame('UA'))
        self.assertEqual((vs.state, closed), (CONNECTED, []))

    def test_real_refusal(self):
        """ PoPT refuses (block list, own call): DM to the SABM again - refused """
        vs, closed = self.station()
        vs.on_tx_frame(popt_frame('DM'))
        vs.take_rx_frames()                                     # the second SABM went out
        vs.on_tx_frame(popt_frame('DM'))
        self.assertEqual((vs.state, closed), (CLOSED, ['refused']))

    def test_dm_before_the_second_sabm_went_out(self):
        """ two stray DMs at once (DISC repeated twice): the second one before our next SABM is ignored """
        vs, closed = self.station()
        vs.on_tx_frame(popt_frame('DM'))
        vs.on_tx_frame(popt_frame('DM'))
        self.assertEqual((vs.state, closed), (CONNECTING, []))


class TestDiscRepeatDropped(unittest.TestCase):

    def test_queued_disc_dropped_at_the_ua(self):
        """ the station repeated its DISC, the port did not take it yet, PoPT's UA comes: the repeat is dropped """
        vs = VirtualStation(USER, NODE, to_client=lambda data: None, on_closed=lambda by: None)
        vs.connect()
        vs.take_rx_frames()
        vs.on_tx_frame(popt_frame('UA'))
        vs.disconnect()
        self.assertEqual(flags(vs.take_rx_frames()), ['DISC'])
        vs.tick(vs._retry_at + 0.1)                         # no UA yet: the DISC again, still queued
        vs.on_tx_frame(popt_frame('UA'))
        self.assertEqual((vs.state, flags(vs.take_rx_frames())), (CLOSED, []))


class TestPortStrayDisc(dauer._Stack):
    """ the real port and server: the new login's station hands PoPT a repeated DISC of the last session right
        before its SABM (as left by the old station under load) """
    CALL = dauer.USERS[3]

    def test_new_login_after_a_repeated_disc(self):
        c = self.login(self.CALL)
        c.send(b'BYE\r\n')
        self.assertTrue(c.closed(5))
        c.close()
        self.assert_all_gone()
        real = VirtualStation.take_rx_frames
        injected = []

        def take(vs):
            frames = real(vs)
            if vs.user_call == self.CALL and not injected and 'SABM' in flags(frames):
                injected.append(1)
                stray = vs._frame('DISC', cmd=True, pf=True)
                return [stray] + frames
            return frames
        VirtualStation.take_rx_frames = take
        self.addCleanup(setattr, VirtualStation, 'take_rx_frames', real)
        c = dauer.Client(self.addr)
        try:
            self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
            c.send(self.CALL.lower().encode() + b'\r\n')
            got = c.read_until(b')>', timeout=10)
            self.assertTrue(injected)
            self.assertIsNotNone(got, 'no node prompt (refused?)')
            c.send(b'BYE\r\n')
            self.assertTrue(c.closed(5))
        finally:
            c.close()
        self.assert_all_gone()


if __name__ == '__main__':
    unittest.main()
