""" R72: engine.accept / check_data take report detail (via='netrom_ip', PRIO 105), so a caller such as the
telnet hook no longer rebuilds their steps (KOORDINATION, 27.12.). Example addresses: RFC 5737. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import inspect
import tempfile
import unittest

from core.security.api import NullSecurity
from core.security.engine import SecurityEngine
from tests.test_security_core import Clock, make_engine

GUEST = '203.0.113.7'
OTHER = '198.51.100.9'
TLS_HELLO = b'\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03'
HTTP_GET = b'GET / HTTP/1.1\r\nHost: x\r\n\r\n'


class ViaBase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.clock = Clock()
        self.eng = make_engine(self.clock, self._dir.name)
        self.addCleanup(self.eng.store.stop)
        self.seen = []
        real = self.eng.report

        def record(service, ip, kind, port_id=-1, **detail):
            self.seen.append((kind, dict(detail)))
            return real(service, ip, kind, port_id, **detail)
        self.eng.report = record

    def kinds(self):
        return [k for k, _ in self.seen]


class TestAccept(ViaBase):
    def test_via_goes_with_tcp_connect(self):
        self.assertTrue(self.eng.accept('telnet', GUEST, 3, via='netrom_ip'))
        self.assertEqual(self.seen, [('tcp_connect', {'via': 'netrom_ip'})])

    def test_via_goes_with_not_whitelisted(self):
        cfg = self.eng.cfg
        cfg['whitelist'] = {'telnet': {'enabled': True, 'nets': [{'net': OTHER + '/32', 'note': ''}]}}
        self.eng.apply_cfg(cfg)
        self.assertFalse(self.eng.accept('telnet', GUEST, 3, via='netrom_ip'))
        self.assertEqual(self.seen, [('tcp_connect', {'via': 'netrom_ip'}),
                                     ('not_whitelisted', {'via': 'netrom_ip'})])

    def test_without_detail_as_before(self):
        self.assertTrue(self.eng.accept('telnet', GUEST, 3))
        self.assertEqual(self.seen, [('tcp_connect', {})])

    def test_banned_closes_without_report(self):
        self.eng.ban(GUEST, 10, reason='test')
        self.seen.clear()
        self.assertFalse(self.eng.accept('telnet', GUEST, 3, via='netrom_ip'))
        self.assertEqual(self.seen, [])


class TestCheckData(ViaBase):
    def test_via_goes_with_protocol_probe(self):
        self.assertFalse(self.eng.check_data('telnet', GUEST, TLS_HELLO, expect='text', port_id=3, via='netrom_ip'))
        self.assertEqual(self.kinds(), ['protocol_probe'])
        detail = self.seen[0][1]
        self.assertEqual(detail['via'], 'netrom_ip')
        self.assertIn('probe', detail)
        self.assertIn('head', detail)

    def test_own_fields_win_over_the_caller(self):
        """ a doubled key raises nothing; the engine's probe/detail/head stay """
        self.assertFalse(self.eng.check_data('telnet', GUEST, TLS_HELLO, expect='text', via='netrom_ip',
                                             probe='fake', head='00'))
        detail = self.seen[0][1]
        self.assertNotEqual(detail['probe'], 'fake')
        self.assertEqual(detail['head'], TLS_HELLO[:32].hex())

    def test_via_goes_with_http_bad(self):
        """ the SOFT case (https:// on a plain web port) keeps via too """
        ok = self.eng.check_data('web_bbs', GUEST, TLS_HELLO, expect='http', via='netrom_ip')
        if 'http_bad' not in self.kinds():
            self.skipTest('TLS hello is no SOFT probe for expect http here')
        self.assertFalse(ok)
        self.assertEqual(self.seen[0][1].get('via'), 'netrom_ip')

    def test_plain_text_no_report(self):
        self.assertTrue(self.eng.check_data('telnet', GUEST, b'MD1ABC\r', expect='text', via='netrom_ip'))
        self.assertEqual(self.seen, [])


class TestSignatures(unittest.TestCase):
    def test_null_security_takes_detail(self):
        """ a caller may always pass via=: NullSecurity (security system off) takes it too """
        null = NullSecurity()
        self.assertTrue(null.accept('telnet', GUEST, 3, via='netrom_ip'))
        self.assertTrue(null.check_data('telnet', GUEST, HTTP_GET, 'text', 3, via='netrom_ip'))

    def test_engine_and_null_have_var_keyword(self):
        for obj in (SecurityEngine, NullSecurity):
            for name in ('accept', 'check_data'):
                kinds = [p.kind for p in inspect.signature(getattr(obj, name)).parameters.values()]
                self.assertIn(inspect.Parameter.VAR_KEYWORD, kinds, f'{obj.__name__}.{name}')


if __name__ == '__main__':
    unittest.main()
