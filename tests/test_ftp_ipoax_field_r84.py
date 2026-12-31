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
   and the captured client segments: the SYN passes while the port is lent; the ACKs and the FIN of a running
   transfer pass too (GCV-116, was expectedFailure), only from the accepted connection's source, no new SYN.
No TUN, no radio: sockets on 127.0.0.1, the router's rule 4 called with the captured datagrams.
"""
import cli  # noqa: F401
import ftplib
import io
import json
import os
import socket
import unittest
from unittest import mock

from ax25.ax25_ft.ftp import ftp_server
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


def with_ports(datagram_hex: str, dport: int, src=None):
    """ header, payload of a captured client datagram, its TCP destination port set to the test's data port;
        src (ip, port): the source of the test's real connection (GCV-116: rule 4 knows the connection) """
    header, payload = c.parse_ip(bytes.fromhex(datagram_hex))
    sport = bytes(payload[:2])
    if src is not None:
        header.src, sport = c.ip2int(src[0]), int(src[1]).to_bytes(2, 'big')
    payload = sport + dport.to_bytes(2, 'big') + bytes(payload[4:])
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

    def refused(self, e, port, src=None):
        header, payload = with_ports(e['ip'], port, src)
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

    def running(self):
        """ a data connection taken by the server: (port, client socket, conn, session) """
        segs = client_segments()
        session = self.session()
        port, _r = self.server.passive(session)
        self.assertEqual(self.refused(segs[0], port), '')
        cli_sock = socket.create_connection((srv.HOST, port), timeout=5)
        self.addCleanup(cli_sock.close)
        conn = self.server.take_data(session, wait=3)
        self.assertIsNotNone(conn)
        self.addCleanup(conn.close)
        return port, cli_sock, conn, session

    def test_acks_and_fin_of_a_running_transfer_pass(self):
        """ GCV-116 (was expectedFailure): the accepted connection passes rule 4 after its listener is shut """
        segs = client_segments()
        port, cli_sock, _conn, _session = self.running()
        src = cli_sock.getsockname()
        later = [(e['flags'], self.refused(e, port, src)) for e in segs[1:]]
        self.assertEqual([r for r in later if r[1]], [], 'segments of the running transfer dropped by rule 4')

    def test_others_stay_refused(self):
        """ GCV-116 counter-check: only that connection - another source port, another address, a new SYN """
        segs = client_segments()
        port, cli_sock, _conn, _session = self.running()
        ip, sport = cli_sock.getsockname()
        ack = next(e for e in segs if e['flags'] == ACK)
        self.assertEqual(self.refused(ack, port, (ip, sport)), '')
        self.assertEqual(self.refused(ack, port, (ip, sport + 1 if sport < 65535 else 1)), 'kernel_port_shut')
        self.assertEqual(self.refused(ack, port, ('127.0.0.2', sport)), 'kernel_port_shut')
        self.assertEqual(self.refused(segs[0], port, (ip, sport)), 'kernel_port_shut', 'a new SYN')

    def test_the_end_of_the_transfer_shuts_it(self):
        segs = client_segments()
        port, cli_sock, conn, session = self.running()
        session.data_conn.release()
        ack = next(e for e in segs if e['flags'] == ACK)
        self.assertEqual(self.refused(ack, port, cli_sock.getsockname()), 'kernel_port_shut')



class TestEndOnlyWhenAcked(srv.Base):
    """ GCV-116: the 226 only when the client acknowledged every byte - the field server said 226 for a file the
        client had one window of """
    def data_unsent(self, left: int):
        real = ip_servers.unsent_bytes

        def unsent(sock):
            try:
                mine = sock.getsockname()[1] in self.pasv
            except OSError:
                mine = False
            return left if mine else real(sock)
        p = mock.patch.object(ip_servers, 'unsent_bytes', unsent)
        p.start()
        self.addCleanup(p.stop)

    def test_unacked_bytes_give_426(self):
        self.data_unsent(184)
        with mock.patch.object(ftp_server, 'STALL_S', 0.3):
            ftp = self.client()
            self.login(ftp)
            with self.assertRaises(ftplib.error_temp) as err:
                ftp.retrbinary('RETR big.bin', io.BytesIO().write)
        self.assertTrue(str(err.exception).startswith('426'), err.exception)

    def test_all_acked_gives_226(self):
        self.data_unsent(0)
        ftp = self.client()
        self.login(ftp)
        buf = io.BytesIO()
        self.assertTrue(ftp.retrbinary('RETR big.bin', buf.write).startswith('226'))
        self.assertEqual(buf.getvalue(), self.data)

    def test_without_outq_the_clients_close(self):
        """ no SIOCOUTQ (not Linux): our end of the data, the client's close after it read all """
        self.data_unsent(-1)
        ftp = self.client()
        self.login(ftp)
        buf = io.BytesIO()
        self.assertTrue(ftp.retrbinary('RETR big.bin', buf.write).startswith('226'))
        self.assertTrue(ftp.retrlines('NLST', lambda line: None).startswith('226'))
        self.assertEqual(buf.getvalue(), self.data)


if __name__ == '__main__':
    unittest.main()
