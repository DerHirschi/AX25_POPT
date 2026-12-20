"""MCast server over real UDP on localhost (DEV-Multicast M0).

The server side uses the real AXIP receive/send code (ax25Port_AXIP._rx/_tx_device, CRC) and the real AX.25
codec; members are plain UDP sockets. Ports are taken from the OS (bind to port 0) so parallel test runs never
collide. Nothing leaves 127.0.0.1.
"""
import socket
import time
import unittest
from types import SimpleNamespace

from ax25 import crc_x25
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25Error import MCastInitError
from ax25.ax25_ports.ax25Port_AXIP import AXIP
from log_capture import LogCapture
from mcast_fake import McastEnv, mcast_cfg

LOCAL = '127.0.0.1'


def with_crc(data: bytes) -> bytes:
    crc = crc_x25(data)
    return bytes(data) + bytes.fromhex(hex(crc)[2:].zfill(4))[::-1]


def ui_bytes(from_call: str, to_call: str, text: bytes) -> bytes:
    frame = AX25Frame(dict(from_call_str=from_call, to_call_str=to_call, via_calls=[], axip_add=('', 0)))
    frame.ctl_byte.UIcByte()
    frame.pid_byte.text()
    frame.ctl_byte.cmd, frame.ctl_byte.pf = False, False
    frame.payload = text
    frame.from_call.call_str = from_call
    frame.to_call.call_str = to_call
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


class UdpServer:
    """ One MCast server: real AXIP socket code, McastEnv server object, pump() = port RX loop step """
    def __init__(self, env: McastEnv, cfg: dict):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((LOCAL, 0))
        self.sock.setblocking(False)
        self.addr = self.sock.getsockname()
        self.port = AXIP.__new__(AXIP)
        self.port.device = self.sock
        self.port.port_id = 3
        self.port._port_param = self.addr
        self.port.connections = {}
        self.port.ui = []
        self.port.send_UI_frame = lambda **kw: self.port.ui.append(kw)
        self.srv = env.make_server(cfg, port=False)
        self.srv.set_mcast_port(self.port)
        self.port._mcast_server = self.srv        # as AXIP.init() does on the MCast port
        self.forwarded = 0

    def pump(self, wait=0.3):
        """ handle all datagrams that arrive within `wait` s; returns number handled """
        n = 0
        end = time.time() + wait
        while time.time() < end:
            buf = self.port._rx()
            if not buf.raw_data:
                time.sleep(0.005)
                continue
            frame = AX25Frame()
            frame.decode_ax25frame(buf.raw_data)
            frame.axip_add = buf.axip_add
            self.srv.mcast_update_member_ip(ax25frame=frame)
            self.srv.mcast_rx(ax25frame=frame)
            n += 1
        return n

    def close(self):
        self.sock.close()


class Member:
    def __init__(self, call):
        self.call = call
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((LOCAL, 0))
        self.sock.settimeout(0.05)
        self.addr = self.sock.getsockname()

    def send(self, server_addr, text=b'hello'):
        self.sock.sendto(with_crc(ui_bytes(self.call, 'MD9ALL', text)), server_addr)

    def received(self):
        got = []
        while True:
            try:
                got.append(self.sock.recvfrom(800)[0])
            except socket.timeout:
                return got

    def close(self):
        self.sock.close()


class TestMcastUdp(McastEnv):
    def setUp(self):
        self.m = {c: Member(c) for c in ('MD1AAA', 'MD2BBB', 'MD3CCC', 'MD4DDD')}
        members = {c: m.addr for c, m in self.m.items()}
        cfg = mcast_cfg(members=members, channels={0: ['MD1AAA', 'MD2BBB', 'MD3CCC'], 1: ['MD4DDD']})
        self.server = UdpServer(self, cfg)

    def tearDown(self):
        self.server.close()
        for m in self.m.values():
            m.close()

    def test_frame_reaches_channel_members_byte_exact(self):
        self.m['MD1AAA'].send(self.server.addr, b'test 1')
        self.assertEqual(self.server.pump(), 1)
        expected = with_crc(ui_bytes('MD1AAA', 'MD9ALL', b'test 1'))
        self.assertEqual(self.m['MD2BBB'].received(), [expected])
        self.assertEqual(self.m['MD3CCC'].received(), [expected])
        self.assertEqual(self.m['MD1AAA'].received(), [])            # no echo to the sender
        self.assertEqual(self.m['MD4DDD'].received(), [])            # other channel

    def rx_echo_frame(self, text=b'from radio'):
        frame = AX25Frame()
        frame.decode_ax25frame(ui_bytes('MD5RAD', 'MD9ALL', text))
        frame.axip_add = ('', 0)                                    # RX echo: no AXIP address
        return frame

    def test_rx_echo_frame_without_option_goes_nowhere(self):
        """ B15: real AXIP._tx_device, channel option off (default) """
        self.wake_all()
        self.server.port._tx_device(self.rx_echo_frame())
        for m in self.m.values():
            self.assertEqual(m.received(), [])

    def test_rx_echo_frame_reaches_channel_with_option(self):
        """ Frage 6 (M3): AXIP._tx_device hands the frame to mcast_tx, members of the channel get it """
        self.store.cfg['mcast_ch_conf'][0]['ch_rx_feed'] = True
        self.server.srv.reinit_mcast_cfgs()
        self.wake_all()
        self.server.port._tx_device(self.rx_echo_frame())
        expected = with_crc(ui_bytes('MD5RAD', 'MD9ALL', b'from radio'))
        for call in ('MD1AAA', 'MD2BBB', 'MD3CCC'):
            self.assertEqual(self.m[call].received(), [expected])
        self.assertEqual(self.m['MD4DDD'].received(), [])

    def test_non_member_is_not_forwarded(self):
        stranger = Member('MD7XYZ')
        try:
            stranger.send(self.server.addr)
            self.server.pump()
            for m in self.m.values():
                self.assertEqual(m.received(), [])
            self.assertEqual(len(self.server.port.ui), 1)             # welcome UI (see test_mcast_server)
        finally:
            stranger.close()


class TestMcastServerRing(McastEnv):
    """ Fragen 3/4 (B3, B4): three servers that know the same member forward a frame in a circle. """

    def _ring(self, rounds=6, fixed=False):
        """ S0 <- MD1AAA; each server has the next one as a member 'MD8S<n>', all know MD1AAA.
            Returns (handled frames, MD1AAA address at S0, MD1AAA's own address). """
        a = Member('MD1AAA')
        servers = []
        try:
            socks = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(3)]
            # each server on its own loopback IP (fixed addresses compare the IP only, review MULTICAST-5 b)
            for n, s in enumerate(socks):
                s.bind((f'127.0.0.{n + 2}', 0))
            addrs = [s.getsockname() for s in socks]
            for s in socks:
                s.close()
            for n in range(3):
                nxt = addrs[(n + 1) % 3]
                cfg = mcast_cfg(members={'MD1AAA': a.addr, f'MD8S{n}': nxt}, server_call=f'MD0SV{n}')
                if fixed:
                    cfg['mcast_fixed_add'] = ['MD1AAA']
                srv = UdpServer(self, cfg)
                srv.sock.close()                                     # rebind to the reserved address
                srv.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                srv.sock.bind(addrs[n])
                srv.sock.setblocking(False)
                srv.port.device = srv.sock
                servers.append(srv)
            a.send(addrs[0], b'loop')
            handled = 0
            for _round in range(rounds):
                for srv in servers:
                    handled += srv.pump(wait=0.05)
            return handled, servers[0].srv.get_member_ip('MD1AAA'), a.addr, addrs
        finally:
            a.close()
            for srv in servers:
                srv.close()

    def test_three_servers_loop_without_filter(self):
        """ parm_Multicast_anti_spam = 0: the frame keeps circulating, the address follows the loop """
        handled, s0_add, _a_add, addrs = self._ring()
        self.assertGreaterEqual(handled, 6)
        self.assertEqual(s0_add, addrs[2])

    def test_three_servers_loop_stopped_by_filter(self):
        """ Frage 4 (M3): with the anti spam window the copy coming back to S0 is dropped """
        self.anti_spam = 2
        handled, s0_add, a_add, _addrs = self._ring()
        self.assertLess(handled, 6)
        self.assertEqual(s0_add, a_add)

    def test_three_servers_loop_stopped_by_fixed_address(self):
        """ Frage 3 (M3): filter off, but MD1AAA's address is fixed: S0 drops the copy from S2 """
        handled, s0_add, a_add, _addrs = self._ring(fixed=True)
        self.assertLess(handled, 6)
        self.assertEqual(s0_add, a_add)
        self.assertIn('dropped', [kw.get('action') for _a, kw in self.reports])


class TestSecondMulticastPort(unittest.TestCase):
    """ Review nit (KOORDINATION>MULTICAST-6): a second AXIP port with the multicast flag gets no server """

    def make_port(self, server):
        port = AXIP.__new__(AXIP)
        port.port_id = 4
        port._loop_is_running = True
        port._port_param = (LOCAL, 0)
        port._port_cfg = {'parm_axip_Multicast': True}
        port._popt_handler = SimpleNamespace(get_mcast_server=lambda: server)
        port._mcast_server = None
        port.device = None
        self.addCleanup(lambda: port.device and port.device.close())
        return port

    def test_server_refuses_second_port(self):
        def refuse(_port):
            raise MCastInitError
        server = SimpleNamespace(set_mcast_port=refuse, mcast_tx=lambda **kw: None)
        port = self.make_port(server)
        with LogCapture():
            port.init()
        self.assertIsNone(port._mcast_server)

    def test_first_port_keeps_server(self):
        server = SimpleNamespace(set_mcast_port=lambda _port: None, mcast_tx=lambda **kw: None)
        port = self.make_port(server)
        port.init()
        self.assertIs(port._mcast_server, server)


if __name__ == '__main__':
    unittest.main()
