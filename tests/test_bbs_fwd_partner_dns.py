"""Review R19d SOLL 1: the AXIP host name of a forward partner is resolved off the CLI/port thread.
_same_host never calls DNS on a known name; a name never looked up waits at most DNS_WAIT, then the cache counts.
Invented host names and RFC 5737 addresses only."""
import threading
import time
import unittest
from unittest.mock import patch

from bbs import bbs_fwd_partner as fp

HOST = 'box.example.net'
IP = '192.0.2.17'


def _infos(*ips):
    return [(2, 2, 17, '', (ip, 0)) for ip in ips]


class DnsCache(unittest.TestCase):
    def setUp(self):
        with fp._dns_lock:
            fp._dns_cache.clear()
            fp._dns_pending.clear()
            fp._dns_warned.clear()

    def wait_lookups(self):
        for t in list(threading.enumerate()):
            if t.name == 'BBS-AXIP-DNS':
                t.join(2)

    def test_no_dns_on_the_calling_thread(self):
        caller = threading.current_thread()
        seen = []

        def slow(host, port):
            seen.append(threading.current_thread() is caller)
            time.sleep(fp.DNS_WAIT + 0.5)
            return _infos(IP)
        with patch('socket.getaddrinfo', side_effect=slow):
            t0 = time.monotonic()
            self.assertFalse(fp._same_host(HOST, IP))           # slow DNS: no match, bounded wait
            self.assertLess(time.monotonic() - t0, fp.DNS_WAIT + 0.3)
            self.wait_lookups()
            self.assertTrue(fp._same_host(HOST, IP))            # from the cache
            self.assertFalse(fp._same_host(HOST, '198.51.100.3'))
        self.assertEqual(seen, [False])                         # one lookup, in the background

    def test_first_lookup_fast_dns_matches(self):
        with patch('socket.getaddrinfo', return_value=_infos(IP)):
            self.assertTrue(fp._same_host(HOST, IP))            # quick first lookup within DNS_WAIT

    def test_prime_hosts_at_start(self):
        cfgs = {'MD2BBS': {'axip_add': (HOST, 10093)}, 'MD3BBS': {'axip_add': ('203.0.113.5', 10094)},
                'MD4BBS': {'axip_add': ('', 0)}}
        with patch('socket.getaddrinfo', return_value=_infos(IP)) as gai:
            fp.prime_hosts(cfgs)
            self.wait_lookups()
        gai.assert_called_once()                                # IPs and empty entries need no DNS
        self.assertTrue(fp._same_host(HOST, IP))
        self.assertTrue(fp._same_host('203.0.113.5', '203.0.113.5'))

    def test_failed_refresh_keeps_old_ips_and_ttl(self):
        with patch('socket.getaddrinfo', return_value=_infos(IP)):
            fp.resolve_later(HOST)
            self.wait_lookups()
        with patch('socket.getaddrinfo', side_effect=OSError('no dns')) as gai:
            fp.resolve_later(HOST)                              # fresh: no new lookup
            gai.assert_not_called()
            stamp = fp._dns_cache[HOST][1]
            fp.resolve_later(HOST, now=stamp + fp.DNS_TTL + 1)
            self.wait_lookups()
        self.assertTrue(fp._same_host(HOST, IP))                # old IPs still count

    def test_failed_first_lookup_retried_soon(self):
        """ Review P19R S1: no DNS at start must not refuse the partner for 10 min. """
        with patch('socket.getaddrinfo', side_effect=OSError('no dns')), self.assertLogs('PoPT', 'WARNING') as lg:
            fp.resolve_later(HOST)
            self.wait_lookups()
        self.assertIn(HOST, lg.output[0])
        stamp = fp._dns_cache[HOST][1]
        self.assertLessEqual(stamp + fp.DNS_TTL, time.time() + fp.DNS_NEG_TTL)      # due in 30 s, not 10 min
        with patch('socket.getaddrinfo', return_value=_infos(IP)) as gai:
            fp.resolve_later(HOST, now=stamp + fp.DNS_TTL - 1)     # within the 30 s
            gai.assert_not_called()
            fp.resolve_later(HOST, now=stamp + fp.DNS_TTL + 1)
            self.wait_lookups()
        self.assertTrue(fp._same_host(HOST, IP))

    def test_one_warning_per_hour(self):
        with patch('socket.getaddrinfo', side_effect=OSError('no dns')), self.assertLogs('PoPT', 'WARNING') as lg:
            for _ in range(3):
                fp._resolve(HOST)
        self.assertEqual(len(lg.output), 1)

    def test_prime_drops_removed_partners(self):
        with patch('socket.getaddrinfo', return_value=_infos(IP)):
            fp.prime_hosts({'MD2BBS': {'axip_add': (HOST, 10093)}})
            self.wait_lookups()
            fp.prime_hosts({})
        self.assertNotIn(HOST, fp._dns_cache)

    def test_unknown_name_never_matches(self):
        with patch('socket.getaddrinfo', side_effect=OSError('nxdomain')), self.assertLogs('PoPT', 'WARNING'):
            fp._same_host(HOST, IP)
            self.wait_lookups()
            self.assertFalse(fp._same_host(HOST, IP))


if __name__ == '__main__':
    unittest.main()
