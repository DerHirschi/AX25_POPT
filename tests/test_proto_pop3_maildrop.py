"""
POP3 server of the PoPT BBS (spec pop3_spec 621689c74): maildrop (3.3), message rendering (2.3), sizes, dot-stuffing,
charsets, header injection (M5), attachments (S3). The rows are real pms_in_msg rows in an in-memory SQLite DB.
Skipped until DEV-BBS builds R57.
"""
import email
import email.header
import email.policy
import os
import re
import unittest

from tests import pop3_spec_fakes as F

ALLOWED_HEADERS = {'return-path', 'received', 'message-id', 'date', 'from', 'to', 'subject', 'mime-version',
                   'content-type', 'content-transfer-encoding', 'x-bbs-bid', 'x-bbs-path', 'x-bbs-type'}


def message_bytes(body_lines) -> bytes:
    return F.CRLF.join(body_lines) + F.CRLF


def parse(body_lines):
    return email.message_from_bytes(message_bytes(body_lines), policy=email.policy.default)


def decoded_subject(headers) -> str:
    values = F.header_values(headers, 'Subject')
    assert len(values) == 1, values
    return str(email.header.make_header(email.header.decode_header(values[0].decode('ascii'))))


class _MaildropCase(F.WorldCase):
    def retr(self, h, n=1):
        first, body = F.retr(h, n)
        self.assertTrue(first.startswith(b'+OK'), first)
        return body


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class MaildropContentTest(_MaildropCase):
    def test_only_pn_of_base_call(self):
        """ item 13, 3.3: typ P to the base call, CALL-5 included; no DL, no H, no bulletins, no other call """
        db = self.w.db
        F.add_pn(db, '1001_MD2BBS')
        F.add_pn(db, '1002_MD2BBS', to_call='MD1XYZ-5')
        F.add_pn(db, '1003_MD2BBS', flag='DL')
        F.add_pn(db, '1004_MD2BBS', flag='H')
        F.add_pn(db, '1005_MD2BBS', typ='B')
        F.add_pn(db, '1006_MD2BBS', to_call=F.USER2)
        F.add_pn(db, '1007_MD2BBS', new=0)          # already read: still in the maildrop
        h = self.login()
        _first, body = F.multi(h, 'UIDL')
        self.assertEqual([line.split()[1] for line in body], [b'1001_MD2BBS', b'1002_MD2BBS', b'1007_MD2BBS'])

    def test_order_by_msgid(self):
        """ 3.3: by MSGID ascending; n = position """
        F.add_pn(self.w.db, 'B_LATE', msgid=50)
        F.add_pn(self.w.db, 'B_EARLY', msgid=10)
        h = self.login()
        self.assertEqual(h.cmd('UIDL 1')[0], b'+OK 1 B_EARLY')
        self.assertEqual(h.cmd('UIDL 2')[0], b'+OK 2 B_LATE')

    def test_snapshot_does_not_change(self):
        """ 3.3: snapshot at login; new mails come with the next session """
        self.mails(2)
        h = self.login()
        self.mails(1, start=9000)
        self.assertEqual(h.cmd('STAT')[0].split()[1], b'2')
        h.cmd('QUIT')
        h2 = self.login()
        self.assertEqual(h2.cmd('STAT')[0].split()[1], b'3')

    def test_empty_maildrop(self):
        """ 3.2: '+OK 0 messages' """
        h = self.w.session()
        self.assertEqual(F.user_pass(h), [b'+OK 0 messages'])
        self.assertEqual(h.cmd('STAT'), [b'+OK 0 0'])

    def test_snapshot_limit(self):
        """ item 14, 3.3: at most max_msgs, oldest first; login text '(N in the mailbox, the rest later)' """
        self.w.cfg['max_msgs'] = 10
        bids = self.mails(12)
        h = self.w.session()
        self.assertEqual(F.user_pass(h), [b'+OK 10 messages (12 in the mailbox, the rest later)'])
        _first, body = F.multi(h, 'UIDL')
        self.assertEqual([line.split()[1].decode() for line in body], bids[:10])
        for n in range(1, 11):
            h.cmd(f'DELE {n}')
        h.cmd('QUIT')
        h2 = self.w.session()
        self.assertEqual(F.user_pass(h2), [b'+OK 2 messages'])

    def test_uidl_stable_across_sessions_and_restart(self):
        """ item 12, 3.3: UIDL = BID, the same in two sessions and after a restart of the BBS object """
        bids = self.mails(3)
        h = self.login()
        first = F.multi(h, 'UIDL')[1]
        h.cmd('QUIT')
        self.w._ctx = None                      # a new server/BBS object on the same DB
        h2 = self.login()
        self.assertEqual(F.multi(h2, 'UIDL')[1], first)
        self.assertEqual([line.split()[1].decode() for line in first], bids)

    def test_long_bid(self):
        """ item 12, 3.3: a BID longer than 70 chars -> M<MSGID> """
        long_bid = 'X' * 75
        mid = F.add_pn(self.w.db, long_bid)
        F.add_pn(self.w.db, 'Y' * 70)
        h = self.login()
        self.assertEqual(h.cmd('UIDL 1')[0], b'+OK 1 ' + F.expected_uidl(long_bid, mid).encode())
        self.assertEqual(h.cmd('UIDL 2')[0], b'+OK 2 ' + b'Y' * 70)


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class RenderTest(_MaildropCase):
    def test_sizes_equal_rendering(self):
        """ item 6, 2.3 Size: LIST/STAT = octets of the rendering (CRLF, before dot-stuffing) """
        F.add_pn(self.w.db, 'S1', msg=b'.\r..x\rnormal\r')
        F.add_pn(self.w.db, 'S2', msg=b'unix\nline ends\n.\n')
        F.add_pn(self.w.db, 'S3', msg=('Grüße ' * 40 + '\r').encode('utf-8'))
        h = self.login()
        _first, lst = F.multi(h, 'LIST')
        sizes = [int(line.split()[1]) for line in lst]
        total = 0
        for n in (1, 2, 3):
            first, body = F.retr(h, n)
            self.assertEqual(F.octets(body), sizes[n - 1], n)
            self.assertEqual(first.split()[:2], [b'+OK', str(sizes[n - 1]).encode()])
            total += sizes[n - 1]
        self.assertEqual(h.cmd('STAT')[0], f'+OK 3 {total}'.encode())

    def test_dot_stuffing_and_crlf(self):
        """ item 7, 2.2: body line '.', '..x' stuffed on the wire; CRLF everywhere """
        F.add_pn(self.w.db, 'D1', msg=b'.\r..x\r.hidden\rok\r')
        h = self.login()
        start = len(h.raw)
        body = self.retr(h)
        wire = bytes(h.raw[start:])
        self.assertTrue(F.all_crlf(wire))
        self.assertIn(b'\r\n..\r\n', wire)
        self.assertIn(b'\r\n...x\r\n', wire)
        self.assertTrue(wire.endswith(b'\r\n.\r\n'))
        _headers, text = F.split_message(body)
        self.assertEqual(text[:4], [b'.', b'..x', b'.hidden', b'ok'])

    def test_flowed_wrap(self):
        """ item 7, 2.3 (I5): lines > 79 wrapped soft (format=flowed), short lines unchanged, rejoined = original """
        long_line = ' '.join(['Wort%02d' % i for i in range(40)])          # 279 chars
        F.add_pn(self.w.db, 'W1', msg=('kurz\r' + long_line + '\rnoch kurz\r').encode())
        h = self.login()
        body = self.retr(h)
        headers, text = F.split_message(body)
        ctype = F.header_values(headers, 'Content-Type')[0].lower()
        self.assertIn(b'format=flowed', ctype)
        for line in text:
            self.assertLessEqual(len(line.rstrip(b' ')), F.WRAP, line)
        joined = F.unflow(text, delsp=b'delsp=yes' in ctype)
        self.assertIn(b'kurz', joined)
        self.assertIn(long_line.encode(), joined)
        self.assertIn(b'noch kurz', joined)
        self.assertEqual(text[0], b'kurz')

    def test_headers(self):
        """ 2.3: header set, Message-ID in .invalid (B19), packet addresses as written, X-BBS-* """
        F.add_pn(self.w.db, '4711_MD2BBS', subject=b'Hallo')
        h = self.login()
        headers, _text = F.split_message(self.retr(h))
        names = [n.lower() for n, _v in headers]
        for name in ('return-path', 'message-id', 'date', 'from', 'to', 'subject', 'mime-version', 'content-type',
                     'content-transfer-encoding', 'x-bbs-bid', 'x-bbs-path', 'x-bbs-type'):
            self.assertEqual(names.count(name), 1, name)
        self.assertEqual(F.header_values(headers, 'Return-Path'), [b'<MD2ABC@MD2BBS.#NRW.DEU.EU>'])
        self.assertTrue(re.fullmatch(rb'<4711_MD2BBS@[^>]+\.invalid>', F.header_values(headers, 'Message-ID')[0]))
        self.assertIn(b'<MD2ABC@MD2BBS.#NRW.DEU.EU>', F.header_values(headers, 'From')[0])
        self.assertIn(b'<MD1XYZ@MD1BOX.#NRW.DEU.EU>', F.header_values(headers, 'To')[0])
        self.assertEqual(F.header_values(headers, 'X-BBS-BID'), [b'4711_MD2BBS'])
        self.assertEqual(F.header_values(headers, 'X-BBS-Type'), [b'P'])
        self.assertIn(b'R:261225/0958', F.header_values(headers, 'X-BBS-Path')[0])
        self.assertEqual(F.header_values(headers, 'MIME-Version'), [b'1.0'])
        self.assertTrue(re.search(rb'[+-]\d{4}$', F.header_values(headers, 'Date')[0]))
        ctype = F.header_values(headers, 'Content-Type')[0].lower()
        self.assertIn(b'text/plain', ctype)
        self.assertIn(b'charset=utf-8', ctype)
        self.assertEqual(F.header_values(headers, 'Content-Transfer-Encoding'), [b'8bit'])
        self.assertEqual(decoded_subject(headers), 'Hallo')

    def test_no_internet_domain_in_message_id(self):
        """ 2.3 / 6.14 (B19): a reply can never go to the Internet from the Message-ID """
        F.add_pn(self.w.db, '4712_MD2BBS')
        h = self.login()
        headers, _text = F.split_message(self.retr(h))
        self.assertTrue(F.header_values(headers, 'Message-ID')[0].endswith(b'.invalid>'))

    def test_x_bbs_path_limit(self):
        """ 2.3: X-BBS-Path first and last R: line only, max 998 bytes """
        rlines = ''.join('R:261225/09%02d @:MD%dBBS.#NRW.DEU.EU\r' % (i, i % 9 + 1) for i in range(60))
        F.add_pn(self.w.db, 'P60', header=rlines.encode())
        h = self.login()
        headers, _text = F.split_message(self.retr(h))
        path = F.header_values(headers, 'X-BBS-Path')
        self.assertEqual(len(path), 1)
        self.assertLessEqual(len(path[0]), F.PATH_MAX)
        self.assertIn(b'R:261225/0900', path[0])
        self.assertIn(b'R:261225/0959', path[0])
        self.assertNotIn(b'R:261225/0930', path[0])


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class CharsetTest(_MaildropCase):
    TEXT = 'Grüße aus Köln, schöne Feiertage und ein gutes Jahr. Äpfel, Öfen, Übermut.'

    def _body_text(self, h, n):
        msg = parse(self.retr(h, n))
        return msg.get_content()

    def test_charsets_to_utf8(self):
        """ item 8, 2.3 (I5): a CP437, cp1252, latin-1 and UTF-8 mail all come out as UTF-8 with the right umlauts """
        for i, enc in enumerate(('utf-8', 'cp1252', 'latin-1', 'cp437')):
            F.add_pn(self.w.db, f'C{i}_MD2BBS', msg=(self.TEXT + '\r').encode(enc))
        h = self.login()
        for n in range(1, 5):
            body = self.retr(h, n)
            _headers, text = F.split_message(body)
            raw = b'\r\n'.join(text)
            raw.decode('utf-8')                         # strict: valid UTF-8
            self.assertIn('Grüße aus Köln', self._body_text(h, n), n)

    def test_subject_rfc2047(self):
        """ item 8, 2.3: non-ASCII subject as RFC 2047 encoded-word, decoded right (UTF-8 and latin-1 stored) """
        F.add_pn(self.w.db, 'U1', subject='Grüße'.encode('utf-8'))
        F.add_pn(self.w.db, 'U2', subject='Grüße'.encode('latin-1'))
        h = self.login()
        for n in (1, 2):
            headers, _text = F.split_message(self.retr(h, n))
            raw = F.header_values(headers, 'Subject')[0]
            self.assertTrue(all(b < 0x80 for b in raw), raw)            # encoded-word, no 8-bit header
            self.assertIn(b'=?', raw)
            self.assertEqual(decoded_subject(headers), 'Grüße', n)

    def test_undecodable_body_never_raises(self):
        """ 5: the guess of decode_body always gives text; never an exception into the session """
        F.add_pn(self.w.db, 'X1', msg=bytes(range(256)) * 4)
        h = self.login()
        first, body = F.retr(h, 1)
        self.assertTrue(first.startswith(b'+OK'))
        self.assertFalse(h.closed)
        _headers, text = F.split_message(body)
        b'\r\n'.join(text).decode('utf-8')


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class HeaderInjectionTest(_MaildropCase):
    def _headers(self, **row):
        F.add_pn(self.w.db, row.pop('bid', 'I1_MD2BBS'), **row)
        h = self.login()
        return F.split_message(self.retr(h))[0]

    def assertClean(self, headers):
        for name, value in headers:
            self.assertIn(name.lower(), ALLOWED_HEADERS, (name, value))
            self.assertFalse(any(b < 0x20 or b == 0x7F for b in value), (name, value))

    def test_subject_crlf(self):
        """ item 33, 2.3 M5: subject 'x\\r\\nReply-To: a@b' -> exactly one Subject line and no Reply-To """
        headers = self._headers(subject=b'x\r\nReply-To: a@b')
        self.assertEqual(len(F.header_values(headers, 'Subject')), 1)
        self.assertEqual(F.header_values(headers, 'Reply-To'), [])
        self.assertClean(headers)
        self.assertEqual(decoded_subject(headers), F.strip_ctl('x\r\nReply-To: a@b'))

    def test_subject_lf_content_type(self):
        """ item 33: a second Content-Type / From through a bare LF is impossible """
        headers = self._headers(subject=b'Hallo\nContent-Type: text/html\nFrom: MD9EVL <a@b>')
        self.assertEqual(len(F.header_values(headers, 'Content-Type')), 1)
        self.assertEqual(len(F.header_values(headers, 'From')), 1)
        self.assertClean(headers)

    def test_name_nul_esc(self):
        """ item 33: NUL / ESC in a name (From call) -> one From line without control characters """
        headers = self._headers(from_call='MD2ABC\x00\x1b[31m')
        self.assertEqual(len(F.header_values(headers, 'From')), 1)
        self.assertClean(headers)

    def test_cr_in_x_bbs_path(self):
        """ item 33: CR/LF in the R: lines -> one X-BBS-Path line, no extra header """
        headers = self._headers(header=b'R:261225/0958 @:MD2BBS.#NRW.DEU.EU\nX-Evil: 1\r\nBcc: a@b\r')
        self.assertEqual(len(F.header_values(headers, 'X-BBS-Path')), 1)
        self.assertEqual(F.header_values(headers, 'X-Evil'), [])
        self.assertEqual(F.header_values(headers, 'Bcc'), [])
        self.assertClean(headers)

    def test_tab_becomes_space_ascii_too(self):
        """ 2.3 M5: also a pure-ASCII subject loses its control chars; TAB -> space """
        headers = self._headers(subject=b'a\tb\x07c')
        self.assertEqual(decoded_subject(headers), 'a bc')

    def test_bbs_address_with_newline(self):
        """ 2.3 M5: From/To addresses lose control characters too """
        headers = self._headers(from_bbs='MD2BBS.#NRW\r\nReply-To: a@b.DEU.EU')
        self.assertEqual(F.header_values(headers, 'Reply-To'), [])
        self.assertClean(headers)

    def test_limits(self):
        """ 2.3: subject cut to 200 chars, address to 120 """
        headers = self._headers(subject=b'A' * 300, from_bbs='MD2BBS.' + '#X' * 100 + '.EU')
        self.assertLessEqual(len(decoded_subject(headers)), F.SUBJECT_MAX)
        addr = re.search(rb'<([^>]*)>', F.header_values(headers, 'From')[0]).group(1)
        self.assertLessEqual(len(addr), F.ADDR_MAX)
        self.assertClean(headers)


@unittest.skipUnless(F.SESSION_BUILT, F.SKIP_TEXT)
class AttachmentTest(_MaildropCase):
    def _mail_with_file(self, bid, name, data, long_name_raw=None, part_lines=512):
        from fnc import sevenplus
        parts = sevenplus.encode(data, name, part_lines=part_lines)
        body = parts[0]
        if long_name_raw is not None:
            lines = body.split(b'\r')
            for i, line in enumerate(lines):
                if line.startswith(b'/'):
                    try:
                        lines[i] = sevenplus._text_line(b'/' + long_name_raw + b'/', sevenplus._MARK_LONG, pad=b'/')
                    except Exception as ex:                  # internals changed: craft not possible
                        self.skipTest(f'cannot craft a 7plus long-name line: {ex!r}')
                    break
            else:
                self.skipTest('7plus part without a long-name line')
            body = b'\r'.join(lines)
        F.add_pn(self.w.db, bid, msg=b'Anbei die Datei.\r' + body + b'\r', subject=b'Datei')
        return parts

    def _attachments(self, n=1):
        h = self.login()
        msg = parse(self.retr(h, n))
        return msg, [p for p in msg.walk() if p.get_content_disposition() == 'attachment']

    def test_complete_7plus_as_multipart(self):
        """ 2.3: complete 7plus -> multipart/mixed, text part + base64 part, filename*= (RFC 2231), right bytes """
        data = os.urandom(2000)
        self._mail_with_file('A1', 'bericht.txt', data)
        msg, atts = self._attachments()
        self.assertEqual(msg.get_content_type(), 'multipart/mixed')
        self.assertEqual(len(atts), 1)
        att = atts[0]
        self.assertEqual(att['Content-Transfer-Encoding'].lower(), 'base64')
        self.assertEqual(att.get_filename().lower(), 'bericht.txt')
        self.assertEqual(att.get_content_type(), 'text/plain')
        self.assertEqual(att.get_payload(decode=True), data)
        texts = [p for p in msg.walk() if p.get_content_type() == 'text/plain' and p not in atts]
        self.assertTrue(any('Anbei die Datei.' in p.get_content() for p in texts))

    def test_mime_only_by_extension(self):
        """ item 34, 2.3: .exe / .html -> application/octet-stream; .jpg image/jpeg; never a type from the mail """
        names = ('bild.exe', 'seite.html', 'foto.jpg', 'daten.zip')
        for i, name in enumerate(names):
            self._mail_with_file(f'M{i}', name, os.urandom(500))
        h = self.login()
        for i, name in enumerate(names):
            msg = parse(self.retr(h, i + 1))
            atts = [p for p in msg.walk() if p.get_content_disposition() == 'attachment']
            self.assertEqual(len(atts), 1, name)
            self.assertEqual(atts[0].get_content_type(), F.expected_mime(name), name)

    def test_path_name_sanitized(self):
        """ item 34, 2.3 (273 S3): '../../etc/passwd' -> base name only, no path parts """
        self._mail_with_file('N1', 'langer_dateiname.txt', os.urandom(300), long_name_raw=b'../../etc/passwd')
        _msg, atts = self._attachments()
        name = atts[0].get_filename()
        self.assertNotIn('/', name)
        self.assertNotIn('\\', name)
        self.assertNotIn('..', name)
        self.assertLessEqual(len(name), F.FILENAME_MAX)
        self.assertTrue(name)

    def test_control_char_name_sanitized(self):
        """ item 34: 'a\\x1bb.exe' -> no control character, .exe -> octet-stream """
        self._mail_with_file('N2', 'langer_dateiname.exe', os.urandom(300), long_name_raw=b'a\x1bb.exe')
        _msg, atts = self._attachments()
        name = atts[0].get_filename()
        self.assertFalse(any(ord(c) < 0x20 or ord(c) == 0x7F for c in name), name)
        self.assertEqual(atts[0].get_content_type(), F.OCTET)

    def test_incomplete_7plus_stays_text(self):
        """ 2.3: a 7plus block that is not complete stays in the text part """
        from fnc import sevenplus
        parts = sevenplus.encode(os.urandom(6000), 'teil.bin', part_lines=20)
        self.assertGreater(len(parts), 1)
        F.add_pn(self.w.db, 'T1', msg=parts[0] + b'\r')
        msg, atts = self._attachments()
        self.assertEqual(atts, [])
        self.assertIn('go_7+', msg.get_body(preferencelist=('plain',)).get_content())


if __name__ == '__main__':
    unittest.main()
