"""PRIO 102 (R70): the SMTP submission server of the BBS, base server without attachments (doc/protokolle/bbs_smtp.md,
review SECURITY>BBS-65). Own tests of DEV-BBS: the address allow list (SOLL 1), the raw limits before the parser
(SOLL 2), STARTTLS input dropped (SOLL 3), the authzid (SOLL 4), only CRLF.CRLF ends DATA (SOLL 5), the day limits
per stored mail (SOLL 6), the session commands and states, the acceptance through submit_user_msg, the manager and
a real socket on 127.0.0.1:10093+n with Python's smtplib. Invented calls (MD<n>xxx), no network beyond loopback."""
import base64
import smtplib
import unittest
from email.message import EmailMessage
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401
from bbs.mail_server import mail_submit as ms
from bbs.mail_server import smtp_session as ss
from bbs.mail_server.smtp_conn import SmtpConn
from cfg.mail_srv_cfg import check_smtp, getNew_smtp_cfg, normalize_mail_srv_cfg
from pop3_fakes import FakeAuth, FakeSec

PW = 'geheim-beispiel'
CALL = 'MD1XYZ'


def b64(text) -> str:
    return base64.b64encode(text if isinstance(text, bytes) else text.encode()).decode()


class FakeBBS:
    def __init__(self, dists=('WW',)):
        self.cfg = {'user': 'MD1BOX', 'web_bl_dist': list(dists)}
        self.sent = []
        self.refuse = set()

    def get_pms_cfg(self):
        return self.cfg

    def check_address(self, typ, to, at=''):
        return {'ok': to != 'MD9BAD'}

    def submit_user_msg(self, sender, typ, to, at, subject, body, max_bytes=None, src=''):
        if to in self.refuse:
            return {'ok': False, 'text_key': 'bbs_err_store'}
        self.sent.append((sender, typ, to, at, subject, body, src))
        return {'ok': True, 'mid': len(self.sent)}


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


def world(cfg=None, rights=('SP', 'SB'), tls=False, dists=('WW',)):
    bbs = FakeBBS(dists)
    clock = Clock()
    cfg = dict(getNew_smtp_cfg(), **(cfg or {}))
    sub = ms.Submitter(lambda: bbs, lambda: None, cfg, counter=ms.DayCounter(clock), rights=lambda call: rights)
    ctx = ss.SmtpContext(FakeSec(), FakeAuth({CALL: (PW, True)}), sub, cfg, clock=clock)
    if tls:
        ctx.ssl = object()
    return ctx, bbs


def say(s, text: str):
    return s.handle(text.encode() + b'\r\n')


def code(reply) -> bytes:
    return reply.data[:3]


def logged_in(ctx, ip='127.0.0.1'):
    s = ss.SmtpSession(ctx, ip)
    assert code(say(s, 'EHLO client.invalid')) == b'250'
    reply = say(s, 'AUTH PLAIN ' + b64(f'\0{CALL}\0{PW}'))
    assert code(reply) == b'235', reply
    return s


def send(s, rcpts, body: bytes):
    assert code(say(s, f'MAIL FROM:<{CALL}@MD1BOX>')) == b'250'
    for r in rcpts:
        say(s, f'RCPT TO:<{r}>')
    assert code(say(s, 'DATA')) == b'354'
    reply = None
    for line in body.split(b'\r\n')[:-1] if body.endswith(b'\r\n') else body.split(b'\r\n'):
        reply = s.handle((b'.' + line if line.startswith(b'.') else line) + b'\r\n')
        assert reply.data == b'', reply
    return s.handle(b'.\r\n')


MAIL = b'Subject: Hallo\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nZeile 1\r\n.Punkt\r\n'


class Addresses(unittest.TestCase):
    def test_allow_list_refuses_every_other_form(self):
        for bad in ('name@example.org', '<a%b@MD2BBS>', '<a!b>', '<@a:b@MD2BBS>', '<"md2abc"@MD2BBS>',
                    '<md2abc(x)@MD2BBS>', '<md2 abc@MD2BBS>', '<md2abc@[10.0.0.1]>', '<>', '<<md2abc>>',
                    '<md2abc@>', '<MD2ABC@MD2BBS..EU>', '<mä@MD2BBS>', '<MD2ABC\0@MD2BBS>',
                    '<MD2ABC@' + 'A' * 41 + '>', '<TOOLONGRUB@WW>'):
            with self.subTest(bad):
                p = ms.parse_path(bad)
                self.assertTrue(p is None or p == ('', ''), p)

    def test_forms(self):
        self.assertEqual(ms.parse_path('<md2abc@md2bbs.#nrw.deu.eu>'), ('MD2ABC', 'MD2BBS.#NRW.DEU.EU'))
        self.assertEqual(ms.classify('MD2ABC', 'MD2BBS.NRW.DEU.EU', ()).typ, 'P')
        self.assertEqual(ms.classify('MD2ABC', '', ()).typ, 'P')
        self.assertEqual(ms.classify('AMSAT', 'WW', ['WW']), ms.Rcpt('B', 'AMSAT', 'WW', 'AMSAT@WW'))
        for local, domain, status in (('MD2ABC', 'EXAMPLE.ORG', '5.7.1'), ('MD2ABC', '#NRW.EU', '5.7.1'),
                                      ('AMSAT', '', '5.1.3'), ('AMSAT', 'WW.EU', '5.7.1'), ('AMSAT', 'EU', '5.7.1')):
            with self.subTest(local=local, domain=domain), self.assertRaises(ms.Refused) as ref:
                ms.classify(local, domain, ['WW'])
            self.assertEqual(ref.exception.status, status)

    def test_packet_lookalike_only_into_the_packet_net(self):
        """ documented edge case of SOLL 1: a valid packet address that looks like a domain """
        self.assertEqual(ms.parse_path('<A1B@A1B.EXAMPLE.COM>'), ('A1B', 'A1B.EXAMPLE.COM'))
        self.assertEqual(ms.classify('A1B', 'A1B.EXAMPLE.COM', ()).typ, 'P')


class Raw(unittest.TestCase):
    def test_limits_before_the_parser(self):
        for lines, word in (([b'X' * 999], 'long_line'), ([b'H%d: x' % i for i in range(101)], 'headers'),
                            ([b'Subject: x'] + [b' ' + b'y' * 900] * 5, 'header_long')):
            with self.subTest(word):
                raw = ms.RawLimits(2 * 1024 * 1024)
                for line in lines:
                    raw.add(line)
                self.assertEqual(raw.problem, word)

    def test_parts_counted(self):
        raw = ms.RawLimits(2 * 1024 * 1024)
        raw.add(b'Content-Type: multipart/mixed; boundary="B1"')
        raw.add(b'')
        for _ in range(ms.PARTS_MAX + 1):
            raw.add(b'--B1')
        self.assertEqual(raw.problem, 'parts')
        text = ms.RawLimits(2 * 1024 * 1024)
        for line in (b'Subject: x', b'', *([b'----------'] * 50)):
            text.add(line)
        self.assertEqual(text.problem, '')                     # dash lines are no boundaries

    def test_part_heads_limited(self):
        """ SECURITY>BBS-66 SOLL 2: the head of every MIME part has the limits of the mail head """
        def mail(part_head):
            raw = ms.RawLimits(16 * 1024 * 1024)
            for line in (b'Content-Type: multipart/mixed; boundary="B1"', b'', b'--B1', *part_head, b'', b'x'):
                raw.add(line)
            return raw.problem
        self.assertEqual(mail([b'Content-Type: text/plain']), '')
        self.assertEqual(mail([b'Content-Type: text/plain;'] + [b' a=' + b'b' * 900] * 1200), 'header_long')
        self.assertEqual(mail([b'X-H%d: x' % n for n in range(ms.HEADERS_MAX + 1)]), 'headers')
        many = []
        for n in range(ms.PARTS_MAX - 1):               # every part head fits, all together are too big
            many += [b'--B1'] + [b'X-%d: ' % k + b'y' * 900 for k in range(4)] + [b'']
        self.assertEqual(mail(many), 'header_long')

    def test_boundary_words_in_text_ignored(self):
        """ KANN 2: 'boundary=' in the text of a plain mail is no boundary """
        raw = ms.RawLimits(2 * 1024 * 1024)
        for line in (b'Subject: MIME', b'', *[b'boundary="X%d"' % n for n in range(10)]):
            raw.add(line)
        self.assertEqual(raw.problem, '')

    def test_size_keeps_counting_but_drops(self):
        raw = ms.RawLimits(64 * 1024)
        for _ in range(100):
            raw.add(b'x' * 900)
        self.assertEqual(raw.problem, 'size')
        self.assertEqual(raw.lines, [])


class Message(unittest.TestCase):
    def mail(self, **kw):
        msg = EmailMessage()
        msg['Subject'] = kw.get('subject', 'Grüße')
        msg.set_content(kw.get('text', 'Hallo äöü\n'))
        if kw.get('html'):
            msg.add_alternative('<p>Hallo</p>', subtype='html')
        if kw.get('attach'):
            msg.add_attachment(b'\x00\x01', maintype='application', subtype='octet-stream', filename='a.bin')
        return bytes(msg)

    def test_plain_and_alternative(self):
        self.assertEqual(ms.parse_message(self.mail()), ('Grüße', 'Hallo äöü\n'))
        self.assertEqual(ms.parse_message(self.mail(html=True))[1], 'Hallo äöü\n')

    def test_html_only_and_attachment_refused(self):
        html = b'Subject: x\r\nContent-Type: text/html\r\n\r\n<p>x</p>\r\n'
        with self.assertRaises(ms.Refused) as ref:
            ms.parse_message(html)
        self.assertEqual(ref.exception.status, '5.6.1')
        with self.assertRaises(ms.Refused) as ref:
            ms.parse_message(self.mail(attach=True))
        self.assertEqual(ref.exception.status, '5.7.0')

    def test_bad_charset_and_encoding_554(self):
        for raw in (b'Subject: x\r\nContent-Type: text/plain; charset=x-nonsense\r\n\r\nabc\r\n',
                    b'Subject: x\r\nContent-Type: text/plain\r\nContent-Transfer-Encoding: base64\r\n\r\n!!!!\r\n'):
            with self.subTest(raw[:60]):
                try:
                    out = ms.parse_message(raw)
                except ms.Refused as ref:
                    self.assertEqual(ref.code, '554')
                else:
                    self.assertIsInstance(out[1], str)          # the parser may read it leniently: never a crash

    def test_flowed(self):
        raw = (b'Subject: x\r\nContent-Type: text/plain; format=flowed; delsp=no\r\n\r\n'
               b'ein langer \r\nSatz.\r\n> alt \r\n> zitat\r\n-- \r\nSig\r\n')
        self.assertEqual(ms.parse_message(raw)[1], 'ein langer Satz.\n> alt zitat\n-- \nSig\n')


class Session(unittest.TestCase):
    def test_greeting_ehlo_before_auth(self):
        ctx, _b = world()
        s = ss.SmtpSession(ctx, '127.0.0.1')
        self.assertTrue(s.greeting().startswith(b'220 '))
        self.assertEqual(code(say(s, 'MAIL FROM:<x>')), b'530')
        ehlo = say(s, 'EHLO client.invalid').data
        self.assertIn(b'250-AUTH PLAIN LOGIN', ehlo)
        self.assertNotIn(b'STARTTLS', ehlo)
        self.assertTrue(ehlo.endswith(b'250 HELP\r\n'))
        self.assertEqual(code(say(s, 'VRFY MD1XYZ')), b'252')
        self.assertEqual(code(say(s, 'EXPN list')), b'530')

    def test_plain_from_the_net_538(self):
        ctx, _b = world(tls=True)
        s = ss.SmtpSession(ctx, '198.51.100.7')
        ehlo = say(s, 'EHLO x').data
        self.assertIn(b'STARTTLS', ehlo)
        self.assertNotIn(b'AUTH', ehlo)
        self.assertEqual(code(say(s, 'AUTH PLAIN ' + b64(f'\0{CALL}\0{PW}'))), b'538')

    def test_auth_plain_authzid(self):
        """ SOLL 4: authzid empty or the same call, else 535 with the one text """
        for zid, want in (('', b'235'), (CALL, b'235'), ('MD1XYZ-3', b'235'), ('MD2ABC', b'535')):
            with self.subTest(zid):
                ctx, _b = world()
                s = ss.SmtpSession(ctx, '127.0.0.1')
                say(s, 'EHLO x')
                reply = say(s, 'AUTH PLAIN ' + b64(f'{zid}\0{CALL}\0{PW}'))
                self.assertEqual(code(reply), want)
                self.assertEqual(reply.delay, ss.AUTH_DELAY)
                self.assertEqual(s.call, CALL if want == b'235' else '')

    def test_auth_login_and_failures(self):
        ctx, _b = world()
        s = ss.SmtpSession(ctx, '127.0.0.1')
        say(s, 'EHLO x')
        self.assertEqual(say(s, 'AUTH LOGIN').data, b'334 VXNlcm5hbWU6\r\n')
        self.assertEqual(say(s, b64('md1xyz')).data, b'334 UGFzc3dvcmQ6\r\n')
        self.assertEqual(code(say(s, b64(PW))), b'235')
        ctx, _b = world()
        s = ss.SmtpSession(ctx, '127.0.0.1')
        say(s, 'EHLO x')
        for n in range(ss.MAX_LOGIN_FAILS):
            reply = say(s, 'AUTH PLAIN ' + b64(f'\0{CALL}\0falsch'))
            self.assertEqual(reply.data, b'535 5.7.8 authentication failed\r\n')
        self.assertTrue(reply.close)
        self.assertEqual(len(ctx.sec.kinds('login_fail')), ss.MAX_LOGIN_FAILS)

    def test_pn_and_bulletin_stored_sender_is_the_login(self):
        ctx, bbs = world()
        s = logged_in(ctx)
        with mock.patch.object(ss.logger, 'info') as info:
            reply = send(s, ['md2abc@md2bbs.nrw.deu.eu', 'AMSAT@WW'], MAIL)
        self.assertEqual(reply.data, b'250 2.0.0 2 mails stored\r\n')
        self.assertEqual([(m[0], m[1], m[2], m[3], m[6]) for m in bbs.sent],
                         [(CALL, 'P', 'MD2ABC', 'MD2BBS.NRW.DEU.EU', 'SMTP'), (CALL, 'B', 'AMSAT', 'WW', 'SMTP')])
        self.assertEqual(bbs.sent[0][4], 'Hallo')
        self.assertEqual(bbs.sent[0][5], 'Zeile 1\n.Punkt\n'.encode('cp437'))         # dot unstuffed
        self.assertFalse(any('differs' in str(c) for c in info.call_args_list))
        s2 = logged_in(ctx)
        with mock.patch.object(ss.logger, 'info') as info:
            say(s2, 'MAIL FROM:<jemand@example.org>')
        self.assertTrue(any('differs' in str(c) for c in info.call_args_list))       # decided 4: logged, taken
        [audit] = [c for c in ctx.sec.calls if c[0] == 'audit']
        self.assertEqual((audit[1], audit[2], audit[3]['stored']), ('smtp_submit', CALL, 2))
        self.assertNotIn('Hallo', repr(audit))                                        # never subject or text

    def test_relay_attempt_refused_and_reported(self):
        ctx, bbs = world()
        s = logged_in(ctx)
        say(s, f'MAIL FROM:<{CALL}>')
        self.assertEqual(say(s, 'RCPT TO:<jemand@example.org>').data, b'550 5.7.1 only packet addresses\r\n')
        self.assertEqual(say(s, 'RCPT TO:<a%b@MD2BBS>').data[:3], b'550')
        self.assertEqual(code(say(s, 'DATA')), b'554')
        self.assertEqual(bbs.sent, [])
        # SECURITY>BBS-66 SOLL 1: cmd_denied (counts, rule cmd_probe), never protocol_probe (bans at once)
        self.assertEqual([(c[2], c[3]['reason']) for c in ctx.sec.kinds('report')],
                         [('cmd_denied', 'relay'), ('cmd_denied', 'relay')])

    def test_rights_and_unknown_dist(self):
        ctx, bbs = world(rights=('SP',))
        s = logged_in(ctx)
        say(s, f'MAIL FROM:<{CALL}>')
        self.assertEqual(say(s, 'RCPT TO:<AMSAT@WW>').data, b'550 5.7.1 not allowed for this call\r\n')
        self.assertEqual(code(say(s, 'RCPT TO:<MD9BAD@MD2BBS>')), b'550')
        self.assertEqual([(c[2], c[3]['reason']) for c in ctx.sec.kinds('report')], [('cmd_denied', 'right')])
        ctx, _b = world(dists=())
        s = logged_in(ctx)
        say(s, f'MAIL FROM:<{CALL}>')
        self.assertEqual(say(s, 'RCPT TO:<AMSAT@WW>').data[:9], b'550 5.7.1')

    def test_only_crlf_dot_crlf_ends_data(self):
        """ SOLL 5: a '.' after a bare LF ends nothing; a bare LF or CR refuses the whole mail """
        ctx, bbs = world()
        s = logged_in(ctx)
        say(s, f'MAIL FROM:<{CALL}>')
        say(s, 'RCPT TO:<MD2ABC@MD2BBS>')
        say(s, 'DATA')
        for raw in (b'Subject: x\r\n', b'\r\n', b'text\n', b'.\r\n', b'MAIL FROM:<x>\r\n'):
            self.assertEqual(s.handle(raw).data, b'', raw)                           # all data, nothing ends
        self.assertEqual(s.handle(b'.\r\n').data, b'554 5.6.0 message refused (format)\r\n')
        self.assertEqual(bbs.sent, [])
        say(s, f'MAIL FROM:<{CALL}>')
        say(s, 'RCPT TO:<MD2ABC@MD2BBS>')
        say(s, 'DATA')
        for raw in (b'Subject: x\r\n', b'\r\n', b'a\rb\r\n'):
            s.handle(raw)
        self.assertEqual(code(s.handle(b'.\r\n')), b'554')

    def test_size_552_and_long_command(self):
        ctx, bbs = world({'max_size': 64 * 1024})
        s = logged_in(ctx)
        self.assertEqual(code(say(s, f'MAIL FROM:<{CALL}> SIZE=999999')), b'552')
        self.assertEqual(code(say(s, f'MAIL FROM:<{CALL}> SIZE=100 BODY=8BITMIME')), b'250')
        say(s, 'RCPT TO:<MD2ABC@MD2BBS>')
        say(s, 'DATA')
        s.handle(b'Subject: x\r\n')
        s.handle(b'\r\n')
        for _ in range(100):
            s.handle(b'y' * 900 + b'\r\n')
        self.assertEqual(code(s.handle(b'.\r\n')), b'552')
        self.assertEqual(s.handle(b'NOOP ' + b'x' * 600 + b'\r\n').data, ss.E_LONG)

    def test_day_limit_counts_stored_mails(self):
        """ SOLL 6: every stored mail counts (each recipient); 0 = unlimited """
        ctx, bbs = world({'day_pn': 2})
        s = logged_in(ctx)
        self.assertEqual(code(send(s, ['MD2ABC@MD2BBS', 'MD3ABC@MD3BBS'], MAIL)), b'250')
        say(s, f'MAIL FROM:<{CALL}>')
        self.assertEqual(say(s, 'RCPT TO:<MD4ABC@MD4BBS>').data, b'452 4.5.3 day limit reached\r\n')
        self.assertEqual([(c[2], c[3]['reason']) for c in ctx.sec.kinds('report')], [('cmd_denied', 'day_limit')])
        [audit] = [c for c in ctx.sec.calls if c[0] == 'audit']
        self.assertEqual(audit[3]['to'], 'MD2ABC,MD3ABC')                               # KANN 3: calls only
        bbs.refuse.add('MD5ABC')
        ctx, bbs = world({'day_pn': 2})
        bbs.refuse.add('MD3ABC')
        s = logged_in(ctx)
        self.assertEqual(send(s, ['MD2ABC@MD2BBS', 'MD3ABC@MD3BBS'], MAIL).data,
                         b'250 2.0.0 1 of 2 mails stored\r\n')
        self.assertEqual(ctx.submitter.counter.used(CALL, 'P'), 1)                    # only the stored one
        ctx, bbs = world({'day_pn': 0})
        s = logged_in(ctx)
        for _ in range(3):
            self.assertEqual(code(send(s, ['MD2ABC@MD2BBS'] * 5, MAIL)), b'250')

    def test_max_rcpt_and_sequence(self):
        ctx, _b = world({'max_rcpt': 2})
        s = logged_in(ctx)
        self.assertEqual(code(say(s, 'RCPT TO:<MD2ABC@MD2BBS>')), b'503')
        say(s, f'MAIL FROM:<{CALL}>')
        say(s, 'RCPT TO:<MD2ABC@MD2BBS>')
        say(s, 'RCPT TO:<MD3ABC@MD3BBS>')
        self.assertEqual(code(say(s, 'RCPT TO:<MD4ABC@MD4BBS>')), b'452')
        self.assertEqual(code(say(s, 'RCPT TO:<MD4ABC@MD4BBS> NOTIFY=NEVER')), b'555')

    def test_too_many_errors_close(self):
        ctx, _b = world()
        s = ss.SmtpSession(ctx, '127.0.0.1')
        for _ in range(ss.MAX_ERRORS - 1):
            self.assertFalse(say(s, 'GET / HTTP/1.0').close)
        self.assertTrue(say(s, 'GET / HTTP/1.0').close)
        self.assertEqual([c[2] for c in ctx.sec.kinds('report')], ['tcp_connect'])


class Conn(unittest.TestCase):
    def conn(self, ctx):
        out, tls, self.timers = [], [], []

        def later(delay, fnc, *args):
            self.timers.append((fnc, args))
            return SimpleNamespace(cancel=lambda: None)
        c = SmtpConn(ctx, '127.0.0.1', send=out.append, close=lambda: None, start_tls=lambda: tls.append(1),
                     call_later=later)
        c.start()
        return c, out, tls

    def run_timers(self):
        while self.timers:
            fnc, args = self.timers.pop(0)
            fnc(*args)

    def test_starttls_drops_plain_input(self):
        """ SOLL 3: 'STARTTLS\\r\\nAUTH PLAIN ...' in one packet: the AUTH never counts """
        ctx, _b = world(tls=True)
        c, out, tls = self.conn(ctx)
        c.feed(b'EHLO x\r\n')
        c.feed(b'STARTTLS\r\nEHLO x\r\nAUTH PLAIN ' + b64(f'\0{CALL}\0{PW}').encode() + b'\r\nMAIL FR')
        self.assertEqual(tls, [1])
        self.assertEqual(out[-1], b'220 2.0.0 ready to start TLS\r\n')
        sent = len(out)
        c.tls_ready()
        self.assertEqual(c.session.state, ss.AUTHORIZATION)
        self.assertFalse(c.session.greeted)
        self.assertEqual(ctx.auth.checked, [])
        self.assertEqual(len(out), sent)                            # nothing of the plain input answered
        c.feed(b'OM:<x>\r\n')
        self.assertEqual(out[-1][:3], b'502')               # 'OM:...' alone: the cut 'MAIL FR' was dropped too
        self.assertEqual(c.session.errors, 1)

    def test_data_lines_with_their_end(self):
        ctx, bbs = world()
        c, out, _t = self.conn(ctx)
        c.feed(b'EHLO x\r\nAUTH PLAIN ' + b64(f'\0{CALL}\0{PW}').encode() + b'\r\n')
        self.run_timers()
        c.feed(b'MAIL FROM:<MD1XYZ>\r\nRCPT TO:<MD2ABC@MD2BBS>\r\nDATA\r\n')
        c.feed(b'Subject: t\r\n\r\nx\n.\r\n')          # bare LF before the dot: no end
        self.assertFalse(any(o.startswith(b'250 2.0.0') for o in out))
        c.feed(b'\r\n.\r\n')
        self.assertEqual(out[-1][:3], b'554')
        self.assertEqual(bbs.sent, [])


class Config(unittest.TestCase):
    def test_defaults_and_checks(self):
        cfg = getNew_smtp_cfg()
        self.assertEqual((cfg['on'], cfg['bind'], cfg['port'], cfg['day_pn'], cfg['day_bl'], cfg['max_rcpt']),
                         (False, '127.0.0.1', 0, 100, 500, 5))
        self.assertIn('smtp', normalize_mail_srv_cfg({}))
        self.assertEqual(normalize_mail_srv_cfg({'smtp': {'day_bl': 0}})['smtp']['day_bl'], 0)
        pop3 = {'port': 10094, 'bind': '127.0.0.1'}
        self.assertEqual(check_smtp(dict(cfg, on=True, port=10094), [pop3]), [['port', 'mailsrv_err_port_used']])
        self.assertEqual(check_smtp(dict(cfg, on=True, port=10096, day_bl=0), [pop3]), [])

    def test_local_fields_and_export(self):
        from cfg.cfg_transfer import NOT_EXPORTED_PATHS
        from cfg.schema import LOCAL_FIELDS
        self.assertIn(('smtp', 'bind'), NOT_EXPORTED_PATHS['bbs_mail_servers'])
        self.assertTrue({'day_pn', 'day_bl', 'max_rcpt'} <= LOCAL_FIELDS['bbs_mail_servers'])


class Manager(unittest.TestCase):
    def test_context_and_unlimited_warning(self):
        from bbs.mail_server.manager import MailServers
        from bbs.mail_server.smtp_server import SmtpServer
        store = SimpleNamespace(data={'smtp': {'on': True, 'port': 0}})
        store.get_CFG_mail_srv = lambda: store.data
        mgr = MailServers(SimpleNamespace(get_userDB=lambda: None, get_pms_cfg=lambda: {'user': 'MD1BOX'}),
                          cfg_store=store, security_cls=lambda name: FakeSec(), revocations=False)
        ctx = mgr.context(normalize_mail_srv_cfg(store.data)['smtp'], 'smtp')
        self.assertIsInstance(ctx, ss.SmtpContext)
        self.assertIs(mgr.context(getNew_smtp_cfg(), 'smtp').submitter.counter, ctx.submitter.counter)
        self.assertIs(mgr._server_class('smtp'), SmtpServer)
        self.assertIn('smtp', mgr.state())


class RealSocket(unittest.TestCase):
    def test_smtplib_sends_a_pn(self):
        from bbs.mail_server.smtp_server import SmtpServer
        ctx, bbs = world()
        server = None
        for n in range(540, 580):
            ctx.cfg.update({'on': True, 'bind': '127.0.0.1', 'port': 10093 + n})
            server = SmtpServer(ctx.cfg, ctx)
            ok, reason = server.start()
            if ok:
                break
            self.assertEqual(reason, 'bind_failed')
        self.addCleanup(server.stop)
        msg = EmailMessage()
        msg['From'] = 'Test <md1xyz@md1box>'
        msg['To'] = 'md2abc@md2bbs'
        msg['Subject'] = 'Test über SMTP'
        msg.set_content('Hallo aus dem Test\n')
        with smtplib.SMTP('127.0.0.1', ctx.cfg['port'], timeout=10) as client:
            client.ehlo('client.invalid')
            client.login(CALL, PW)
            refused = client.send_message(msg)
        self.assertEqual(refused, {})
        self.assertEqual([(m[0], m[2], m[4]) for m in bbs.sent], [(CALL, 'MD2ABC', 'Test über SMTP')])

    def test_unlimited_bulletins_warn_at_start(self):
        from bbs.mail_server import smtp_server
        ctx, _b = world({'day_bl': 0})
        for n in range(580, 620):
            ctx.cfg.update({'on': True, 'bind': '127.0.0.1', 'port': 10093 + n})
            server = smtp_server.SmtpServer(ctx.cfg, ctx)
            with mock.patch.object(smtp_server.logger, 'warning') as warn:
                ok, _r = server.start()
            if ok:
                break
        self.addCleanup(server.stop)
        self.assertTrue(any('day_bl 0' in str(c) for c in warn.call_args_list))


if __name__ == '__main__':
    unittest.main()
