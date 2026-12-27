"""
Testwache R71, blind against doc/protokolle/bbs_smtp.md section 5 (SMTP attachments as 7PLUS parts); the world of
test_bbs_smtp_r70 (FakeBBS) plus a recording submit_user_7plus. Only the spec, not the code.
"""
import cli  # noqa: F401
import io
import unittest
import zipfile
from email.message import EmailMessage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication
from email.mime.message import MIMEMessage

import test_bbs_smtp_r70 as t


def crlf(msg) -> bytes:
    raw = msg.as_bytes()
    return raw.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')


def mail(text='Text', files=(), subject='Anh'):
    m = EmailMessage()
    m['Subject'] = subject
    if text is not None:
        m.set_content(text)
    for name, data in files:
        if text is None and not m.is_multipart() and len(files) == 1:
            m.set_content(data, maintype='application', subtype='octet-stream', filename=name)
        else:
            m.add_attachment(data, maintype='application', subtype='octet-stream', filename=name)
    return m


class Base(unittest.TestCase):
    def setUp(self):
        self.parts = []
        self.fail_7p = set()
        me = self

        def submit_7p(bbs, sender, typ, to, at, parts, **k):
            if to in me.fail_7p:
                return {'ok': False, 'text_key': 'bbs_err_store'}
            me.parts.append((typ, to, at, list(parts)))
            return {'ok': True, 'mids': list(range(len(parts)))}
        t.FakeBBS.submit_user_7plus = submit_7p
        self.addCleanup(delattr, t.FakeBBS, 'submit_user_7plus')

    def go(self, rcpts, m, **world):
        ctx, bbs = t.world(**world)
        s = t.logged_in(ctx)
        reply = t.send(s, rcpts, crlf(m))
        return reply.data, bbs


class TestParts(Base):
    def test_text_and_file(self):
        data, bbs = self.go(['MD2ABC@MD2BBS'], mail(files=[('a.bin', b'\x01' * 300)]))
        self.assertTrue(data.startswith(b'250'), data)
        self.assertEqual(len(bbs.sent), 1)
        self.assertEqual(len(self.parts), 1)

    def test_file_only_no_text_mail(self):
        data, bbs = self.go(['MD2ABC@MD2BBS'], mail(text=None, files=[('a.bin', b'\x02' * 300)]))
        self.assertTrue(data.startswith(b'250'), data)
        self.assertEqual(bbs.sent, [], 'a mail of files only has no text mail')
        self.assertEqual(len(self.parts), 1)

    def test_html_alternative_dropped_text_taken(self):
        m = mail(files=[('a.bin', b'\x03' * 300)])
        m.get_body(('plain',)).add_alternative('<b>Text</b>', subtype='html')
        data, bbs = self.go(['MD2ABC@MD2BBS'], m)
        self.assertTrue(data.startswith(b'250'), data)
        self.assertNotIn(b'<b>', bbs.sent[0][5])
        self.assertEqual(len(self.parts), 1, 'the HTML part is no file')

    def test_nested_multipart_refused(self):
        inner = MIMEMultipart()
        inner.attach(MIMEText('innen'))
        outer = MIMEMultipart()
        outer['Subject'] = 'fwd'
        outer.attach(MIMEText('aussen'))
        outer.attach(MIMEMessage(mail()))
        data, bbs = self.go(['MD2ABC@MD2BBS'], outer)
        self.assertTrue(data.startswith(b'554 5.6.0'), data)
        self.assertEqual((bbs.sent, self.parts), ([], []))

    def test_unnamed_file_gets_a_name(self):
        m = MIMEMultipart()
        m['Subject'] = 'x'
        m.attach(MIMEText('t'))
        m.attach(MIMEApplication(b'\x04' * 200))
        data, bbs = self.go(['MD2ABC@MD2BBS'], m)
        self.assertTrue(data.startswith(b'250'), data)
        self.assertIn(b'file', repr(self.parts).encode().lower())

    def test_path_in_name_stripped(self):
        for bad in ('../../etc/passwd', '/abs/x.bin', 'C:\\\\win\\\\x.bin', '..'):
            with self.subTest(bad=bad):
                self.parts.clear()
                data, _ = self.go(['MD2ABC@MD2BBS'], mail(files=[(bad, b'\x05' * 100)]))
                if data.startswith(b'250'):
                    head = repr([p[0].split()[0] for p in self.parts[0][3]])
                    self.assertNotIn('..', head)
                    self.assertNotIn('/', head)
                    self.assertNotIn('\\\\', head)


class TestRefusedWhole(Base):
    def test_empty_file(self):
        data, bbs = self.go(['MD2ABC@MD2BBS'], mail(files=[('leer.bin', b'')]))
        self.assertTrue(data.startswith(b'554 5.6.0'), data)
        self.assertEqual((bbs.sent, self.parts), ([], []))

    def test_encrypted_zip(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('a.txt', 'x' * 100)
        raw = bytearray(buf.getvalue())
        for i in range(len(raw) - 4):          # set the encryption bit in local + central headers
            if raw[i:i + 4] in (b'PK\x03\x04',):
                raw[i + 6] |= 1
            if raw[i:i + 4] == b'PK\x01\x02':
                raw[i + 8] |= 1
        data, bbs = self.go(['MD2ABC@MD2BBS'], mail(files=[('z.zip', bytes(raw))]))
        self.assertTrue(data.startswith(b'554 5.7.0'), data)
        self.assertEqual((bbs.sent, self.parts), ([], []))

    def test_too_big(self):
        import os
        data, bbs = self.go(['MD2ABC@MD2BBS'], mail(files=[('big.bin', os.urandom(1_500_000))]),
                            cfg={'max_bytes': 4 * 1024 * 1024})
        self.assertTrue(data.startswith(b'552 5.3.4') or data.startswith(b'552'), data)
        self.assertEqual((bbs.sent, self.parts), ([], []))

    def test_bulletin_among_recipients_switch_off(self):
        ctx, bbs = t.world()
        bbs.cfg.update(attach_bl=False)
        s = t.logged_in(ctx)
        data = t.send(s, ['MD2ABC@MD2BBS', 'AMSAT@WW'], crlf(mail(files=[('a.bin', b'\x06' * 300)]))).data
        self.assertTrue(data.startswith(b'554 5.7.0'), data)
        self.assertEqual((bbs.sent, self.parts), ([], []), 'whole mail refused, also the personal one')


class TestBulletinShare(Base):
    def bl(self, cfg, n=1, size=3000):
        import os
        ctx, bbs = t.world()
        bbs.cfg.update(cfg)
        s = t.logged_in(ctx)
        out = []
        for i in range(n):
            out.append(t.send(s, ['AMSAT@WW'], crlf(mail(files=[('a%d.bin' % i, os.urandom(size))]))).data)
            t.say(s, 'RSET')
        return out, bbs

    def test_over_max_kb(self):
        out, bbs = self.bl({'attach_bl': True, 'attach_bl_max_kb': 1})
        self.assertTrue(out[0].startswith(b'552 5.3.4'), out)
        self.assertEqual(self.parts, [])

    def test_day_limit_zero(self):
        out, _ = self.bl({'attach_bl': True, 'attach_bl_day_max': 0})
        self.assertTrue(out[0].startswith(b'554 5.7.0'), out)

    def test_day_limit_per_sender(self):
        out, _ = self.bl({'attach_bl': True, 'attach_bl_day_max': 2, 'attach_bl_max_kb': 100}, n=3)
        self.assertEqual([o[:3] for o in out], [b'250', b'250', b'452'], out)
        self.assertTrue(out[2].startswith(b'452 4.5.3'), out)


class TestPartial(Base):
    def test_parts_failing_count_recipient_failed(self):
        self.fail_7p = {'MD3DEF'}
        data, bbs = self.go(['MD2ABC@MD2BBS', 'MD3DEF@MD2BBS'], mail(files=[('a.bin', b'\x07' * 300)]))
        self.assertTrue(data.startswith(b'250') and b'1 of 2' in data, data)

    def test_all_parts_failing(self):
        self.fail_7p = {'MD2ABC'}
        data, bbs = self.go(['MD2ABC@MD2BBS'], mail(files=[('a.bin', b'\x08' * 300)]))
        self.assertTrue(data.startswith(b'554 5.0.0'), data)


if __name__ == '__main__':
    unittest.main()
