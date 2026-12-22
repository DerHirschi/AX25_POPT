""" Box mail list: tolerant fallback for unknown boxes (user via KOORDINATION, 22.12.).

Nothing is guessed: a list without a rule line is taken only as a block of clear lines (number first, a date,
a call or TO@BBS); unclear fields stay empty, the line itself is kept. R n of an unknown box ends at the prompt.
The sample lists are invented (no capture of a real box), calls MD1xxx/TEST01 only. """
import os
import shutil
import tempfile
import unittest

from core.boxmail import formats as fm
from core.boxmail.observer import BoxMailObserver, END_SETTLE, READ_TIMEOUT
from core.boxmail.store import BoxMailStore
from test_boxmail_core import ROWS, popt_list

# invented list forms of unknown box programs
LIST_A = ('\rNr   Typ Bytes  An     @ BBS    Von    Datum     Zeit  Titel\r'
          '1203 PN  1530   MD1USR @MD1BBS  MD2ABC 21.12.26  23:15 Antenne gesucht\r'
          '1202 B   240    ALL    @DEU     MD3XYZ 21.12.26  08:05 Rundspruch\r'
          '1199 B   7      TEST01 @EU      MD4QRP 20.12.26  19:40 Kurztest\r'
          '\rde MD1BBS>')
LIST_B = ('  57 ALL@WW      MD2ABC  21-Dec 2315  Fieldday 2027\r'
          '  56 DEU@EU      MD3XYZ  20-Dec 0801  Contest results\r'
          '  55 MD1USR@MD1BBS MD4QRP 19-Dec 1200 Re: QSL\r'
          '(MD1USR)-->')


class TestLooseParser(unittest.TestCase):
    def test_list_a_line(self):
        r = fm.parse_loose('1203 PN  1530   MD1USR @MD1BBS  MD2ABC 21.12.26  23:15 Antenne gesucht')
        self.assertEqual((r.nr, r.to, r.at, r.frm, r.size, r.date, r.title),
                         (1203, 'MD1USR', 'MD1BBS', 'MD2ABC', 1530, '21.12.26 23:15', 'Antenne gesucht'))
        self.assertIn('Antenne gesucht', r.raw)

    def test_not_list_lines(self):
        for line in ('3 users online since 12:00', '12 is a number', 'MD1USR 21.12.26 hello',
                     '1 2 3 4 5', '', 'Nr Typ Bytes An @ BBS Von Datum', '42 21.12.26 no call here'):
            self.assertIsNone(fm.parse_loose(line), line)

    def test_two_calls_without_address_no_from(self):
        r = fm.parse_loose('17 P 230 MD1USR MD2ABC 21.12. Hello there')
        self.assertEqual((r.frm, r.to), ('', ''))         # order unknown: not guessed
        self.assertEqual(r.title, 'Hello there')

    def test_two_numbers_no_size(self):
        r = fm.parse_loose('9 1530 77 MD2ABC 21.12. x')
        self.assertEqual(r.size, 0)

    def test_prompts(self):
        for p in ('de MD1BBS>', '(MD1USR)-->', 'MD1BBS:MD1USR>', 'MD1BBS> ', '(12) MD1BBS=>'):
            self.assertTrue(fm.is_prompt(p), p)
        for p in ('> quoted line', 'Hello world >', 'a' * 70 + ' MD1BBS>', '', '-->'):
            self.assertFalse(fm.is_prompt(p), p)

    def test_block_rule(self):
        row = fm.parse_loose('1 MD2ABC 21.12. a')
        self.assertFalse(fm.loose_block_ok([row, row._replace(nr=2)]))
        self.assertFalse(fm.loose_block_ok([row, row, row]))           # same number twice
        self.assertTrue(fm.loose_block_ok([row, row._replace(nr=2), row._replace(nr=3)]))


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.now = [1000.0]
        self.store = BoxMailStore(os.path.join(self.dir, 'boxmail'))
        self.obs = BoxMailObserver(lambda own: self.store, clock=lambda: self.now[0])

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def rx(self, text, key=1, box='MD1BBS'):
        for i in range(0, len(text), 23):
            self.obs.feed_rx(key, 'MD1USR', box, text[i:i + 23])

    def settle(self):
        self.now[0] += END_SETTLE + 1
        self.obs.tick()


class TestLooseObserver(_Base):
    def test_unknown_list_a(self):
        self.rx(LIST_A)
        rows = self.store.rows('MD1BBS')
        self.assertEqual(sorted(rows), [1199, 1202, 1203])
        self.assertEqual(rows[1203]['frm'], 'MD2ABC')
        self.assertEqual(rows[1202]['to'], 'ALL')
        self.assertTrue(rows[1199]['raw'].startswith('1199 B'))

    def test_unknown_list_b_closed_by_prompt(self):
        self.rx(LIST_B)                                  # no blank line, the prompt ends the list
        rows = self.store.rows('MD1BBS')
        self.assertEqual(sorted(rows), [55, 56, 57])
        self.assertEqual((rows[55]['to'], rows[55]['at'], rows[55]['frm']), ('MD1USR', 'MD1BBS', 'MD4QRP'))

    def test_short_block_not_taken(self):
        self.rx('1203 PN 1530 MD1USR @MD1BBS MD2ABC 21.12.26 23:15 one\r'
                '1202 B 240 ALL @DEU MD3XYZ 21.12.26 08:05 two\r\rde MD1BBS>')
        self.assertEqual(self.store.rows('MD1BBS'), {})
        self.assertEqual(self.obs.changes, 0)

    def test_broken_list_keeps_only_clear_blocks(self):
        text = ('1 MD2ABC 21.12. a\r2 MD2ABC 21.12. b\r'
                '*** line noise 3 ***\r'                              # breaks the block: 1, 2 dropped
                '4 MD2ABC 21.12. d\r5 MD3XYZ 21.12. e\r6 MD4QRP 21.12. f\r'
                '7 garbage 21.12.\r'                                  # no call: ends the second block
                '\rde MD1BBS>')
        self.rx(text)
        self.assertEqual(sorted(self.store.rows('MD1BBS')), [4, 5, 6])

    def test_chat_text_is_no_list(self):
        self.rx('1 MD2ABC sagt: 21.12. war gut\r'
                'Heute 3 Stationen gehoert\r2 Leute da\rde MD1BBS>')
        self.assertEqual(self.store.rows('MD1BBS'), {})

    def test_known_format_wins(self):
        self.rx(popt_list(ROWS))
        rows = self.store.rows('MD1BBS')
        self.assertEqual(sorted(rows), [11, 12, 123456])
        self.assertNotIn('raw', rows[12])                # PoPT rows come from the PoPT parser

    def test_loose_does_not_mix_boxes(self):
        self.rx(LIST_A, key=1, box='MD1BBS')
        self.rx(LIST_B, key=2, box='MD2BBS')
        self.assertEqual(sorted(self.store.rows('MD1BBS')), [1199, 1202, 1203])
        self.assertEqual(sorted(self.store.rows('MD2BBS')), [55, 56, 57])


class TestUnknownRead(_Base):
    def test_read_ends_at_prompt(self):
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'R 1203')
        self.rx('From: MD2ABC\rTo: MD1USR\rSubject: Antenne\r\rHallo,\rsuche eine Antenne.\r73\r\rde MD1BBS>')
        self.settle()
        text = self.store.read_msg('MD1BBS', 1203)
        self.assertTrue(text.startswith('From: MD2ABC\n'))
        self.assertTrue(text.endswith('73\n'))
        self.assertNotIn('MD1BBS>', text)
        self.assertTrue(self.store.rows('MD1BBS')[1203]['complete'])

    def test_quoted_prompt_inside_text_last_wins(self):
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'R 7')
        self.rx('Hallo\rold log:\rde MD9OLD>\rmore text\rend\r(MD1USR)-->')
        self.settle()
        text = self.store.read_msg('MD1BBS', 7)
        self.assertIn('de MD9OLD>\nmore text\nend\n', text)

    def test_unknown_read_without_prompt_times_out(self):
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'R 8')
        self.rx('line 1\rline 2\rline 3\r')
        self.now[0] += READ_TIMEOUT + 1
        self.obs.tick()
        self.assertEqual(self.store.read_msg('MD1BBS', 8), 'line 1\nline 2\nline 3\n')
        self.assertFalse(self.store.rows('MD1BBS')[8]['complete'])

    def test_read_of_unknown_box_with_list_line_text(self):
        """ a mail whose text looks like a list is text, not list rows """
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'R 9')
        self.rx('1 MD2ABC 21.12. a\r2 MD2ABC 21.12. b\r3 MD2ABC 21.12. c\rde MD1BBS>')
        self.settle()
        self.assertIn('3 MD2ABC 21.12. c', self.store.read_msg('MD1BBS', 9))
        self.assertEqual(sorted(self.store.rows('MD1BBS')), [9])

    def test_popt_marker_beats_prompt(self):
        from test_boxmail_core import popt_read
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'R 12')
        self.rx(popt_read(12))                             # ends with the marker, then 'MD1BBS>'
        self.settle()
        self.assertTrue(self.store.read_msg('MD1BBS', 12).endswith('second line\n'))


if __name__ == '__main__':
    unittest.main()
