"""
Self-test of tests/pop3_spec_fakes.py (POP3 spec 621689c74): runs WITHOUT the POP3 server. Checks the helper
functions computed from the spec rules and the fakes with the real Security API names - not a model of the server.
"""
import inspect
import unittest

from tests import pop3_spec_fakes as F


class SpecHelperTest(unittest.TestCase):
    def test_dot_stuffing(self):
        """ 2.2 / RFC 1939 3: a body line starting with '.' gets an extra '.', end '.' CRLF """
        lines = [b'.', b'..x', b'a.b', b'']
        wire = F.dot_stuff(lines)
        self.assertEqual(wire, b'..\r\n...x\r\na.b\r\n\r\n.\r\n')
        got = F.split_lines(wire)
        self.assertEqual(F.dot_unstuff(got[:-1]), lines)

    def test_octets_before_stuffing(self):
        """ 2.3 Size / item 6: CRLF counted, the stuffed dot not """
        lines = [b'Subject: x', b'', b'.', b'abc']
        self.assertEqual(F.octets(lines), 10 + 2 + 0 + 2 + 1 + 2 + 3 + 2)
        self.assertEqual(F.octets([]), 0)

    def test_to_crlf_and_all_crlf(self):
        """ 2.3 Body: CR / LF / CRLF -> CRLF """
        self.assertEqual(F.to_crlf(b'a\rb\nc\r\nd'), b'a\r\nb\r\nc\r\nd')
        self.assertTrue(F.all_crlf(b'a\r\nb\r\n'))
        self.assertFalse(F.all_crlf(b'a\nb\r\n'))
        self.assertFalse(F.all_crlf(b'a\rb\r\n'))

    def test_take_multiline(self):
        first, body, rest = F.take_multiline([b'+OK 2 octets', b'..', b'x', b'.', b'+OK'])
        self.assertEqual((first, body, rest), (b'+OK 2 octets', [b'.', b'x'], [b'+OK']))
        with self.assertRaises(ValueError):
            F.take_multiline([b'-ERR no'])
        with self.assertRaises(ValueError):
            F.take_multiline([b'+OK', b'x'])

    def test_split_message_unfolds(self):
        headers, body = F.split_message([b'Subject: =?UTF-8?Q?a?=', b' =?UTF-8?Q?b?=', b'To: MD1XYZ <x>', b'',
                                         b'body'])
        self.assertEqual(F.header_values(headers, 'subject'), [b'=?UTF-8?Q?a?= =?UTF-8?Q?b?='])
        self.assertEqual(F.header_values(headers, 'To'), [b'MD1XYZ <x>'])
        self.assertEqual(body, [b'body'])

    def test_strip_ctl(self):
        """ 2.3 M5: TAB -> space, < 0x20 and 0x7F removed, also in pure ASCII """
        self.assertEqual(F.strip_ctl('x\r\nReply-To: a@b'), 'xReply-To: a@b')
        self.assertEqual(F.strip_ctl('a\tb\x00c\x1bd\x7fe'), 'a bcde')

    def test_unflow(self):
        """ 2.3 / RFC 3676: soft break = trailing space; the signature line stays """
        self.assertEqual(F.unflow([b'aaa ', b'bbb', b'-- ', b'sig']), [b'aaa bbb', b'-- ', b'sig'])

    def test_local_forms_table(self):
        """ item 38 (6.11, 273 S2): the table itself agrees with the stdlib (one entry per form) """
        forms = dict(F.LOCAL_FORMS)
        for ip in ('127.0.0.1', '127.5.6.7', '::1', '::ffff:127.0.0.1'):
            self.assertIs(forms[ip], True, ip)
        for ip, local in F.LOCAL_FORMS:
            self.assertEqual(F.ref_is_local(ip), local, ip)
            self.assertFalse(ip.startswith('10.'), 'project rule: RFC 5737 addresses, not 10.x')

    def test_expected_uidl_and_mime(self):
        """ 3.3 UIDL limit 70; 2.3 mime list """
        self.assertEqual(F.expected_uidl('4711_MD2BBS', 3), '4711_MD2BBS')
        self.assertEqual(F.expected_uidl('B' * 71, 9), 'M9')
        self.assertEqual(F.expected_uidl('B' * 70, 9), 'B' * 70)
        self.assertEqual(F.expected_mime('x.JPG'), 'image/jpeg')
        self.assertEqual(F.expected_mime('a.exe'), F.OCTET)
        self.assertEqual(F.expected_mime('a.html'), F.OCTET)

    def test_cfg_defaults_and_ports(self):
        """ section 9 keys; test ports only 10093+n """
        cfg = F.pop3_cfg()
        for key in ('on', 'bind', 'port', 'tls_cert', 'tls_key', 'allow_plain', 'dele_mode', 'max_conn',
                    'max_conn_ip', 'max_msgs', 'max_size', 'idle_auth', 'idle_trans'):
            self.assertIn(key, cfg)
        self.assertEqual(cfg['bind'], '127.0.0.1')
        self.assertIs(cfg['allow_plain'], False)
        self.assertIn(cfg['port'], F.PORT_POOL)
        for port in F.PORT_POOL:
            self.assertGreaterEqual(port, 10094)
        self.assertEqual(len(set(F.PORT_POOL)), len(F.PORT_POOL))

    def test_free_port_skips_taken(self):
        """ TESTWACHE-70 Gegenprobe: a port another slot holds is skipped; a port is handed out once """
        import socket
        first = F.free_port()
        blockers = []
        try:
            for port in F.PORT_POOL:                    # hold the next candidates as another slot would
                if port != first and F.port_free(port) and len(blockers) < 3:
                    b = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    b.bind(('127.0.0.1', port))
                    b.listen(1)
                    blockers.append(b)
            held = {b.getsockname()[1] for b in blockers}
            got = {F.free_port() for _ in range(3)}
            self.assertFalse(got & held, (got, held))
            self.assertNotIn(first, got)
            self.assertTrue(got <= set(F.PORT_POOL))
        finally:
            for b in blockers:
                b.close()

    def test_module_built_is_safe(self):
        """ find_spec of a missing parent package raises - the helper answers False instead """
        self.assertFalse(F.module_built('bbs.no_such_pkg_r57.pop3_session'))
        self.assertTrue(F.module_built('unittest'))


class FakeTimerTest(unittest.TestCase):
    def test_timer_runs_only_when_due(self):
        clock = F.FakeClock()
        timer = F.FakeTimer(clock)
        hits = []
        timer.call_later(1.0, hits.append, 'a')
        h = timer.call_later(0.5, hits.append, 'b')
        h.cancel()
        timer.advance(0.95)
        self.assertEqual(hits, [])
        timer.advance(0.1)
        self.assertEqual(hits, ['a'])


class FakeSecurityTest(unittest.TestCase):
    def test_same_names_and_signatures_as_api(self):
        """ the fake must not invent API names: every public service method exists in core.security.api """
        from core.security.api import NullSecurity
        for name in ('register_service', 'unregister_service', 'allow', 'allow_tx', 'accept', 'check_data',
                     'report', 'count', 'audit', 'register_check', 'login_wait', 'login_wait_ip', 'is_active',
                     'is_whitelisted', 'is_protected', 'notice'):
            self.assertTrue(hasattr(NullSecurity, name), name)
            self.assertTrue(hasattr(F.FakeSecurity, name), name)
        real = inspect.signature(NullSecurity.check_data)
        fake = inspect.signature(F.FakeSecurity.check_data)
        self.assertEqual(list(real.parameters), list(fake.parameters))
        from core.security.engine import SecurityEngine
        for name in ('report', 'audit', 'login_wait', 'login_wait_ip', 'accept', 'register_service'):
            self.assertEqual(list(inspect.signature(getattr(SecurityEngine, name)).parameters),
                             list(inspect.signature(getattr(F.FakeSecurity, name)).parameters), name)

    def test_brake_maps_mail_services_to_group(self):
        """ 6.3 / 6.13 point 4 (SECURITY>BBS-55): report('pop3', ..., call) raises login_wait('mail', call) """
        sec = F.FakeSecurity(free_call=2, free_ip=2)
        for _ in range(3):
            sec.report('pop3', F.FOREIGN_IP, 'login_fail', call='MD1XYZ', attempt=1, reason='password')
        self.assertGreater(sec.login_wait('mail', 'MD1XYZ'), 0)
        self.assertGreater(sec.login_wait('nntp', 'MD1XYZ-3'), 0)       # same group, base call
        self.assertEqual(sec.login_wait('telnet', 'MD1XYZ'), 0)
        self.assertGreater(sec.login_wait_ip('pop3', F.FOREIGN_IP), 0)
        self.assertEqual(sec.login_wait_ip('nntp', F.FOREIGN_IP), 0)      # per address per service

    def test_protect_list_never_waits(self):
        sec = F.FakeSecurity(free_ip=1)
        sec.protect.add(F.LOCAL_IP)
        for _ in range(5):
            sec.report('pop3', F.LOCAL_IP, 'login_fail', call='MD1XYZ')
        self.assertEqual(sec.login_wait_ip('pop3', F.LOCAL_IP), 0.0)

    def test_raise_on_and_ban(self):
        sec = F.FakeSecurity()
        sec.raise_on.add('allow')
        with self.assertRaises(F.StubDown):
            sec.allow('pop3', F.LOCAL_IP)
        sec.raise_on.clear()
        sec.ban('192.0.2.1')
        self.assertFalse(sec.allow('pop3', '::ffff:192.0.2.1'))
        self.assertFalse(sec.accept('pop3', '192.0.2.1'))

    def test_probe_detection(self):
        sec = F.FakeSecurity()
        self.assertFalse(sec.check_data('pop3', F.FOREIGN_IP, b'GET / HTTP/1.1\r\n', expect='text'))
        self.assertFalse(sec.check_data('pop3', F.FOREIGN_IP, b'\x16\x03\x01\x02\x00', expect='text'))
        self.assertTrue(sec.check_data('pop3', F.FOREIGN_IP, b'CAPA\r\n', expect='text'))
        self.assertEqual(len(sec.reports_of('protocol_probe')), 2)


class FakeDbTest(unittest.TestCase):
    def test_real_db_rows_and_failure_switch(self):
        db = F.make_bbs_db()
        mid = F.add_pn(db, '4711_MD2BBS')
        self.assertEqual(F.pn_row(db, '4711_MD2BBS')['MSGID'], mid)
        rows = db.bbs_get_pn_msg_Tab_by_call(F.USER)
        self.assertEqual(len(rows), 1)
        db.fail_all = True
        with self.assertRaises(F.StubDown):
            db.bbs_get_pn_msg_Tab_by_call(F.USER)


class LogCaptureTest(unittest.TestCase):
    def test_captures_popt_logger(self):
        import logging
        with F.LogCapture() as cap:
            logging.getLogger('PoPT').debug('pop3 test line %s', 'x')
        self.assertTrue(any('pop3 test line x' in t for t in cap.texts()))


if __name__ == '__main__':
    unittest.main()
