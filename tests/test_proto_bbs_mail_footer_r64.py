"""
PRIO 90 mail footer, R64 addendum E10-E13 (doc/protokolle/bbs_mail_fusszeile.md, 3.2, 3.4, 3.5, 9.2 T2/T12a/T12b,
9.3): independent tests of DEV-Testwache from the spec only. They skip (skipUnless) until the functions exist.
T12a (note_rx_footer) follows when the test interface names the form of msg. Calls MD<n>xxx only.
"""
import importlib
import math
import unittest

from cfg_tmpdir import TmpDataDirMixin
from log_assert import assert_no_logs


def _get(module, name):
    try:
        return getattr(importlib.import_module(module), name, None)
    except ImportError:
        return None


ADD = _get('bbs.bbs_mail_footer', 'add_footer')
STORE = _get('UserDB.userdb_mail_hint', 'store_mail_hint')
HINT_OF = _get('UserDB.userdb_mail_hint', 'mail_hint_of')
VER = '2.127.80'
SEP = '-' * 40
CR = '\r'
CFG = {'on': True, 'full_version': True, 'machine': True, 'bl': True, 'auto': True, 'extra': ''}


def add(body, kind='user', typ='P'):
    return ADD(body, cfg=dict(CFG), ver=VER, cs=4, feats='7N', auto=False, kind=kind, typ=typ)


def _e11_built():
    """ the 7PLUS fix of DEV-BBS (E11) is there. Probe with one plain case only; the test class checks all the
        others. KOORDINATION: skipUnless until DEV-BBS delivers; drop this gate when the fix is merged """
    if ADD is None:
        return False
    try:
        body = 'x' + CR + 'go_7+. 001 of 001 probe.bin' + CR
        return add(body) == body
    except Exception:
        return False


# ===================================================================== 3.2 / E11: no block on 7PLUS code (T2)
@unittest.skipUnless(_e11_built(), 'E11 (no block on a mail with 7PLUS code) not built yet (DEV-BBS)')
class SevenPlusTextTest(unittest.TestCase):
    CODE = ['go_7+. 001 of 003 file.zip 0012345 1234 (7PLUS v2.2)',
            '  go_7+. 001 of 001 x.bin',                 # leading spaces
            ' STOP_7+. (file.zip/01 of 03)',             # any case
            'Go_7+. 001 of 001 x.bin',
            'stop_7+. (x.bin/01 of 01)']

    def test_e11_mail_with_7plus_code_stays_as_it_is(self):
        for line in self.CODE:
            for kind, typ in (('user', 'P'), ('user', 'B'), ('auto', 'P')):
                body = 'Hello' + CR + line + CR + 'more' + CR
                with self.subTest(line=line, kind=kind, typ=typ), assert_no_logs(self, 'PoPT', 'DEBUG'):
                    self.assertEqual(add(body, kind, typ), body)

    def test_e11_counter_marker_inside_a_line_is_no_code(self):
        body = 'look: x go_7+. y and a stop_7+. z' + CR
        out = add(body)
        self.assertTrue(out.startswith(body))
        self.assertIn(SEP, out)

    def test_e11_counter_plain_mail_gets_the_block(self):
        self.assertIn(SEP, add('Hello'))


# ===================================================================== 3.5 / E13: reading the hint (T12b)
@unittest.skipUnless(STORE and HINT_OF, 'UserDB/userdb_mail_hint.py (store_mail_hint, mail_hint_of) not built yet')
class HintReadTest(TmpDataDirMixin, unittest.TestCase):
    HINT = {'v': 1, 'sw': VER, 'cs': 4, 'f': '7N'}

    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        self.ent = self.db.get_entry('MD1BBS', add_new=True)

    def test_t12b_stored_hint_read_back(self):
        self.assertTrue(STORE(self.db, 'MD1BBS', dict(self.HINT), 1798000000.0))
        got = HINT_OF(self.ent)
        self.assertEqual((str(got['sw']), str(got['cs']), got['f'], got['src']), (VER, '4', '7N', 'mail'))
        self.assertEqual(float(got['ts']), 1798000000.0)

    def test_t12b_missing_field_is_empty(self):
        self.assertEqual(HINT_OF(self.ent), {})
        self.assertEqual(HINT_OF(None), {})

    def test_t12b_broken_field_is_empty(self):
        good = {'sw': VER, 'f': '7N', 'cs': 4, 'a': 0, 'ts': 1798000000.0, 'src': 'mail'}
        broken = {
            'sw too long': dict(good, sw='1.' * 10 + '1'),
            'sw not a version': dict(good, sw='2.127.80; rm'),
            'cs 12': dict(good, cs=12),
            'cs text': dict(good, cs='x'),
            'ts nan': dict(good, ts=math.nan),
            'ts inf': dict(good, ts=math.inf),
            'ts text': dict(good, ts='today'),
            'src other': dict(good, src='sid'),
            'src missing': {k: v for k, v in good.items() if k != 'src'},
            'not a dict': 'PoPT: v=1 sw=2.127.80 cs=4',
            'list': [VER, 4],
        }
        for name, value in broken.items():
            with self.subTest(name):
                self.ent.mail_hint = value              # a hand-edited UserDB.json is loaded as it is
                self.assertEqual(HINT_OF(self.ent), {})
        self.ent.mail_hint = dict(good)                 # counter: the same field unbroken is read
        self.assertEqual(str(HINT_OF(self.ent)['sw']), VER)

    def test_t12b_not_in_the_user_db_exchange(self):
        STORE(self.db, 'MD1BBS', dict(self.HINT), 1798000000.0)
        self.ent.Name = 'Box'                           # a public field changes too: there is something to export
        exported = repr(self.db.export_changes(0, 1000))
        self.assertNotIn('mail_hint', exported)
        self.assertNotIn(VER, exported)
        try:
            from UserDB.sync.merge import export_delta
        except ImportError:
            return
        delta = repr(export_delta(self.db, 0))
        self.assertNotIn('mail_hint', delta)
        self.assertNotIn(VER, delta)

    def test_t12b_store_only_under_the_given_partner(self):
        """ 3.4 / 9.3: bbs_call is the partner's call; nothing else in the DB gets a hint """
        other = self.db.get_entry('MD2BBS', add_new=True)
        STORE(self.db, 'MD1BBS', dict(self.HINT), 1798000000.0)
        self.assertEqual(HINT_OF(other), {})


# ===================================================================== 3.4 / E10: source of the hint (T12a)
def _rx_built():
    try:
        from bbs.bbs_main import BBS
        return hasattr(BBS, 'note_rx_footer') and HINT_OF is not None and ADD is not None
    except ImportError:
        return False


@unittest.skipUnless(_rx_built(), 'BBS.note_rx_footer (R64) not built yet')
class HintSourceTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        from bbs.bbs_main import BBS
        self.udb = UserDB()
        for c in ('MD1BBS', 'MD2BBS', 'MD3BBS'):
            self.udb.get_entry(c, add_new=True)
        self.bbs = BBS.__new__(BBS)
        self.bbs._logTag, self.bbs._pms_cfg = 'T: ', {'user': 'MD1BBS'}
        self.bbs.get_userDB = lambda: self.udb

    def hint(self, call):
        return HINT_OF(self.udb.get_entry(call, add_new=False))

    def mail(self, sender='MD2BBS.#HH.DEU.EU', typ='B', to='DL', body=None, eol='\n', **kw):
        body = add('Hi', typ=typ) if body is None else body
        m = {'message_type': typ, 'sender_bbs': sender, 'recipient_bbs': to,
             'msg': body.replace('\r', eol).encode('ascii')}
        m.update(kw)
        return m

    def test_t12a_direct_from_its_sender_bbs(self):
        for n, (sender, partner, eol) in enumerate((('MD2BBS.#HH.DEU.EU', 'MD2BBS', '\n'),
                                                    ('MD2BBS', 'MD2BBS-1', '\r\n'),
                                                    ('md2bbs-3.#hh.deu.eu', 'MD2BBS', '\r'))):
            with self.subTest(sender=sender, partner=partner):
                from UserDB import userdb_mail_hint
                userdb_mail_hint.reset()
                self.udb.get_entry('MD2BBS', add_new=False).mail_hint = None
                self.assertIs(self.bbs.note_rx_footer(self.mail(sender, eol=eol), partner), True)
                self.assertEqual(str(self.hint('MD2BBS')['sw']), VER)
        self.assertEqual(self.hint('MD1BBS'), {})
        self.assertEqual(self.hint('MD3BBS'), {})

    def test_t12a_pn_to_us(self):
        for to in ('', 'MD1BBS.#HH.DEU.EU', 'MD1BBS'):
            with self.subTest(to=to):
                from UserDB import userdb_mail_hint
                userdb_mail_hint.reset()
                self.assertIs(self.bbs.note_rx_footer(self.mail(typ='P', to=to), 'MD2BBS'), True)

    def test_t12a_counter_nothing_read(self):
        cases = {
            'several hops / forged @BBS': (self.mail('MD2BBS.#HH.DEU.EU'), 'MD3BBS'),
            'no sender bbs': (self.mail(''), 'MD2BBS'),
            'no partner (local, import)': (self.mail(), ''),
            'partner None (passive)': (self.mail(), None),
            'own mail': (self.mail('MD1BBS.#HH.DEU.EU'), 'MD1BBS'),
            'pn in transit': (self.mail(typ='P', to='MD3BBS.#HH.DEU.EU'), 'MD2BBS'),
            'type T': (self.mail(typ='T'), 'MD2BBS'),
            'held': (self.mail(hold=True), 'MD2BBS'),
            'flag H': (self.mail(flag='H'), 'MD2BBS'),
            'no footer': (self.mail(body='Hi\r'), 'MD2BBS'),
            'footer not at the end (more than one line after it, T11)': (self.mail(body=add('Hi', typ='B') + 'P.S. more\rand more\rand even more text\r'), 'MD2BBS'),
        }
        for name, (m, partner) in cases.items():
            with self.subTest(name):
                self.assertIs(self.bbs.note_rx_footer(m, partner), False)
        for c in ('MD1BBS', 'MD2BBS', 'MD3BBS'):
            self.assertEqual(self.hint(c), {}, c)
        # the brake was not counted: the first real one is stored at once
        self.assertIs(self.bbs.note_rx_footer(self.mail(), 'MD2BBS'), True)

    def test_t12a_forged_never_sets_another_station(self):
        """ MD3BBS brings a mail that claims MD2BBS: neither MD2BBS nor MD3BBS gets a hint """
        self.assertIs(self.bbs.note_rx_footer(self.mail('MD2BBS.#HH.DEU.EU'), 'MD3BBS'), False)
        self.assertEqual((self.hint('MD2BBS'), self.hint('MD3BBS')), ({}, {}))

    def test_t12a_brake_one_per_bbs_and_hour(self):
        self.assertIs(self.bbs.note_rx_footer(self.mail(), 'MD2BBS'), True)
        self.assertIs(self.bbs.note_rx_footer(self.mail(), 'MD2BBS'), False)

    def test_t12a_never_raises(self):
        for m in ({}, {'msg': None, 'message_type': 'B', 'sender_bbs': 'MD2BBS'}, None,
                  {'msg': b'\xff\xfe' * 50, 'message_type': 'B', 'sender_bbs': 'MD2BBS', 'recipient_bbs': 'DL'}):
            with self.subTest(m=repr(m)[:40]):
                self.assertIs(self.bbs.note_rx_footer(m, 'MD2BBS'), False)
        self.bbs.get_userDB = lambda: None
        self.assertIs(self.bbs.note_rx_footer(self.mail(), 'MD2BBS'), False)


if __name__ == '__main__':
    unittest.main()
