"""POP3 messages from PN rows, addresses, config, security wrapper (KOORDINATION>BBS-126, bbs_pop3.md 2.3, 6).
Own tests of DEV-BBS. Invented calls, RFC 5737 addresses."""
import email
import email.policy
import unittest

from bbs.mail_server import maildrop as md
from bbs.mail_server import mail_net
from bbs.mail_server.mail_security import MailSecurity, REFUSE
from cfg.mail_srv_cfg import getNew_mail_srv_cfg, normalize_mail_srv_cfg
from pop3_fakes import row


def parse(data: bytes):
    return email.message_from_bytes(data, policy=email.policy.default)


class TestRender(unittest.TestCase):
    def render(self, **kw):
        return md.render(row(1, kw.pop('bid', '4711_MD2BBS'), **kw), 'MD1BOX', 'MD1BOX.#NRW.DEU.EU',
                         attachments=kw.pop('files', ()) if 'files' in kw else ())

    def test_headers(self):
        data = self.render()
        msg = parse(data)
        self.assertEqual(msg['Message-ID'], '<4711_MD2BBS@MD1BOX.popt.invalid>')
        self.assertEqual(msg['Return-Path'], '<MD2ABC@MD2BBS.#NRW.DEU.EU>')
        self.assertIn('MD2ABC@MD2BBS.#NRW.DEU.EU', msg['From'])
        self.assertIn('MD1XYZ@MD1BOX.#NRW.DEU.EU', msg['To'])
        self.assertEqual(msg['X-BBS-BID'], '4711_MD2BBS')
        self.assertEqual(msg['X-BBS-Type'], 'P')
        self.assertEqual(msg['X-BBS-Path'], 'R:261225/0958 @:MD2BBS.#NRW.DEU.EU')
        self.assertEqual(msg['Content-Type'].params.get('format'), 'flowed')
        self.assertIn(b'Content-Type: text/plain; charset=UTF-8; format=flowed\r\n', data)
        self.assertIn('2026', msg['Date'])
        self.assertNotIn(b'\n', data.replace(b'\r\n', b''))

    def test_header_injection(self):
        data = self.render(subject=b'x\r\nReply-To: a@b', sender='MD2\x1bABC', header=b'R:1\rX-Evil: 1')
        head = data.split(b'\r\n\r\n')[0]
        self.assertEqual(head.count(b'Subject:'), 1)
        self.assertNotIn(b'\r\nReply-To:', head)
        self.assertNotIn(b'\r\nX-Evil', head)
        self.assertNotIn(b'\x1b', head)
        self.assertEqual(parse(data)['Reply-To'], None)

    def test_umlauts(self):
        for raw in ('Grüße'.encode('utf-8'), 'Grüße'.encode('cp1252'), 'Grüße'.encode('latin-1'),
                    'Grüße'.encode('cp437')):
            msg = parse(self.render(subject=raw, msg=raw + b'\n'))
            self.assertEqual(msg['Subject'], 'Grüße', raw)
            self.assertIn('Grüße', msg.get_content(), raw)

    def test_subject_rfc2047(self):
        data = self.render(subject='Grüße'.encode('utf-8'))
        self.assertIn(b'Subject: =?utf-8?', data)

    def test_flowed(self):
        long = ('wort ' * 40).strip().encode()
        data = self.render(msg=b'kurz\n' + long + b'\n')
        body = data.split(b'\r\n\r\n', 1)[1].split(b'\r\n')
        self.assertEqual(body[0], b'kurz')
        self.assertTrue(all(len(line) <= 79 for line in body))
        self.assertTrue(body[1].endswith(b' '))             # soft break
        joined = b''.join(line for line in body[1:] if line)
        self.assertEqual(joined, long)

    def test_flowed_no_line_over_998(self):
        data = self.render(msg=b'x' * 3000 + b'\n')
        self.assertTrue(all(len(line) <= 998 for line in data.split(b'\r\n')))

    def test_space_stuffing(self):
        data = self.render(msg=b'From here\n lead\n')
        body = data.split(b'\r\n\r\n', 1)[1]
        self.assertIn(b'\r\n From here\r\n', b'\r\n' + body)
        self.assertIn(b'\r\n  lead\r\n', body if body.startswith(b'\r\n') else b'\r\n' + body)

    def test_uidl(self):
        self.assertEqual(md.uidl('4711_MD2BBS', 3), '4711_MD2BBS')
        self.assertEqual(md.uidl('B' * 71, 3), 'M3')
        self.assertEqual(md.uidl('a b', 9), 'M9')
        self.assertEqual(md.uidl('', 9), 'M9')

    def test_attachment(self):
        data = md.render(row(1, '1_X'), 'MD1BOX', 'MD1BOX', attachments=[('../../etc/passwd', b'abc'),
                                                                        ('a\x1bb.exe', b'\x00\x01')])
        msg = parse(data)
        self.assertTrue(msg.is_multipart())
        parts = list(msg.iter_attachments())
        self.assertEqual([p.get_filename() for p in parts], ['passwd', 'ab.exe'])
        self.assertEqual([p.get_content_type() for p in parts], ['application/octet-stream'] * 2)
        self.assertEqual(parts[0].get_content(), b'abc')

    def test_boundary_not_guessable(self):
        """ SECURITY-278 K4: a radio mail text with a boundary line fakes no part; the key is random """
        from unittest import mock
        files = [('a.txt', b'abc')]
        fake = b'Hallo\n--=_popt_1_1\nContent-Type: text/plain\n\nfalsch\n--=_popt_1_1\n'
        msg = parse(md.render(row(1, '1_X', msg=fake), 'MD1BOX', 'MD1BOX', attachments=files))
        self.assertEqual([p.get_filename() for p in msg.iter_attachments()], ['a.txt'])
        self.assertEqual(len(list(msg.iter_parts())), 2)
        one = md.render(row(1, '1_X'), 'MD1BOX', 'MD1BOX', attachments=files)
        self.assertNotEqual(one, md.render(row(1, '1_X'), 'MD1BOX', 'MD1BOX', attachments=files))
        same = md.render(row(1, '1_X'), 'MD1BOX', 'MD1BOX', attachments=files, boundary_key='k' * 24)
        self.assertEqual(same, md.render(row(1, '1_X'), 'MD1BOX', 'MD1BOX', attachments=files, boundary_key='k' * 24))
        # the key a mail text happens to contain is never used: a new random one
        text = b'--=_popt_' + b'b' * 24 + b'_1\n'
        with mock.patch.object(md.secrets, 'token_hex', side_effect=['c' * 24]):
            data = md.render(row(1, '1_X', msg=text), 'MD1BOX', 'MD1BOX', attachments=files, boundary_key='b' * 24)
        self.assertIn(b'boundary="=_popt_' + b'c' * 24 + b'_1"', data)

    @unittest.skipUnless(hasattr(__import__('os'), 'getuid'), 'file owners')
    def test_tls_key_owner(self):
        """ SECURITY-278 K6: a key of another owner (also 0600) gives no STLS, as setup_check """
        import os
        import tempfile
        from unittest import mock
        from bbs.mail_server import mail_tls
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, folder, True)
        cert, key = os.path.join(folder, 'c.pem'), os.path.join(folder, 'k.pem')
        for path in (cert, key):
            with open(path, 'w') as file:
                file.write('x')
        os.chmod(key, 0o600)
        self.assertEqual(mail_tls.tls_problem(cert, key), '')
        with mock.patch.object(mail_tls.os, 'getuid', return_value=os.stat(key).st_uid + 1):
            self.assertEqual(mail_tls.tls_problem(cert, key), 'tls_key_owner')
            self.assertEqual(mail_tls.tls_context(cert, key), (None, 'tls_key_owner'))
        link = os.path.join(folder, 'link.pem')
        os.symlink(key, link)
        self.assertEqual(mail_tls.tls_problem(cert, link), '')     # a key link of a certificate tool

    def test_mime_types_fixed_list(self):
        self.assertEqual(md.mime_type('a.JPG'), 'image/jpeg')
        self.assertEqual(md.mime_type('a.html'), 'application/octet-stream')
        self.assertEqual(md.attach_name(''), 'attachment.bin')

    def test_size_limit(self):
        big = md.render(row(1, '1_X'), 'MD1BOX', 'MD1BOX', attachments=[('f.zip', b'z' * 200000)],
                        max_size=64 * 1024)
        self.assertLessEqual(len(big), 64 * 1024)
        self.assertIn(md.TOO_LARGE_NOTE.encode(), big)
        text = md.render(row(1, '1_X', msg=b'zeile\n' * 30000), 'MD1BOX', 'MD1BOX', max_size=64 * 1024)
        self.assertLessEqual(len(text), 64 * 1024)
        self.assertIn(md.TEXT_CUT_NOTE.encode(), text)

    def test_dot_stuff_and_top(self):
        self.assertEqual(md.dot_stuff(b'a\r\n.\r\n..b\r\n'), b'a\r\n..\r\n...b\r\n.\r\n')
        self.assertEqual(md.top_lines(b'H: 1\r\n\r\nl1\r\nl2\r\n', 1), b'H: 1\r\n\r\nl1\r\n')

    def test_broken_time_no_date(self):
        msg = parse(md.render(row(1, '1_X', time='kaputt')[:10] + ('kaputt',), 'MD1BOX', 'MD1BOX'))
        self.assertIsNone(msg['Date'])


class TestNet(unittest.TestCase):
    def test_local_forms(self):
        for ip in ('127.0.0.1', '127.5.6.7', '::1', '::ffff:127.0.0.1'):
            self.assertTrue(mail_net.is_local(ip), ip)
        for ip in ('10.0.0.1', '::ffff:10.0.0.1', '192.0.2.1', '', 'murks'):
            self.assertFalse(mail_net.is_local(ip), ip)
        self.assertTrue(mail_net.is_local_bind('localhost'))
        self.assertTrue(mail_net.is_all_bind('0.0.0.0'))


class TestCfg(unittest.TestCase):
    def test_defaults(self):
        cfg = getNew_mail_srv_cfg()['pop3']
        self.assertFalse(cfg['on'])
        self.assertEqual(cfg['bind'], '127.0.0.1')
        self.assertEqual(cfg['port'], 0)
        self.assertEqual(cfg['dele_mode'], 'trash')

    def test_normalize(self):
        cfg = normalize_mail_srv_cfg({'pop3': {'on': 'yes', 'port': 99999, 'max_conn': True, 'evil': 1,
                                               'dele_mode': 'hard', 'bind': ''}, 'x': {}})
        self.assertEqual(set(cfg), {'pop3', 'nntp', 'smtp'})       # SMTP since R70 (PRIO 102)
        pop = cfg['pop3']
        self.assertFalse(pop['on'])
        self.assertEqual(pop['port'], 65535)
        self.assertEqual(pop['max_conn'], 8)
        self.assertEqual(pop['dele_mode'], 'trash')
        self.assertEqual(pop['bind'], '127.0.0.1')
        self.assertNotIn('evil', pop)
        self.assertEqual(normalize_mail_srv_cfg(None), getNew_mail_srv_cfg())

    def test_local_only_lists(self):
        from cfg.schema import LOCAL_FIELDS, LOCAL_ONLY_SECTIONS
        self.assertIn('bbs_mail_servers', LOCAL_ONLY_SECTIONS)
        self.assertIn('allow_plain', LOCAL_FIELDS['bbs_mail_servers'])

    def test_popt_cfg(self):
        from cfg.popt_config import POPT_CFG
        self.assertEqual(POPT_CFG.get_CFG_mail_srv(), normalize_mail_srv_cfg(POPT_CFG.get_CFG_mail_srv()))


class _Sec:
    """ a security system with the API names, every call recorded; raise: names that raise """

    active = True

    def __init__(self, raise_=(), wait=0.0, wait_ip=0.0, on=True):
        self.calls = []
        self.raise_ = set(raise_)
        self.wait, self.wait_ip, self.on = wait, wait_ip, on

    def __getattr__(self, name):
        def fnc(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            if name in self.raise_:
                raise RuntimeError(name)
            return {'login_wait': self.wait, 'login_wait_ip': self.wait_ip, 'is_active': self.on}.get(name, True)
        return fnc


class TestMailSecurity(unittest.TestCase):
    def test_waits_group_and_address(self):
        sec = _Sec(wait=3.0, wait_ip=1.0)
        ms = MailSecurity('pop3', get_security=lambda: sec)
        self.assertEqual(ms.login_wait('192.0.2.1', 'md1xyz'), 3.0)
        names = [(c[0], c[1][:2]) for c in sec.calls if c[0].startswith('login_wait')]
        self.assertEqual(names, [('login_wait', ('mail', 'MD1XYZ')), ('login_wait_ip', ('pop3', '192.0.2.1'))])

    def test_fail_closed(self):
        for name in ('accept', 'check_data', 'allow', 'allow_tx', 'login_wait', 'login_wait_ip', 'is_active'):
            ms = MailSecurity('pop3', get_security=lambda n=name: _Sec(raise_={n}))
            with self.assertLogs('PoPT', 'ERROR'):
                if name in ('accept',):
                    self.assertFalse(ms.admit('192.0.2.1'))
                elif name == 'check_data':
                    self.assertFalse(ms.check_first('192.0.2.1', b'USER x\r\n'))
                elif name == 'allow':
                    self.assertFalse(ms.allowed_rx('192.0.2.1'))
                elif name == 'allow_tx':
                    self.assertFalse(ms.allowed_tx('192.0.2.1'))
                elif name == 'is_active':
                    self.assertFalse(ms.admit('192.0.2.1'))
                else:
                    self.assertIs(ms.login_wait('192.0.2.1', 'MD1XYZ'), REFUSE)

    def test_password_never_to_check_data(self):
        """ BBS-140 (SECURITY-280 S4): a PASS line as the first line gives only the keyword to check_data """
        from bbs.mail_server.mail_security import first_sample
        for line, want in ((b'PASS geheim-beispiel\r\n', b'PASS'), (b'pass  geheim beispiel\n', b'PASS'),
                           (b'AUTHINFO PASS geheim-beispiel\r\n', b'AUTHINFO PASS'),
                           (b'AUTH PLAIN AGdlaGVpbQ==\r\n', b'AUTH'), (b'PASS\tgeheim\r\n', b'PASS'),
                           (b'USER MD1XYZ\r\n', b'USER MD1XYZ\r\n'), (b'GET / HTTP/1.1\r\n', b'GET / HTTP/1.1\r\n')):
            self.assertEqual(first_sample(line), want, line)
        sec = _Sec()
        ms = MailSecurity('pop3', get_security=lambda: sec)
        ms.check_first('192.0.2.1', b'PASS geheim-beispiel\r\n')
        sent = [c for c in sec.calls if c[0] == 'check_data']
        self.assertEqual(len(sent), 1)
        self.assertNotIn(b'geheim', b' '.join(a for a in sent[0][1] if isinstance(a, bytes)))

    def test_get_security_raises(self):
        def broken():
            raise RuntimeError('x')
        ms = MailSecurity('pop3', get_security=broken)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertFalse(ms.admit('192.0.2.1'))
            self.assertIs(ms.login_wait('192.0.2.1', 'MD1XYZ'), REFUSE)

    def test_own_faillock_without_system(self):
        clock = [1000.0]
        ms = MailSecurity('pop3', clock=lambda: clock[0], get_security=lambda: _Sec(on=False))
        for n in range(5):
            self.assertEqual(ms.login_wait('192.0.2.1', 'MD1XYZ'), 0.0, n)
            ms.login_fail('192.0.2.1', 'MD1XYZ', 'password')
        self.assertGreater(ms.login_wait('192.0.2.1', 'MD1XYZ'), 0)
        self.assertGreater(ms.login_wait('192.0.2.99', 'MD1XYZ'), 0)       # the call is locked too
        self.assertFalse(ms.admit('192.0.2.1'))
        clock[0] += 601
        self.assertEqual(ms.login_wait('192.0.2.1', 'MD1XYZ'), 0.0)

    def test_active_system_own_lock_only_counts(self):
        sec = _Sec()
        ms = MailSecurity('pop3', get_security=lambda: sec)
        for _ in range(6):
            ms.login_fail('192.0.2.1', 'MD1XYZ', 'password')
        self.assertTrue(ms.admit('192.0.2.1'))
        reports = [c for c in sec.calls if c[0] == 'report']
        self.assertEqual(len(reports), 6)
        self.assertEqual(reports[0][1][:3], ('pop3', '192.0.2.1', 'login_fail'))
        self.assertEqual(reports[0][2]['reason'], 'password')

    def test_audit_also_when_off(self):
        sec = _Sec(on=False)
        MailSecurity('pop3', get_security=lambda: sec).audit('dele', call='MD1XYZ', count=2)
        self.assertEqual([c[0] for c in sec.calls if c[0] == 'audit'], ['audit'])

    def test_mapped_ip(self):
        sec = _Sec()
        MailSecurity('pop3', get_security=lambda: sec).report('::ffff:192.0.2.7', 'login_ok')
        self.assertEqual([c[1][1] for c in sec.calls if c[0] == 'report'], ['192.0.2.7'])


if __name__ == '__main__':
    unittest.main()
