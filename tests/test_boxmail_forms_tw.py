""" TESTWACHE-213 M3 + M5 (hub part): the lists of other box programs (KOORDINATION>CORE-311/316).

M3: the fixture set tests/data/boxmail_lists/forms.json - invented lists of PoPT, FBB, OpenBCM (two boards with the
same numbers) and LinBPQ, written after the column order of their lists, calls MD<n>xxx only, the rows a reader sees
written by hand (not by a parser).

M5 (this file: over the core's hub as the RX/TX path feeds it, frames as PacLen 60; the mock-up / delay forms over
the harness are in test_boxmail_harness_tw): every form a) is taken with the rows a reader sees, b) in frames of 60
and 80, d) no false hits - the same lines inside a chat line, in a mail the box sends on 'R n', on an incoming
connection (own box). Maßstab: handbook "Seitenleiste: Box-Mails" ("Die Listen von FBB und OpenBCM erkennt PoPT an
ihrer Kopfzeile", unknown boxes: only clear blocks of 3 lines or more, nothing guessed); fields that the tolerant
parser leaves empty when they are not clear (flag) are not looked at.

Findings (red as expected failures, reported to KOORDINATION, owner proposals there):
  213-M5-1 a LinBPQ list (date in the second column, before type and size) is not taken at all.
  213-M5-2 OpenBCM numbers per board: the list of a second board overwrites the rows of the first one (the store
           keys a box's rows by number only, V6).
"""
import json
import os
import re
import shutil
import tempfile
import unittest
from types import SimpleNamespace as NS

from core.boxmail import hub as hub_mod
from core.boxmail.store import BoxMailStore

OWN = 'MD1USR'
FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'boxmail_lists', 'forms.json')
with open(FIX, encoding='ascii') as _fh:
    FORMS = json.load(_fh)['forms']
FIELDS = ('to', 'at', 'frm', 'date', 'title', 'size')
KNOWN_BPQ = '213-M5-1: a LinBPQ list (date before type and size) is not taken (parse_loose stops at the date)'
KNOWN_BOARD = '213-M5-2: OpenBCM numbers per board, the second board overwrites the first (store key = number)'


def text(form: dict, eol: str = '\r') -> bytes:
    return (eol.join(form['lines']) + eol + form['prompt']).encode('ascii')


def frames(data: bytes, paclen: int) -> list:
    return [data[i:i + paclen] for i in range(0, len(data), paclen)]


def want(form: dict) -> dict:
    return {r['nr']: tuple(r[f] for f in FIELDS) for r in form['rows']}


# ====================================================================== M3 the fixture set
class TestFixtures(unittest.TestCase):
    _CALLISH = re.compile(r'\b[A-Z]{1,2}\d[A-Z]{1,4}\b')

    def test_forms_present(self):
        self.assertEqual(set(FORMS), {'popt', 'fbb', 'openbcm', 'openbcm_board2', 'bpq'})

    def test_only_test_calls_and_no_addresses(self):
        raw = open(FIX, encoding='ascii').read()
        self.assertNotIn('192.' + '168.', raw)            # no LAN address
        for word in set(self._CALLISH.findall(raw)):
            self.assertRegex(word, r'^MD\d[A-Z]{1,3}\Z', word)

    def test_rows_are_lines_of_the_list(self):
        for name, form in FORMS.items():
            with self.subTest(form=name):
                nrs = [r['nr'] for r in form['rows']]
                self.assertEqual(len(set(nrs)), len(nrs))
                self.assertGreaterEqual(len(nrs), 3, 'a block of 3 lines or more (LOOSE_MIN_BLOCK)')
                for r in form['rows']:
                    line = next((ln for ln in form['lines'] if ln.split()[:1] == [str(r['nr'])]), None)
                    self.assertIsNotNone(line, r)
                    for f in ('frm', 'title'):
                        self.assertIn(r[f], line)
                    self.assertLessEqual(len(line), 79)


# ====================================================================== M5 over the hub
class _Hub(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='tw213f_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.hub = hub_mod.BoxMailHub(enabled=lambda: True, clock=lambda: 100.0, publish=lambda kind, **f: 0,
                                      store_for=lambda own: BoxMailStore(os.path.join(self.dir, own),
                                                                         clock=lambda: 1000.0))
        hub_mod.attach(None, self.hub)
        self.addCleanup(hub_mod.detach)

    @staticmethod
    def conn(box: str, incoming: bool = False, ch: int = 1):
        return NS(my_call_str=OWN, to_call_str=box, ch_index=ch, user_db_ent=NS(Encoding='CP437'),
                  is_incoming_conn=incoming)

    def send(self, conn, kind: str, chunks):
        for c in chunks:
            hub_mod.boxmail_tap(conn, kind, c)
            self.hub.tick()

    def list_of(self, form: dict, paclen: int = 60, conn=None):
        conn = conn or self.conn(form['box'])
        self.send(conn, 'TX', [form['cmd'].encode('ascii') + b'\r'])
        self.send(conn, 'RX', frames(text(form), paclen))

    def rows(self, box: str) -> dict:
        return {nr: tuple(r.get(f) for f in FIELDS) for nr, r in self.hub.rows(OWN, box)[0].items()}


class TestForms(_Hub):
    """ a) + b): each form is taken with the rows a reader sees """

    def _check(self, name: str, paclen: int):
        form = FORMS[name]
        self.list_of(form, paclen)
        self.assertEqual(self.rows(form['box']), want(form))

    def test_popt(self):
        for paclen in (60, 80, 256):
            with self.subTest(paclen=paclen):
                self.setUp()
                self._check('popt', paclen)

    def test_fbb(self):
        for paclen in (60, 80, 256):
            with self.subTest(paclen=paclen):
                self.setUp()
                self._check('fbb', paclen)

    def test_openbcm(self):
        for paclen in (60, 80, 256):
            with self.subTest(paclen=paclen):
                self.setUp()
                self._check('openbcm', paclen)

    @unittest.expectedFailure       # KNOWN_BPQ (213-M5-1), reported, not fixed here
    def test_bpq(self):
        self._check('bpq', 60)

    def test_bpq_is_nothing_wrong(self):
        """ counter-check of 213-M5-1: what is not taken leaves no wrong rows behind """
        form = FORMS['bpq']
        self.list_of(form)
        got = self.rows(form['box'])
        self.assertTrue(set(got) <= set(want(form)), got)

    @unittest.expectedFailure       # KNOWN_BOARD (213-M5-2), reported, not fixed here
    def test_openbcm_two_boards_with_the_same_numbers(self):
        one, two = FORMS['openbcm'], FORMS['openbcm_board2']
        self.list_of(one)
        self.list_of(two)
        got = sorted(self.rows(one['box']).values())
        self.assertEqual(got, sorted(list(want(one).values()) + list(want(two).values())))

    def test_openbcm_second_board_alone(self):
        form = FORMS['openbcm_board2']
        self.list_of(form)
        self.assertEqual(self.rows(form['box']), want(form))


class TestNoFalseHits(_Hub):
    """ d): the same lines where they are no list """
    NAMES = ('popt', 'fbb', 'openbcm', 'bpq')

    def test_list_lines_inside_chat_lines(self):
        for name in self.NAMES:
            form = FORMS[name]
            with self.subTest(form=name):
                self.setUp()
                conn = self.conn(form['box'])
                chat = ''.join('%s> look: %s\r' % (OWN, ln) for ln in form['lines'] if ln.strip())
                self.send(conn, 'RX', frames(chat.encode('ascii'), 60))
                self.assertEqual(self.rows(form['box']), {})

    def test_list_in_a_mail_read_with_r(self):
        """ the list comes, then 'R n': the mail's text holds the lines of another list - no row changes """
        for name in ('popt', 'fbb', 'openbcm'):
            form = FORMS[name]
            with self.subTest(form=name):
                self.setUp()
                self.list_of(form)
                before = self.rows(form['box'])
                conn = self.conn(form['box'])
                nr = form['rows'][0]['nr']
                self.send(conn, 'TX', [b'R %d\r' % nr])
                other = [ln.replace(form['rows'][1]['title'], 'CHANGED IN THE MAIL') for ln in form['lines']]
                body = '\r'.join(['From: MD2ABC', 'Subject: a list for you', ''] + other + ['', 'bye'])
                self.send(conn, 'RX', frames((body + '\r' + form['prompt']).encode('ascii'), 60))
                self.assertEqual(self.rows(form['box']), before)

    def test_incoming_connection_is_no_box(self):
        for name in self.NAMES:
            form = FORMS[name]
            with self.subTest(form=name):
                self.setUp()
                self.list_of(form, conn=self.conn(form['box'], incoming=True))
                self.assertEqual(self.rows(form['box']), {})


if __name__ == '__main__':
    unittest.main()
