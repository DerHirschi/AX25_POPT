""" Box mail list (DEV-GUI): PoPT format, observer and store (no Tk).

The list lines are built with the same f-string as cli/cli_frontends/cliBOX.py, the end markers come from
cfg/string_tab.py 'box_msg_foter' in every language, so a change on the box side shows up here. """
import json
import os
import shutil
import tempfile
import unittest

from cfg.string_tab import STR_TABLE
from core.boxmail import store as st
from core.boxmail.formats import FORMATS, ListRow
from core.boxmail.observer import BoxMailObserver, END_SETTLE, READ_TIMEOUT, box_key

POPT = FORMATS['popt']
RULE = "===== ==== ====== ====== ====== ====== ====/==== ======"


def popt_row(nr, flag, size, to, bbs, frm, date, title):
    # cliBOX.py _cmd_box_lb / _cmd_box_lm
    return (f"{str(nr).ljust(5)} {flag.ljust(4)} {str(size).ljust(6)} {to.ljust(6)}@{bbs.ljust(6)} "
            f"{frm.ljust(6)} {date} {title}")[:79]


def popt_list(rows, header='Msg#  TSLD Byte   To    @ BBS   From   Dat./Time Head'):
    return '\r' + header + '\r' + RULE + '\r' + ''.join(popt_row(*r) + '\r' for r in rows) + '\r'


ROWS = [(12, 'PN', 1530, 'MD1USR', 'MD1BBS', 'MD2ABC', '1221/2315', 'Test personal'),
        (11, 'B', 240, 'ALL', 'DEU', 'MD3XYZ', '1220/0805', 'Bulletin with a long title ' * 3),
        (123456, 'B', 7, 'TEST01', 'EU', 'MD1A', '0101/0000', '')]


class TestPoptFormat(unittest.TestCase):
    def test_rule(self):
        self.assertTrue(POPT.is_rule(RULE))
        self.assertFalse(POPT.is_rule('Msg#  TSLD Byte   To    @ BBS   From   Dat./Time Head'))

    def test_rows(self):
        r = POPT.parse_row(popt_row(*ROWS[0]))
        self.assertEqual(r, ListRow(12, 'PN', 1530, 'MD1USR', 'MD1BBS', 'MD2ABC', '1221/2315', 'Test personal'))
        r = POPT.parse_row(popt_row(*ROWS[1]))
        self.assertEqual((r.nr, r.flag, r.to, r.at), (11, 'B', 'ALL', 'DEU'))
        self.assertTrue(r.title.startswith('Bulletin with'))
        r = POPT.parse_row(popt_row(*ROWS[2]))
        self.assertEqual((r.nr, r.title), (123456, ''))

    def test_foreign_lines_are_no_rows(self):
        for line in ('', 'MD1BBS>', ' # Message 5 not found! ', '(MD1USR)-->', 'Msg#  TSLD Byte'):
            self.assertIsNone(POPT.parse_row(line), line)

    def test_end_marker_all_languages(self):
        for text in STR_TABLE['box_msg_foter']:
            line = text.format(77, 'MD1USR', 'MD2ABC', '77_MD1BBS').strip('\r')
            self.assertEqual(POPT.read_end(line), 77, line)
        self.assertIsNone(POPT.read_end('--- just a line ---'))


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.now = [1000.0]
        self.store = st.BoxMailStore(os.path.join(self.dir, 'boxmail'), clock=lambda: 1_700_000_000)
        self.obs = BoxMailObserver(lambda own: self.store if own == 'MD1USR' else None,
                                   clock=lambda: self.now[0])

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class TestObserverList(_Base):
    def test_list_in_pieces(self):
        text = popt_list(ROWS)
        for i in range(0, len(text), 17):           # arrives in odd pieces, as from the QSO spooler
            self.obs.feed_rx(1, 'MD1USR', 'MD1BBS-0', text[i:i + 17])
        rows = self.store.rows('MD1BBS')
        self.assertEqual(sorted(rows), [11, 12, 123456])
        self.assertEqual(rows[12]['frm'], 'MD2ABC')
        self.assertEqual(self.obs.changes, 1)
        self.assertEqual(self.obs.last_box, ('MD1USR', 'MD1BBS'))

    def test_translated_header(self):
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', popt_list(ROWS[:1], header='Msg#  TSLD Byte   Para    @ BBS   De'))
        self.assertEqual(list(self.store.rows('MD1BBS')), [12])

    def test_no_rule_no_list(self):
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', ''.join(popt_row(*r) + '\r' for r in ROWS))
        self.assertEqual(self.store.rows('MD1BBS'), {})
        self.assertEqual(self.obs.changes, 0)

    def test_list_merges(self):
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', popt_list(ROWS[:1]))
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', popt_list([(12, 'P', 1530, 'MD1USR', 'MD1BBS', 'MD2ABC',
                                                             '1221/2315', 'Test personal')] + ROWS[1:2]))
        rows = self.store.rows('MD1BBS')
        self.assertEqual(sorted(rows), [11, 12])
        self.assertEqual(rows[12]['flag'], 'P')

    def test_disabled(self):
        obs = BoxMailObserver(lambda own: self.store, enabled=lambda: False)
        obs.feed_rx(1, 'MD1USR', 'MD1BBS', popt_list(ROWS))
        self.assertEqual(self.store.rows('MD1BBS'), {})

    def test_list_without_end_closes_on_close(self):
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', popt_list(ROWS))
        self.obs.close(1)
        self.assertEqual(len(self.store.rows('MD1BBS')), 3)

    def test_close_drops_the_line_without_end(self):
        # GCV-59 (TESTWACHE-213): the text after the last line end is a cut line when the link ends - before, it
        # was stored as a row with a cut title
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', popt_list(ROWS).rstrip('\r'))
        self.obs.close(1)
        self.assertEqual(len(self.store.rows('MD1BBS')), 2)


def popt_read(nr, body='Hello\rsecond line'):
    head = (f"\rFrom         : MD2ABC@MD1BBS\rTo           : MD1USR@MD1BBS\rTyp/Status   : P/N\r"
            f"Message #    : {nr}\rTitle        : Test\r\r")
    return head + body + STR_TABLE['box_msg_foter'][1].format(nr, 'MD1USR', 'MD2ABC', f'{nr}_MD1BBS') + 'MD1BBS>'


class TestObserverRead(_Base):
    def settle(self):
        self.now[0] += END_SETTLE + 1
        self.obs.tick()

    def test_read_complete(self):
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'R 12\r')
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', popt_read(12))
        self.assertEqual(self.store.read_msg('MD1BBS', 12), '')       # waits for a later marker
        self.settle()
        text = self.store.read_msg('MD1BBS', 12)
        self.assertIn('From         : MD2ABC@MD1BBS\n', text)
        self.assertTrue(text.endswith('second line\n'))
        self.assertNotIn('End of message', text)
        row = self.store.rows('MD1BBS')[12]
        self.assertEqual((row['stored'], row['complete']), (True, True))

    def test_other_number_end_is_text(self):
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'r 5')
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', popt_read(6))
        self.assertEqual(self.store.read_msg('MD1BBS', 5), '')       # still collecting
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'L')                 # next command: incomplete
        self.assertIn('Message #    : 6', self.store.read_msg('MD1BBS', 5))
        self.assertFalse(self.store.rows('MD1BBS')[5]['complete'])

    def test_quoted_marker_last_wins(self):
        foot = STR_TABLE['box_msg_foter'][0].format(12, 'MD2ABC', 'MD1USR', '12_MD1BBS')
        quoted = 'my answer\r> old mail' + foot + '> quoted end\rbye'
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'R 12')
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', popt_read(12, body=quoted))
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'L')          # next command ends the settling at once
        text = self.store.read_msg('MD1BBS', 12)
        self.assertIn('> quoted end\nbye\n', text)
        self.assertNotIn('End of message', text)
        self.assertTrue(self.store.rows('MD1BBS')[12]['complete'])

    def test_not_found_is_not_kept(self):
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'R 99')
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', '\r # Message 99 not found! \rMD1BBS>')
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'L')
        self.assertEqual(self.store.rows('MD1BBS'), {})

    def test_timeout(self):
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'R 7')
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', 'a\rb\rc\r')
        self.now[0] += READ_TIMEOUT + 1
        self.obs.tick()
        self.assertEqual(self.store.read_msg('MD1BBS', 7), 'a\nb\nc\n')

    def test_channels_apart(self):
        self.obs.feed_tx(1, 'MD1USR', 'MD1BBS', 'R 12')
        self.obs.feed_rx(2, 'MD1USR', 'MD2BBS', popt_list(ROWS))
        self.obs.feed_rx(1, 'MD1USR', 'MD1BBS', popt_read(12))
        self.settle()
        self.assertEqual(len(self.store.rows('MD2BBS')), 3)
        self.assertTrue(self.store.rows('MD1BBS')[12]['complete'])

    def test_unsafe_own_call(self):
        obs = BoxMailObserver(lambda own: None)
        obs.feed_rx(1, '../X', 'MD1BBS', popt_list(ROWS))      # nothing to store, nothing raised
        self.assertEqual(obs.changes, 0)


class TestStore(_Base):
    def test_root_for(self):
        self.assertTrue(st.root_for('md1usr').endswith(os.path.join('MD1USR', 'boxmail')))
        for bad in ('', '../X', 'A/B', '.hidden', 'X' * 13):
            self.assertEqual(st.root_for(bad), '', bad)

    def test_unsafe_box_or_nr(self):
        self.assertEqual(self.store.merge_rows('../X', [POPT.parse_row(popt_row(*ROWS[0]))]), 0)
        self.assertFalse(self.store.save_msg('MD1BBS', -1, 'x', True))
        self.assertFalse(self.store.save_msg('MD1BBS', '1', 'x', True))
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'X')))

    def test_index_survives_reload(self):
        self.store.merge_rows('MD1BBS', [POPT.parse_row(popt_row(*r)) for r in ROWS])
        self.store.save_msg('MD1BBS', 12, 'line\r\nline2\r', True)
        again = st.BoxMailStore(self.store.root)
        self.assertEqual(sorted(again.rows('MD1BBS')), [11, 12, 123456])
        self.assertEqual(again.read_msg('MD1BBS', 12), 'line\nline2\n')
        self.assertEqual(again.boxes(), ['MD1BBS'])
        with open(os.path.join(self.store.root, 'MD1BBS', 'index.json'), encoding='utf-8') as f:
            self.assertEqual(json.load(f)['version'], st.INDEX_VERSION)

    def test_broken_index(self):
        os.makedirs(os.path.join(self.store.root, 'MD1BBS'))
        with open(os.path.join(self.store.root, 'MD1BBS', 'index.json'), 'w') as f:
            f.write('{broken')
        self.assertEqual(st.BoxMailStore(self.store.root).rows('MD1BBS'), {})

    def test_delete_keeps_row(self):
        self.store.save_msg('MD1BBS', 3, 'x\ny\nz', True)
        self.store.delete_msg('MD1BBS', 3)
        self.assertEqual(self.store.read_msg('MD1BBS', 3), '')
        self.assertFalse(self.store.rows('MD1BBS')[3]['stored'])

    def test_limits(self):
        old = st.MAX_MSGS, st.MAX_ROWS
        st.MAX_MSGS, st.MAX_ROWS = 2, 3
        try:
            for nr in range(1, 5):
                self.store.save_msg('MD1BBS', nr, f'mail {nr}', True)
            stored = [n for n, r in self.store.rows('MD1BBS').items() if r['stored']]
            self.assertEqual(len(stored), 2)
            self.store.merge_rows('MD1BBS', [ListRow(n, 'B', 1, 'ALL', 'DEU', 'MD1A', '0101/0000', '')
                                             for n in range(10, 20)])
            self.assertLessEqual(len(self.store.rows('MD1BBS')), 3 + 2)     # stored mails keep their row
        finally:
            st.MAX_MSGS, st.MAX_ROWS = old
        self.assertLessEqual(len(self.store.read_msg('MD1BBS', 4).encode()), st.MAX_MSG_BYTES)

    def test_box_key(self):
        self.assertEqual(box_key('md1bbs-0'), 'MD1BBS')
        self.assertEqual(box_key('MD1BBS-8'), 'MD1BBS-8')


class TestRealBoxPages(unittest.TestCase):
    """ KOORDINATION>GUI-97 (user: box mail did not work): the real LM output of a PoPT box (cliBOX), sent through
        the box's real page stop (cli_sidestop, 20 lines by default) and paged on with Return; every row is kept """

    @staticmethod
    def _box_output(n: int, sidestop: int) -> list:
        import cli  # noqa: F401  (import order)
        from types import SimpleNamespace as NS
        from cli.cli_frontends.cliBOX import BoxCLI
        from fnc.str_fnc import get_strTab

        class Buf:
            data = b''

            def buffer_set(self, data):
                self.data = data

            @property
            def is_empty(self):
                return not self.data

            @property
            def buffer_get(self):
                data, self.data = self.data, b''
                return data

        rows = [(100 + i, 1200 + i, 'MD1USR', 'MD1BBS.#BW.DEU.EU', 'MD2ABC', f'2026-12-22 17:{i % 60:02d}:00',
                 f'Subject {i}', 1, f'BID{i}') for i in range(n)]
        sent = []
        box = BoxCLI.__new__(BoxCLI)
        box._port_handler = NS(get_bbs=lambda: NS(get_pn_msg_tab_by_call=lambda call: list(rows)))
        box._getTabStr_CLI = lambda k: get_strTab(k, 0)
        box._call_unproven = lambda: False
        box._to_call, box._logTag = 'MD1USR', ''
        box._user_db_ent, box._session_sidestop = NS(cli_sidestop=sidestop), None
        box._tx_buffer = Buf()
        box._connection = NS(send_data=lambda data, use_prp=False: sent.append(('RX', data)))
        box.change_cli_state = lambda state: None
        box._encoding = ('UTF-8', 'ignore')
        box._send_out_sidestop(box._cmd_box_lm().encode())
        while not box._tx_buffer.is_empty:
            sent.append(('TX', b'\r'))                 # the user pages on with Return
            box._send_out_sidestop(box._tx_buffer.buffer_get)
        return sent

    def _seen(self, n, sidestop):
        stored = []
        obs = BoxMailObserver(lambda own: type('S', (), {'merge_rows': lambda s, box, r: stored.extend(r)})())
        sent = self._box_output(n, sidestop)
        for kind, data in sent:
            (obs.feed_rx if kind == 'RX' else obs.feed_tx)(1, 'MD1USR', 'MD1BBS', data.decode())
        obs.feed_rx(1, 'MD1USR', 'MD1BBS', '\r(1) MD1BBS de MD1USR>')
        return sent, stored

    def test_one_page(self):
        sent, stored = self._seen(5, 20)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sorted(r.nr for r in stored), list(range(100, 105)))

    def test_every_row_of_every_page(self):
        sent, stored = self._seen(60, 20)
        self.assertEqual(sum(1 for kind, _ in sent if kind == 'TX'), 3)       # four pages
        self.assertEqual(sorted(r.nr for r in stored), list(range(100, 160)))
        self.assertTrue(all(r.title.startswith('Subject ') and r.frm == 'MD2ABC' for r in stored))

    def test_no_page_stop(self):
        _sent, stored = self._seen(30, 0)
        self.assertEqual(len(stored), 30)

    def test_half_row_is_not_dropped(self):
        """ only an open prompt line is dropped at the user's input, never half a list row still coming in """
        stored = []
        obs = BoxMailObserver(lambda own: type('S', (), {'merge_rows': lambda s, box, r: stored.extend(r)})())
        last = popt_row(*ROWS[0])
        obs.feed_rx(1, 'MD1USR', 'MD1BBS', popt_list(ROWS[1:])[:-1] + last[:20])
        obs.feed_tx(1, 'MD1USR', 'MD1BBS', '\r')
        obs.feed_rx(1, 'MD1USR', 'MD1BBS', last[20:] + '\r\r')
        self.assertEqual(sorted(r.nr for r in stored), [11, 12, 123456])


if __name__ == '__main__':
    unittest.main()
