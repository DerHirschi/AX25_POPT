"""PRIO 102 c (R71 step on R69): attachments of the SMTP server as 7PLUS parts (doc/protokolle/bbs_smtp.md 5,
SECURITY>BBS-65 KANN 5). Own tests of DEV-BBS: the parser gives the files (NNTP POST still refuses them), the whole
mail is refused before anything is stored (bulletin switch, bulletin size, files per day, encrypted ZIP, too big),
the parts go to every recipient after its text mail through BBS.submit_user_7plus, the names are made plain, the
audit names count, parts and air time - never names or contents. Invented calls (MD<n>xxx), no network."""
import io
import shutil
import tempfile
import unittest
import zipfile
from email.message import EmailMessage
from unittest import mock

import cli  # noqa: F401
from bbs import bbs_attach as attach
from bbs.mail_server import mail_submit as ms
from test_bbs_smtp_r70 import CALL, FakeBBS, code, logged_in, send, world

SMALL = bytes(range(256)) * 8            # 2 KiB, packs small as ZIP


def noise(n: int) -> bytes:
    """ n bytes that a ZIP does not make smaller (deterministic) """
    import hashlib
    out = b''.join(hashlib.sha256(str(i).encode()).digest() for i in range(n // 32 + 1))
    return out[:n]


class FakeBBS7(FakeBBS):
    def __init__(self, dists=('WW',)):
        super().__init__(dists)
        self.parts = []
        self.cfg.update(attach_bl=True)

    def submit_user_7plus(self, sender, typ, to, at, parts, src=''):
        self.parts.append((sender, typ, to, at, [p[0] for p in parts], src))
        return {'ok': True, 'mids': list(range(len(parts))), 'text_key': ''}


def mail(files=(), text='Anbei die Datei.\n', subject='Datei'):
    msg = EmailMessage()
    msg['Subject'] = subject
    if text is not None:
        msg.set_content(text)
    for name, data in files:
        if text is None and not msg.is_multipart() and msg.get_payload() is None:
            msg.set_content(data, maintype='application', subtype='octet-stream', filename=name)
            continue
        msg.add_attachment(data, maintype='application', subtype='octet-stream', filename=name)
    return bytes(msg).replace(b'\n', b'\r\n').replace(b'\r\r\n', b'\r\n')


def world7(cfg=None, pms=None):
    ctx, _old = world(cfg)
    bbs = FakeBBS7()
    bbs.cfg.update(pms or {})
    ctx.submitter._get_bbs = lambda: bbs
    return ctx, bbs


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        p = mock.patch('cfg.constant.CFG_bbs_data_path', self.tmp + '/')
        p.start()
        self.addCleanup(p.stop)


class Parse(unittest.TestCase):
    def test_files_with_the_text(self):
        subject, text, files = ms.parse_message(mail([('a.bin', SMALL), ('b.txt', b'xyz')]), files=True)
        self.assertEqual((subject, text), ('Datei', 'Anbei die Datei.\n'))
        self.assertEqual(files, [('a.bin', SMALL), ('b.txt', b'xyz')])
        self.assertEqual(ms.parse_message(mail()), ('Datei', 'Anbei die Datei.\n'))     # NNTP form unchanged

    def test_nntp_post_still_refuses_files(self):
        with self.assertRaises(ms.Refused) as ref:
            ms.parse_message(mail([('a.bin', SMALL)]))
        self.assertEqual((ref.exception.code, ref.exception.status), ('554', '5.7.0'))

    def test_html_with_inline_image_is_dropped_with_the_html(self):
        msg = EmailMessage()
        msg['Subject'] = 'x'
        msg.set_content('Text\n')
        msg.add_alternative('<p><img src="cid:i1"></p>', subtype='html')
        msg.get_payload()[1].add_related(b'GIF89a', maintype='image', subtype='gif', cid='<i1>')
        self.assertEqual(ms.parse_message(bytes(msg), files=True), ('x', 'Text\n', []))

    def test_nameless_and_nested(self):
        raw = mail([('', b'abc')])
        self.assertEqual(ms.parse_message(raw, files=True)[2], [('file1', b'abc')])
        inner = EmailMessage()
        inner['Subject'] = 'inner'
        inner.set_content('x')
        outer = EmailMessage()
        outer['Subject'] = 'y'
        outer.set_content('z')
        outer.add_attachment(inner)
        with self.assertRaises(ms.Refused):
            ms.parse_message(bytes(outer), files=True)


class Session(Base):
    def test_pn_with_files_text_then_parts(self):
        ctx, bbs = world7()
        s = logged_in(ctx)
        reply = send(s, ['MD2ABC@MD2BBS', 'MD3ABC@MD3BBS'], mail([('../../etc/Bild 1.bin', SMALL)]))
        self.assertEqual(code(reply), b'250')
        self.assertEqual([m[2] for m in bbs.sent], ['MD2ABC', 'MD3ABC'])
        self.assertEqual([(p[0], p[1], p[2], p[5]) for p in bbs.parts],
                         [(CALL, 'P', 'MD2ABC', 'SMTP'), (CALL, 'P', 'MD3ABC', 'SMTP')])
        title = bbs.parts[0][4][0]
        self.assertTrue(title.startswith('Bild_1.'), title)                # the path is gone (KANN 5)
        self.assertNotIn('..', title)
        [audit] = [a for a in ctx.sec.calls if a[0] == 'audit']
        detail = audit[3]
        self.assertEqual((detail['files'], detail['parts']), (1, 1))
        self.assertGreaterEqual(detail['air_min'], 1)
        self.assertNotIn('Bild', repr(audit))

    def test_files_only_no_empty_text_mail(self):
        ctx, bbs = world7()
        s = logged_in(ctx)
        raw = (b'Subject: nur Datei\r\nContent-Type: application/octet-stream\r\n'
               b'Content-Disposition: attachment; filename="a.bin"\r\nContent-Transfer-Encoding: base64\r\n\r\n'
               b'AAECAwQ=\r\n')
        self.assertEqual(code(send(s, ['MD2ABC@MD2BBS'], raw)), b'250')
        self.assertEqual((bbs.sent, len(bbs.parts)), ([], 1))

    def test_bulletin_files_need_the_switch(self):
        ctx, bbs = world7(pms={'attach_bl': False})
        s = logged_in(ctx)
        reply = send(s, ['AMSAT@WW'], mail([('a.bin', SMALL)]))
        self.assertEqual(reply.data, b'554 5.7.0 attachments not allowed in bulletins\r\n')
        self.assertEqual((bbs.sent, bbs.parts), ([], []))
        self.assertIn(('cmd_denied', 'attach'), [(e[2], e[3].get('reason')) for e in ctx.sec.calls
                                                if e[0] == 'report'])
        # a PN in the same box still takes files
        self.assertEqual(code(send(s, ['MD2ABC@MD2BBS'], mail([('a.bin', SMALL)]))), b'250')

    def test_bulletin_limits_and_day(self):
        ctx, bbs = world7(pms={'attach_bl_max_kb': 1, 'attach_bl_day_max': 1})
        s = logged_in(ctx)
        self.assertEqual(send(s, ['AMSAT@WW'], mail([('a.bin', noise(2048))])).data,
                         b'552 5.3.4 attachment too big for a bulletin\r\n')
        bbs.cfg['attach_bl_max_kb'] = 64
        self.assertEqual(code(send(s, ['AMSAT@WW'], mail([('a.bin', SMALL)]))), b'250')
        self.assertEqual(attach.bl_day_count(bbs).used(CALL), 1)
        self.assertEqual(send(s, ['AMSAT@WW'], mail([('a.bin', SMALL)])).data,
                         b'452 4.5.3 day limit of bulletin files reached\r\n')
        self.assertEqual(len(bbs.parts), 1)

    def test_whole_mail_refused_nothing_stored(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('x.txt', b'abc')
        enc = bytearray(buf.getvalue())
        enc[6] |= 1                                     # the encryption flag: local header ...
        central = enc.find(b'PK\x01\x02')
        enc[central + 8] |= 1                           # ... and central directory
        cases = (([('x.zip', bytes(enc))], b'554 5.7.0 encrypted ZIP not allowed'),
                 ([('a.bin', b'')], b'554 5.6.0 attachment empty or not readable'),
                 ([('big.bin', noise(attach.MAX_FILE + 1024))], b'552 5.3.4 attachment too big'))
        for files, want in cases:
            ctx, bbs = world7({'max_size': 4 * 1024 * 1024})
            s = logged_in(ctx)
            with self.subTest(want):
                self.assertEqual(send(s, ['MD2ABC@MD2BBS'], mail(files)).data, want + b'\r\n')
                self.assertEqual((bbs.sent, bbs.parts), ([], []))

    def test_parts_refused_counts_as_failed(self):
        ctx, bbs = world7()
        bbs.submit_user_7plus = lambda *a, **k: {'ok': False, 'mids': [], 'text_key': 'bbs_err_store'}
        s = logged_in(ctx)
        self.assertEqual(send(s, ['MD2ABC@MD2BBS'], mail([('a.bin', SMALL)])).data,
                         b'554 5.0.0 refused by the box\r\n')


class Box(Base):
    """ BBS.submit_user_7plus: the address as submit_user_msg, one mail per part, the forward after the text """

    def bbs(self):
        from bbs.bbs_main import BBS
        import threading
        bbs = BBS.__new__(BBS)
        bbs._logTag = 'test> '
        bbs._pms_cfg = {'web_bl_dist': ['WW']}
        bbs._own_bbs_address = 'MD1BOX.#BLN.DEU.EU'
        bbs._user_msg_lock = threading.Lock()
        bbs._user_msg_q, bbs._user_7p_q, bbs._user_7p_held = [], [], 0
        bbs.check_address = lambda typ, to, at='': {'ok': to != 'MD9BAD', 'receiver': to, 'recipient_bbs': at,
                                                    'text_key': 'bbs_err_addr'}
        stored = []
        bbs.new_msg = lambda struc: stored.append(struc) or len(stored)
        bbs.del_sv_by_MID = mock.Mock(return_value=True)
        bbs.add_local_msg_to_fwd_by_id = mock.Mock(return_value=True)
        bbs.add_cli_msg_to_fwd_by_id = mock.Mock(return_value=True)
        return bbs, stored

    def test_parts_after_the_text_no_footer_no_cc(self):
        bbs, stored = self.bbs()
        bbs._user_msg_q.append(99)
        res = bbs.submit_user_7plus(CALL, 'P', 'MD2ABC', 'MD2BBS', [('a 1/2', b'\xb0code'), ('a 2/2', b'x')],
                                    src='SMTP')
        self.assertEqual(res, {'ok': True, 'mids': [1, 2], 'text_key': ''})
        self.assertEqual([(m['subject'], m['msg'], m['sender'], m['receiver']) for m in stored],
                         [('a 1/2', b'\xb0code', CALL, 'MD2ABC'), ('a 2/2', b'x', CALL, 'MD2ABC')])
        order = []
        bbs.add_cli_msg_to_fwd_by_id.side_effect = lambda mid, *a: order.append(('text', mid)) or True
        bbs.add_local_msg_to_fwd_by_id.side_effect = lambda mid, *a: order.append(('part', mid)) or True
        bbs._was_bl_no_route = lambda mid: False
        bbs._user_msg_task()
        self.assertEqual(order, [('text', 99), ('part', 1), ('part', 2)])

    def test_address_and_web_bl_dist(self):
        bbs, stored = self.bbs()
        self.assertFalse(bbs.submit_user_7plus(CALL, 'P', 'MD9BAD', '', [('a', b'x')])['ok'])
        self.assertEqual(bbs.submit_user_7plus(CALL, 'B', 'AMSAT', 'EU', [('a', b'x')])['text_key'],
                         'bbs_err_web_bl_dist')
        self.assertFalse(bbs.submit_user_7plus('kein call', 'P', 'MD2ABC', '', [('a', b'x')])['ok'])
        self.assertEqual(stored, [])
        self.assertTrue(bbs.submit_user_7plus(CALL, 'B', 'AMSAT', 'WW', [('a', b'x')])['ok'])

    def test_half_a_set_is_taken_back(self):
        """ SECURITY>BBS-68 KANN 3: the third part fails -> the two stored are deleted, none to the forward """
        for fail in (lambda: None, lambda: (_ for _ in ()).throw(OSError('db'))):
            bbs, stored = self.bbs()
            real = bbs.new_msg
            bbs.new_msg = lambda struc, real=real, fail=fail: fail() if len(stored) == 2 else real(struc)
            try:
                res = bbs.submit_user_7plus(CALL, 'P', 'MD2ABC', '', [('a', b'1'), ('b', b'2'), ('c', b'3')])
            except OSError:
                res = None
            if res is not None:
                self.assertEqual(res, {'ok': False, 'mids': [], 'text_key': 'bbs_err_store'})
            self.assertEqual([c.args[0] for c in bbs.del_sv_by_MID.call_args_list], [1, 2])
            self.assertEqual((bbs._user_7p_q, bbs._user_7p_held), ([], 0))

    def test_places_taken_before_storing(self):
        """ SECURITY>BBS-68 KANN 2: a second sender while the first one stores sees its places as taken """
        bbs, stored = self.bbs()
        bbs.USER_7P_Q_MAX = 3
        seen = []
        real = bbs.new_msg

        def slow(struc):
            if not seen:
                seen.append(bbs.submit_user_7plus('MD3XYZ', 'P', 'MD2ABC', '', [('x', b'1'), ('y', b'2')]))
            return real(struc)
        bbs.new_msg = slow
        self.assertTrue(bbs.submit_user_7plus(CALL, 'P', 'MD2ABC', '', [('a', b'1'), ('b', b'2')])['ok'])
        self.assertFalse(seen[0]['ok'])
        self.assertEqual((len(bbs._user_7p_q), bbs._user_7p_held), (2, 0))

    def test_queue_full_stores_nothing(self):
        bbs, stored = self.bbs()
        bbs._user_7p_q.extend(range(bbs.USER_7P_Q_MAX))
        self.assertFalse(bbs.submit_user_7plus(CALL, 'P', 'MD2ABC', '', [('a', b'x')])['ok'])
        self.assertEqual(stored, [])


if __name__ == '__main__':
    unittest.main()
