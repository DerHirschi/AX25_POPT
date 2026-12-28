"""
R75 (TESTBBS PRIO 146, BERICHT_R75_IPOAX25.md): IP over AX.25 between a Linux kernel (TEST02) and PoPT (TEST03).
1. PoPT took ~405 ms per IP datagram (input to answer in the relay log, constant; the link itself was fast):
   ping RTT ~410 ms, TCP ~1.3 KB/s. Cause: the port waited parm_TXD (0.4 s, PoPT's own wait after RX, in no
   standard) after every received frame before it sent anything, also the echo reply, TCP ack or ARP reply to a
   datagram for our node call. Now such a datagram does not restart that wait (AX25Port._rx_ip_for_node); the
   digi still waits, the TNC keeps TXDELAY/PERSIST/SLOTTIME. The measurement below: the TX wait after RX of one
   datagram, before 400 ms, now 0.
2. IP and ARP UI frames of PoPT went out as AX.25 responses (C bit in the source address), now as commands.
Calls MD<n>xxx, invented.
"""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_netrom import codec as nr
from core.routing.ip import ip_ax25
from core.routing.ip import ip_codec as c

NODE = 'MD9IPP'


def _port(engine=None):
    """ an AX25Port without __init__: only what _process_rx_buf reads up to the dual port handler """
    port = object.__new__(AX25Port)
    port.port_id = 1
    port.tnc_channel = 0
    port.portname = 'P1'
    port._port_cfg = {'parm_TXD': 400}
    port._TXD = 0.0
    port._digi_TXD = 0.0
    port._parm_digi_TXD = 1600
    port.port_group = None
    port.connections = {}
    port._rx_dualPort_handler = lambda ax25_frame, frame_conf=None: True
    port._rx_echo = mock.Mock()
    if engine is None:
        engine = SimpleNamespace(enabled=True, node_call=NODE)
    port._popt_handler = SimpleNamespace(get_routing_engine=lambda: engine)
    return port


def _ui(pid, to=NODE, via=(), payload=b'\x45' + b'\x00' * 27):
    frame = AX25Frame(dict(from_call_str='MD1KRN', to_call_str=to, via_calls=list(via)))
    frame.ctl_byte.UIcByte()
    frame.ctl_byte.cmd = True
    frame.pid_byte.decode(pid)
    frame.payload = payload
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


def tx_wait_ms(port, raw) -> float:
    """ the measurement: how long the port's TX waits after it received this frame """
    port._TXD = 0.0
    port._process_rx_buf(SimpleNamespace(tnc_channel=0, raw_data=raw, axip_add=('', 0), kiss_frame=b''))
    return max(0.0, port._TXD - time.monotonic()) * 1000


class TestNoWaitForOurDatagrams(unittest.TestCase):
    def test_measurement_ip_to_our_node(self):
        """ before: 400 ms per datagram (the RTT of the report); now the answer may go out at once """
        port = _port()
        with mock.patch.object(AX25Port, '_rx_ip_for_node', return_value=False):
            before = tx_wait_ms(port, _ui(c.PID_IP))
        after = tx_wait_ms(port, _ui(c.PID_IP))
        self.assertGreater(before, 350)
        self.assertEqual(after, 0.0)
        self.assertGreater(port._digi_TXD, time.monotonic())        # the digi still waits

    def test_arp_to_our_node(self):
        self.assertEqual(tx_wait_ms(_port(), _ui(c.PID_ARP)), 0.0)

    def test_the_wait_stays_for_everything_else(self):
        self.assertGreater(tx_wait_ms(_port(), _ui(c.PID_IP, to='MD2OTH')), 350)      # IP for someone else
        self.assertGreater(tx_wait_ms(_port(), _ui(c.PID_ARP, to=c.QST_CALL)), 350)   # ARP request to all
        self.assertGreater(tx_wait_ms(_port(), _ui(0xF0)), 350)                        # text UI to the node
        self.assertGreater(tx_wait_ms(_port(), _ui(c.PID_IP, via=('MD3DIG',))), 350)  # digi still to come
        off = SimpleNamespace(enabled=False, node_call=NODE)
        self.assertGreater(tx_wait_ms(_port(off), _ui(c.PID_IP)), 350)                # routing engine off
        self.assertGreater(tx_wait_ms(_port(SimpleNamespace(enabled=True, node_call='')), _ui(c.PID_IP)), 350)
        port = _port()
        port._popt_handler = SimpleNamespace()                                          # no routing engine
        self.assertGreater(tx_wait_ms(port, _ui(c.PID_IP)), 350)

    def test_node_call_case(self):
        engine = SimpleNamespace(enabled=True, node_call=NODE.lower())
        self.assertEqual(tx_wait_ms(_port(engine), _ui(c.PID_IP)), 0.0)


class TestIpUiIsCommand(unittest.TestCase):
    def iface(self):
        sent = []
        port = SimpleNamespace(send_UI_frame=lambda **kw: sent.append(kw) or True)
        engine = SimpleNamespace(get_port=lambda _pid: port, node_call=NODE, count_traffic=lambda *a: None)
        svc = SimpleNamespace(engine=engine, drop=mock.Mock(), count=mock.Mock(), log=mock.Mock(), my_ip=1,
                              limit=lambda _k: 60)
        return ip_ax25.Ax25IpIface(svc), sent

    def test_ip_and_arp_ui_go_out_as_commands(self):
        iface, sent = self.iface()
        self.assertTrue(iface._send_ui(1, 'MD1KRN', [], b'ip', c.PID_IP))
        iface.arp_request(c.ip2int('10.91.0.1'), 1)
        self.assertEqual([(kw['pid'], kw['cmd_poll']) for kw in sent],
                         [(c.PID_IP, (True, False)), (c.PID_ARP, (True, False))])

    def test_the_frame_carries_the_command_bit(self):
        """ through the real encoder: C bit in the destination set, in the source clear (AX.25 2.2 6.1.2) """
        iface, sent = self.iface()
        iface._send_ui(1, 'MD1KRN', [], b'ip', c.PID_IP)
        kw = sent[0]
        frame = AX25Frame(dict(from_call_str=kw['own_call'], to_call_str=kw['add_str'], via_calls=[]))
        frame.ctl_byte.UIcByte()
        frame.ctl_byte.cmd, frame.ctl_byte.pf = kw['cmd_poll']
        frame.pid_byte.decode(kw['pid'])
        frame.payload = kw['text']
        frame.encode_ax25frame()
        raw = bytes(frame.data_bytes)
        self.assertTrue(raw[6] & 0x80)          # destination SSID byte: C bit
        self.assertFalse(raw[13] & 0x80)        # source SSID byte: no C bit
        rx = AX25Frame()
        rx.decode_ax25frame(raw)
        self.assertTrue(rx.ctl_byte.cmd)


def _i_netrom(dest=NODE, transport=c.NR_IP_HEADER + b'\x45' + b'\x00' * 19, pf=False):
    """ an I frame of the link MD1KRN -> NODE with a NET/ROM L3 frame (PID 0xCF) inside """
    frame = AX25Frame(dict(from_call_str='MD1KRN', to_call_str=NODE, via_calls=[]))
    frame.ctl_byte.pf, frame.ctl_byte.cmd = pf, True
    frame.ctl_byte.ns = frame.ctl_byte.nr = 0
    frame.ctl_byte.IcByte()
    frame.pid_byte.decode(0xCF)
    frame.payload = nr.build_l3('MD1KRN', dest, 7, transport)
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


def _linked(port, raw):
    uid = AX25Frame()
    uid.decode_ax25frame(raw)
    port.connections[str(uid.addr_uid)] = SimpleNamespace(l3_state_id=5)
    return port


class TestNetromIp(unittest.TestCase):
    """ KOORDINATION follow-up: IP over NET/ROM (an I frame of the link, L3 to our node, IP transport header) """

    def test_measurement_netrom_ip_to_our_node(self):
        raw = _i_netrom()
        port = _linked(_port(), raw)
        with mock.patch.object(AX25Port, '_rx_netrom_ip_for_node', return_value=False):
            before = tx_wait_ms(port, raw)
        after = tx_wait_ms(port, raw)
        self.assertGreater(before, 350)
        self.assertEqual(after, 0.0)
        self.assertGreater(port._digi_TXD, time.monotonic())        # the digi still waits

    def test_the_wait_stays_for_other_netrom(self):
        transit = _i_netrom(dest='MD2OTH')                                              # through us
        self.assertGreater(tx_wait_ms(_linked(_port(), transit), transit), 350)
        circuit = _i_netrom(transport=bytes([1, 2, 0, 0, 5]) + b'text')                 # L4 info of a circuit
        self.assertGreater(tx_wait_ms(_linked(_port(), circuit), circuit), 350)
        raw = _i_netrom()
        self.assertGreater(tx_wait_ms(_port(), raw), 350)                                # no link of ours
        off = SimpleNamespace(enabled=False, node_call=NODE)
        self.assertGreater(tx_wait_ms(_linked(_port(off), raw), raw), 350)               # engine off
        short = _i_netrom(transport=b'\x0c')
        self.assertGreater(tx_wait_ms(_linked(_port(), short), short), 350)             # too short

    def test_node_call_with_ssid(self):
        engine = SimpleNamespace(enabled=True, node_call='MD9IPP-7')
        raw = _i_netrom(dest='MD9IPP-7')
        self.assertEqual(tx_wait_ms(_linked(_port(engine), raw), raw), 0.0)
        raw = _i_netrom(dest='MD9IPP')
        self.assertGreater(tx_wait_ms(_linked(_port(engine), raw), raw), 350)


if __name__ == '__main__':
    unittest.main()
