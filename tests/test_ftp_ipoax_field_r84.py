"""
R84 PRIO 146 (KOORDINATION>TESTBBS-62, doc/protokolle/ftp_ipoax25.md §10.9): FTP field test over IP over AX.25 on the
test net (two hosts, never the live net), replayed. Fixture tests/fixtures/ftp_ipoax_field_r84.json: the AX.25 side
of the kernel host (PID 0xCC UI frames), anonymized - test calls MD9xxx, test nets 10.0.1.0/24 and 172.16.75.0/24,
random data, PASS masked. Client segments of the data connection whole, server segments as header and length only.

Field result: logins (code, PoPT-H1, anonymous), MLSD/NLST/CWD and files up to one TCP window (~2 KB at MSS 184) work
on both ways (kernel IP and PoPT's AX25KERNEL port with the P148 client). A longer RETR stops after the first
window: the server closes the data port's listener right after accept (ftp_server.take_data -> _release,
"one connection per EPSV"), so data_ports_listening() no longer names it, and rule 4 (ip_router._kernel_refused)
drops every later segment of the client to it as kernel_port_shut - its ACKs and its FIN. The server retransmits
the first segment until the client gives up; the P148 client keeps the .part and a REST finishes a file that is at
most one window longer.

1. The capture: datagrams sound, segments within the popt0 MTU, the login and PASV as the spec says.
2. Rule 4 with the real FtpServer, SecondListener and DataListener (as test_ft_ftp_server_r75.TestRealDataListener)
   and the captured client segments: the SYN passes while the port is lent (green); the ACKs and the FIN of a
   running transfer pass too (RED, expectedFailure until the fix: remove the marker then).
No TUN, no radio: sockets on 127.0.0.1, the router's rule 4 called with the captured datagrams.
"""
import cli  # noqa: F401
import json
import os
import socket
import unittest
from unittest import mock

from core.routing.ip import ip_codec as c
from core.routing.ip import ip_servers
from tests import test_ft_ftp_server_r75 as srv

FIX = json.load(open(os.path.join(os.path.dirname(__file__), 'fixtures', 'ftp_ipoax_field_r84.json'),
                     encoding='ascii'))
KERNEL_IP = FIX['kernel_ip']
POPT0_MTU = 236
SYN, ACK, FIN = 0x02, 0x10, 0x01


def client_segments():
    return [e for e in FIX['data_connection'] if 'ip' in e]


def with_ports(datagram_hex: str, dport: int):
    """ header, payload of a captured client datagram, its TCP destination port set to the test's data port """
    header, payload = c.parse_ip(bytes.fromhex(datagram_hex))
    payload = bytes(payload[:2]) + dport.to_bytes(2, 'big') + bytes(payload[4:])
    return header, payload


class TestCapture(unittest.TestCase):
    def test_client_datagrams_are_sound(self):
        segs = client_segments()
        self.assertGreater(len(segs), 20)
        for e in segs:
            raw = bytes.fromhex(e['ip'])
            header, payload = c.parse_ip(raw)
            self.assertEqual(c.checksum(raw[:(raw[0] & 15) * 4]), 0, e)
            self.assertEqual((header.protocol, c.int2ip(header.dst)), (c.TCP_PTCL, KERNEL_IP))
            self.assertEqual(c.int2ip(header.src), FIX['peer_ip'])
            self.assertEqual(e['ax25'], 'MD9IPK>MD9IPP')

    def test_server_segments_fit_popt0(self):
        server = [e for e in FIX['data_connection'] if e['sport'] == FIX['data_port']]
        self.assertTrue(any(e['len'] for e in server))
        for e in server:
            self.assertLessEqual(e['len'], FIX['mss_payload'])
            self.assertLessEqual(20 + 32 + e['len'], POPT0_MTU, 'IP + TCP with timestamps + data')

    def test_the_field_stall(self):
        """ what the field showed: the server sends one window, then repeats its first segment - the client has
            acknowledged all of it, the server never hears that """
        server = [e for e in FIX['data_connection'] if e['sport'] == FIX['data_port'] and e['len']]
        first = server[0]['seq']
        sent = max(e['seq'] + e['len'] for e in server) - first
        self.assertEqual(sent, 11 * FIX['mss_payload'])
        self.assertGreater(sum(1 for e in server if e['seq'] == first), 3, 'the first segment again and again')
        acks = [e['ack'] for e in client_segments() if e['flags'] & ACK]
        self.assertEqual(max(acks), first + sent, 'the client acknowledged every byte')

    def test_login_and_pasv(self):
        lines = [x['line'] for x in FIX['control']]
        self.assertTrue(lines[0].startswith('220 PoPT FTP: no encryption'))
        self.assertIn('PASS <masked>', lines)
        self.assertTrue(any(x.startswith('230 ') for x in lines))
        pasv = [x for x in lines if x.startswith('227 ')]
        self.assertTrue(pasv)
        nums = pasv[0].split('(')[1].rstrip(').').split(',')
        self.assertEqual('.'.join(nums[:4]), KERNEL_IP, 'PASV names the address of the control connection')
        self.assertEqual(int(nums[4]) * 256 + int(nums[5]), FIX['control_port'] + 1, 'data port control+1')


class TestRule4WithTheCapture(srv.Base):
    """ the real server's data port lifecycle against rule 4 of the router, fed with the captured segments """
    def setUp(self):
        ip_servers._reset_for_tests()
        ip_servers.set_provider(lambda: (dict(my_ip='10.0.1.2', my_bits=24, allowed_nets=[],
                                              kernel=dict(enabled=True, dev='popt0', ip=srv.HOST, bits=32),
                                              servers={'ftp': {'on': True, 'port': self.port, 'ax25': True}}),
                                         dict(exists=True, operstate='unknown')))
        self.addCleanup(ip_servers.set_provider, None)
        self.addCleanup(ip_servers._reset_for_tests)
        super().setUp()
        from core.routing.ip.ip_service import IpService
        from core.routing.routing_db import RoutingDB
        engine = mock.MagicMock()
        engine.params = {'autoipr': 1}
        engine.db = RoutingDB()
        engine.enabled = False
        self.svc = IpService(engine)
        self.svc.load_config({'ip': dict(my_ip='10.0.1.2', my_bits=24,
                                         kernel=dict(enabled=True, dev='popt0', ip=KERNEL_IP, bits=24),
                                         servers={'ftp': {'on': True, 'port': self.port, 'ax25': True}},
                                         allowed_nets=['10.0.1.0/24'])})
        self.assertTrue(self.svc.kernel_host_only())

    def listener_cls(self):
        return ip_servers.SecondListener

    def data_cls(self):
        return ip_servers.DataListener

    def refused(self, e, port):
        header, payload = with_ports(e['ip'], port)
        return self.svc.router._kernel_refused(header, payload, 0)      # iface 0: IP over AX.25

    def session(self):
        class S:
            peer_ip = srv.HOST
            who = 'MD9FTU'
        return S()

    def test_syn_passes_only_while_the_port_is_lent(self):
        syn = client_segments()[0]
        self.assertEqual(syn['flags'], SYN)
        self.assertEqual(self.refused(syn, self.pasv[0]), 'kernel_port_shut', 'no EPSV yet')
        port, _r = self.server.passive(self.session())
        self.assertEqual(self.refused(syn, port), '')

    @unittest.expectedFailure       # RED (R84 PRIO 146): remove when rule 4 lets a running transfer's segments pass
    def test_acks_and_fin_of_a_running_transfer_pass(self):
        segs = client_segments()
        session = self.session()
        port, _r = self.server.passive(session)
        self.assertEqual(self.refused(segs[0], port), '')
        cli_sock = socket.create_connection((srv.HOST, port), timeout=5)
        self.addCleanup(cli_sock.close)
        conn = self.server.take_data(session, wait=3)
        self.assertIsNotNone(conn)
        self.addCleanup(conn.close)
        # the transfer runs (conn open): every later client segment of the capture must reach the host
        later = [(e['flags'], self.refused(e, port)) for e in segs[1:]]
        self.assertEqual([r for r in later if r[1]], [], 'segments of the running transfer dropped by rule 4')


if __name__ == '__main__':
    unittest.main()
