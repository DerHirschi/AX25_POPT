"""
KOORDINATION>AX25-90 (Telnet soak R54 0e7ddda02): at a quiet point the port still had one AX.25 link, over 60 s after
its virtual station had ended (sessions 0, stations 0, conns 1). Cause: the telnet client left while its station was
connecting, after PoPT had taken the SABM but before PoPT's UA came (abort_login under load). The station queued its
DISC, took that UA as the answer to the DISC and closed - and dropped the queued DISC (R55, 410267f4f: a DISC repeat
not yet taken would meet no link). PoPT never got the DISC: its link stayed until T1 x N2 ran out.
Now a UA only ends a disconnecting station once its DISC reached PoPT, a station that ended hands PoPT no SABM any
more, and the port ends a link whose station is gone (WARNING, a DISC in the name of the station).
Example values only (calls MD1xxx, loopback).
"""
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet.virtual_l2 import CONNECTED, CONNECTING, CLOSED, DISCONNECTING, VirtualStation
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

    def test_ua_to_the_sabm_after_the_client_left(self):
        """ the client left before PoPT's UA came: that UA answers the SABM, not the DISC still queued """
        vs, closed = self.station()
        vs.disconnect()
        vs.on_tx_frame(popt_frame('UA'))
        self.assertEqual((vs.state, closed), (DISCONNECTING, []))
        self.assertEqual(flags(vs.take_rx_frames()), ['DISC'])      # the DISC still reaches PoPT
        vs.on_tx_frame(popt_frame('UA'))
        self.assertEqual((vs.state, closed), (CLOSED, ['client']))

    def test_ua_after_the_disc_went_out(self):
        """ the DISC reached PoPT: the next UA ends the station (R55: a repeat not yet taken is dropped) """
        vs, closed = self.station()
        vs.disconnect()
        self.assertEqual(flags(vs.take_rx_frames()), ['DISC'])
        vs.tick(vs._retry_at + 0.1)                                 # repeat queued, not taken yet
        vs.on_tx_frame(popt_frame('UA'))
        self.assertEqual((vs.state, closed, flags(vs.take_rx_frames())), (CLOSED, ['client'], []))

    def test_no_sabm_after_the_end(self):
        """ the extra SABM after a stray DM is not handed to PoPT once the station ended """
        vs, closed = self.station()
        vs.on_tx_frame(popt_frame('DM'))                            # stray DM: one more SABM queued
        vs.on_tx_frame(popt_frame('DISC'))                          # the station ends before it went out
        self.assertEqual((vs.state, closed), (CLOSED, ['popt']))
        self.assertEqual(flags(vs.take_rx_frames()), ['UA'])

    def test_queued_sabm_dropped_at_the_ua(self):
        """ the UA to our first SABM connects: the extra SABM not yet taken would reset the new link """
        vs, closed = self.station()
        vs.on_tx_frame(popt_frame('DM'))
        vs.on_tx_frame(popt_frame('UA'))
        self.assertEqual((vs.state, closed, flags(vs.take_rx_frames())), (CONNECTED, [], []))

    def test_still_connecting_after_a_stray_dm(self):
        vs, closed = self.station()
        vs.on_tx_frame(popt_frame('DM'))
        self.assertEqual((vs.state, flags(vs.take_rx_frames())), (CONNECTING, ['SABM']))


class TestPortLinkOutlivesStation(dauer._Stack):
    """ the real port and server """
    CALL = dauer.USERS[4]

    def test_client_leaves_between_sabm_and_ua(self):
        """ the client leaves right after PoPT took the SABM (before the UA): no link stays behind """
        real = VirtualStation.take_rx_frames
        hit = []

        def take(vs):
            frames = real(vs)
            if vs.user_call == self.CALL and not hit and 'SABM' in flags(frames):
                hit.append(1)
                vs.disconnect()             # abort_login under load: the client is gone before the UA came
            return frames
        VirtualStation.take_rx_frames = take
        self.addCleanup(setattr, VirtualStation, 'take_rx_frames', real)
        c = dauer.Client(self.addr)
        try:
            self.assertIsNotNone(c.read_until(b'Call: ', timeout=5))
            c.send(self.CALL.lower().encode() + b'\r\n')
            self.assertTrue(c.closed(10))
        finally:
            c.close()
        self.assertTrue(hit)
        self.assert_all_gone(timeout=8.0)

    def test_link_without_station_ended(self):
        """ guard: a link whose station is gone (any other way) is ended by the port """
        from ax25.ax25_ports import ax25Port_Telnet as tp
        self.addCleanup(setattr, tp, 'ORPHAN_SEC', tp.ORPHAN_SEC)
        tp.ORPHAN_SEC = 1.0
        real = VirtualStation.disconnect

        def disconnect(vs):
            if vs.user_call == self.CALL:
                vs._close('client')         # whatever got lost: PoPT never hears the end of the station
            else:
                real(vs)
        VirtualStation.disconnect = disconnect
        self.addCleanup(setattr, VirtualStation, 'disconnect', real)
        dauer.isolate_throttled_logs(self)
        c = self.login(self.CALL)
        station = self.port._stations[self.CALL][0]
        c.close()
        self.assertTrue(dauer.wait_until(lambda: station.state == CLOSED, 5))
        self.assertTrue(self.port.connections)              # the link is still there
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.assert_all_gone(timeout=8.0)
        self.assertTrue(any('outlived' in line for line in logs.output), logs.output)


if __name__ == '__main__':
    unittest.main()
