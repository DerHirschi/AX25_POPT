"""R43 stage A: read facade of the BBS sysop area in System-Web (bbs/bbs_web_sysop.py).

Allowlist (no secret, no PN text), fail closed per section, texts from the net cleaned, addresses masked, fp.
Invented calls (MD1BBS, MD2BBS, MD3..), RFC 5737 addresses only.
"""
import ast
import os
import unittest

from bbs import bbs_web_sysop as ws
from tests.log_assert import assert_no_logs

ESC = '\x1b[2J'


class FakeDB:
    def __init__(self):
        self.calls = []
        self.fwd_q = [
            ('B1-MD2BBS', 'B1', 'MD3ABC', 'MD1BBS', 'ALL', 'WW', 'MD2BBS', 'B', 'Gr\x81\xe1e' + ESC, 900, 'F', None),
            ('P1-MD2BBS', 'P1', 'MD3ABC', 'MD1BBS', 'MD4XYZ', 'MD2BBS', 'MD2BBS', 'P', 'Hallo', 120, 'S+', None),
            ('P2-MD5BBS', 'P2', 'MD3ABC', 'MD1BBS', 'MD6XYZ', 'MD5BBS', 'MD5BBS', 'P', 'Test', 80, 'EE',
             '2026-12-22 10:00:00'),
            ('P3-MD2BBS', 'P3', 'MD3ABC', 'MD1BBS', 'MD4XYZ', 'MD2BBS', 'MD2BBS', 'P', 'gone', 80, 'DL', None),
        ]
        self.in_rows = {
            'B': [(12, 'B12', 'MD3ABC', 'MD5BBS', 'ALL', 'WW', b'Gr\xc3\xbc\xc3\x9fe', 900, None,
                   '2026-12-22 10:00:00', 0)],
            'P': [(11, 'P11', 'MD3ABC', 'MD5BBS', 'MD4XYZ', 'MD1BBS', b'Privat', 300, None,
                   '2026-12-22 09:00:00', 1)],
        }
        self.bodies = {12: (b'R:261222/1000Z @:MD5BBS\r\n\r\n', b'Text\x1b[2J mit Umlaut \xc3\xbc\r')}

    def pms_get_active_fwd_q_for_GUI(self):
        self.calls.append('queue')
        return list(self.fwd_q)

    def bbs_hold_list(self, limit):
        return [(7, 'H7', 'MD3ABC', 'MD5BBS', 'MD4XYZ', 'MD1BBS', 'P', b'Spam?' + ESC.encode(), 50, 'rule:spam',
                 '2026-12-22 08:00:00')]

    def bbs_hold_log_list(self, limit):
        return [('2026-12-22 08:30:00', 'H6', 6, 'release', 'rule:spam', 'MD1BBS', 'gui')]

    def bbs_web_in_page(self, typ, to_call=None, subject_like=None, exclude_flags=(), before_id=None, limit=50):
        self.calls.append(('page', typ, to_call, subject_like, tuple(exclude_flags), before_id, limit))
        return list(self.in_rows.get(typ, []))

    def bbs_web_in_get(self, msg_id, typ, to_call=None, exclude_flags=()):
        self.calls.append(('get', msg_id, typ))
        for row in self.in_rows.get(typ, []):         # like the DB: the typ is part of the WHERE clause
            if row[0] == msg_id:
                return row + self.bodies.get(msg_id, (b'', b'secret pn text'))
        return None


class FakeBBS:
    def __init__(self, db=None):
        self.db = db or FakeDB()
        self.snap = {
            'ts': 1, 'bbs_call': 'MD1BBS', 'h_addr': 'MD1BBS.#TST.DEU.EU', 'fwd_on': True, 'fwd_paused': False,
            'active': 1, 'new': 2, 'hold': 1, 'queue': 3, 'more': 0,
            'bbs_pw': 'k3x9qZt7', 'sf_pw': 'k3x9qZt7',                       # must never leave the facade
            'partners': [
                {'call': 'MD2BBS', 'port_id': 0, 'state': 'error', 'progress': '', 'q_pn': 1, 'q_bl': 2,
                 'last_ts': 1766390000, 'last_ok': False, 'next_ts': None, 'errors': 2,
                 'reason': 'connect to 192.0.2.7:10093 refused' + ESC, 'speed': {'bps': 1},
                 'bbs_pw': 'k3x9qZt7', 'fwdneg_code': '123456'},
            ]}

    def get_status_snapshot(self):
        return self.snap

    def get_db(self):
        return self.db


def facade(bbs):
    return ws.BbsSysopRead(lambda: bbs)


class Allowlist(unittest.TestCase):
    def setUp(self):
        self.bbs = FakeBBS()
        self.f = facade(self.bbs)

    def test_overview_fields_only(self):
        out = self.f.overview()
        self.assertEqual(tuple(out), ws.FIELDS['overview'])
        self.assertEqual((out['partners'], out['errors'], out['queue']), (1, 1, 3))

    def test_partner_no_secret_and_masked(self):
        item = self.f.partners()['items'][0]
        self.assertEqual(tuple(k for k in item if k != 'fp'), ws.FIELDS['partner'])
        text = repr(self.f.partners()) + repr(self.f.overview())
        for secret in ('k3x9qZt7', '123456', 'bbs_pw', 'fwdneg'):
            self.assertNotIn(secret, text)
        self.assertNotIn('192.0.2.7', item['reason'])
        self.assertNotIn('\x1b', item['reason'])

    def test_every_section_only_allowlisted_keys(self):
        q = self.f.queue()['items'][0]
        self.assertEqual(set(q) - {'fp'}, set(ws.FIELDS['queue']))
        h = self.f.hold()
        self.assertEqual(set(h['items'][0]) - {'fp'}, set(ws.FIELDS['hold']))
        self.assertEqual(set(h['log'][0]), set(ws.FIELDS['hold_log']))
        m = self.f.mail('P')['items'][0]
        self.assertEqual(set(m) - {'fp'}, set(ws.FIELDS['mail']))
        b = self.f.bulletin(12)
        self.assertEqual(set(b) - {'fp'}, set(ws.FIELDS['bulletin']))

    def test_stage_a_roles_are_reads_only(self):
        self.assertTrue(ws.ROLES)
        reads = {route for route, action in ws.ROLES if action == 'read'}
        self.assertTrue(all(ws.ROLES[(r, 'read')] == 'viewer' for r in reads))
        # stage B2 hold (F3: set operator, the rest admin) and B3 mail trash (F2, admin)
        self.assertEqual({k: v for k, v in ws.ROLES.items() if k[1] != 'read'},
                         {('hold', 'set'): 'operator', ('hold', 'release'): 'admin', ('hold', 'discard'): 'admin',
                          ('hold', 'restore'): 'admin', ('mail', 'trash'): 'admin', ('mail', 'untrash'): 'admin'})


class Queue(unittest.TestCase):
    def setUp(self):
        self.f = facade(FakeBBS())

    def test_done_rows_left_out_and_partner_filter(self):
        out = self.f.queue()
        self.assertEqual([i['bid'] for i in out['items']], ['B1', 'P2'])
        self.assertEqual(out['total'], 2)
        self.assertEqual([i['bid'] for i in self.f.queue('md5bbs')['items']], ['P2'])
        self.assertEqual([i['pending'] for i in out['items']], [True, False])
        self.assertIsInstance(out['items'][1]['tx_ts'], int)

    def test_pn_subject_hidden(self):
        items = self.f.queue()['items']
        self.assertIsNone(items[1]['subject'])                     # P2 is a PN
        self.assertNotIn("'Test'", repr(items))
        hold = self.f.hold()['items'][0]                           # a held PN
        self.assertIsNone(hold['subject'])
        self.assertTrue(hold['subject_hidden'] and items[1]['subject_hidden'] and not items[0]['subject_hidden'])
        self.assertNotIn('Spam', repr(hold))

    def test_subject_decoded_and_cleaned(self):
        subject = self.f.queue()['items'][0]['subject']
        self.assertTrue(subject.startswith('Grüße'), subject)     # CP437 from another box
        self.assertNotIn('\x1b', subject)


class Mail(unittest.TestCase):
    def setUp(self):
        self.db = FakeDB()
        self.f = facade(FakeBBS(self.db))

    def test_pn_list_has_no_text_no_subject(self):
        out = self.f.mail('P', subject='Pri', to_call='md4xyz')
        item = out['items'][0]
        self.assertNotIn('body', item)
        self.assertIsNone(item['subject'])
        self.assertTrue(item['subject_hidden'])
        self.assertNotIn('secret pn text', repr(out))
        self.assertNotIn('Privat', repr(out))
        # no subject search in PNs (the hits would tell the subject)
        self.assertEqual(self.db.calls[-1], ('page', 'P', 'MD4XYZ', None, ('DL',), None, ws.PAGE_MAX))

    def test_bulletin_list_keeps_subject_and_search(self):
        item = self.f.mail('B', subject='Gr')['items'][0]
        self.assertEqual(item['subject'], 'Grüße')
        self.assertFalse(item['subject_hidden'])
        self.assertEqual(self.db.calls[-1][3], 'Gr')

    def test_bad_typ_and_before(self):
        self.assertEqual(self.f.mail('X'), {'items': [], 'next': None})
        self.f.mail('B', before=True)
        self.assertIsNone(self.db.calls[-1][5])
        self.f.mail('B', before=12)
        self.assertEqual(self.db.calls[-1][5], 12)

    def test_bulletin_text_cleaned_and_utf8(self):
        out = self.f.bulletin(12)
        self.assertIn('Text', out['body'])
        self.assertIn('ü', out['body'])
        self.assertNotIn('\x1b', out['body'])
        self.assertEqual(out['subject'], 'Grüße')

    def test_never_a_pn_text(self):
        self.assertIsNone(self.f.bulletin(11))                      # 11 is a PN
        self.assertEqual(self.db.calls[-1], ('get', 11, 'B'))
        for bad in (0, -1, True, '12', None):
            self.assertIsNone(self.f.bulletin(bad))


class FailClosed(unittest.TestCase):
    def test_no_bbs(self):
        f = ws.BbsSysopRead(lambda: None)
        with self.assertLogs('PoPT', 'ERROR'):
            for fnc in (f.overview, f.partners, f.queue, f.hold, lambda: f.mail('B'), lambda: f.bulletin(12)):
                self.assertIsNone(fnc())

    def test_one_section_fails_others_stay(self):
        bbs = FakeBBS()

        def broken():
            raise RuntimeError('db down 192.0.2.9')
        bbs.db.pms_get_active_fwd_q_for_GUI = broken
        f = facade(bbs)
        with self.assertLogs('PoPT', 'ERROR') as logs:
            self.assertIsNone(f.queue())
        self.assertNotIn('192.0.2.9', '\n'.join(logs.output))
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            self.assertIsNotNone(f.overview())
            self.assertIsNotNone(f.hold())


class Fingerprint(unittest.TestCase):
    def test_fp_follows_the_visible_row(self):
        bbs = FakeBBS()
        f = facade(bbs)
        first = f.partners()['items'][0]['fp']
        self.assertEqual(f.partners()['items'][0]['fp'], first)
        bbs.snap['partners'][0]['q_bl'] = 3
        self.assertNotEqual(f.partners()['items'][0]['fp'], first)
        bbs.snap['partners'][0]['q_bl'] = 2
        bbs.snap['partners'][0]['bbs_pw'] = 'other'                 # not visible: fp unchanged
        self.assertEqual(f.partners()['items'][0]['fp'], first)


class NoUiImports(unittest.TestCase):
    def test_module_imports(self):
        path = os.path.join(os.path.dirname(ws.__file__), 'bbs_web_sysop.py')
        tree = ast.parse(open(path, encoding='utf-8').read())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split('.')[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module.split('.')[0])
        self.assertFalse(names & {'tkinter', 'gui', 'web', 'PoPT'}, names)


if __name__ == '__main__':
    unittest.main()
