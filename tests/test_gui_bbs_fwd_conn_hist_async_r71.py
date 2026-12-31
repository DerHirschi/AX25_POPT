"""PRIO 98 (R71): the connection history of the forward window (mh.conn_hist, pages of 500) without waiting in the
Tk thread - one page per query_async ticket, the next asked when one came, the table filled after the last; a
reset of the MH history (new gen) clears and reads from 0; a filter reset or closing makes an open answer stale.
A stand-in without a polling collector reads at once as before. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from gui.bbs_gui import guiBBS_fwd_q as fq
from tests.bbs_fwdq_window import FwdQWindow

UA = 'gui.bbs_gui.guiBBS_fwd_q.ui_access'


def page(seq, n, gen='g1', more=False):
    return {'gen': gen, 'seq': seq, 'more': more,
            'entries': [{'from_call': f'MD{i % 9 + 1}ABC', 'typ': 'BOX'} for i in range(n)]}


class Win:
    """ the conn-hist methods of BBS_fwd_Q on a bare object: the table itself is not the point here """
    _update_conn_his = FwdQWindow._update_conn_his
    _ask_conn_page = FwdQWindow._ask_conn_page
    _drop_conn_ask = FwdQWindow._drop_conn_ask
    _read_conn_his = FwdQWindow._read_conn_his

    def __init__(self):
        self._root_win = 'root'
        self._old_conn_hist_len, self._conn_hist_gen = 0, 'g1'
        self._conn_ticket, self._conn_round, self._conn_closed = 0, 0, False
        self.applied, self.cleared = [], 0

    def _apply_conn_his(self, end, entries):
        self.applied.append((end, len(entries)))
        self._old_conn_hist_len = end

    def _clear_conn_his(self):
        self.cleared += 1


class TestConnHistAsync(unittest.TestCase):
    def setUp(self):
        self.asked, self.done, self.cancelled, self.sync = [], {}, [], []
        n = [0]

        def ask(_owner, name, done, **args):
            n[0] += 1
            self.asked.append((name, args['since']))
            self.done[n[0]] = done
            return n[0]
        for p in (mock.patch(UA + '.core_query_async', ask),
                  mock.patch(UA + '.core_query_cancel', lambda _o, t: self.cancelled.append(t)),
                  mock.patch(UA + '.core_query', lambda _o, name, **a: self.sync.append(name) or page(3, 3)),
                  mock.patch('gui.bbs_gui.bbs_async_snap._async_ok', lambda _o: True)):
            p.start()
            self.addCleanup(p.stop)
        self.win = Win()

    def test_pages_one_ticket_at_a_time(self):
        w = self.win
        w._update_conn_his()
        w._update_conn_his()                                    # the page is on its way: no second ticket
        self.assertEqual(self.asked, [('mh.conn_hist', 0)])
        self.done[1](True, '', page(500, 500, more=True))
        self.assertEqual(self.asked[-1], ('mh.conn_hist', 500))
        self.assertEqual(w.applied, [])                          # not before the last page
        self.done[2](True, '', page(620, 120))
        self.assertEqual(w.applied, [(620, 620)])
        w._update_conn_his()
        self.assertEqual(self.asked[-1], ('mh.conn_hist', 620))
        self.assertEqual(self.sync, [])

    def test_new_gen_clears_and_reads_from_zero(self):
        w = self.win
        w._old_conn_hist_len = 900
        w._update_conn_his()
        self.done[1](True, '', page(10, 10, gen='g2'))
        self.assertEqual((w.cleared, w._conn_hist_gen, self.asked[-1]), (1, 'g2', ('mh.conn_hist', 0)))
        self.done[2](True, '', page(10, 10, gen='g2'))
        self.assertEqual(w.applied, [(10, 10)])

    def test_filter_reset_and_close_make_the_answer_stale(self):
        w = self.win
        w._update_conn_his()
        w._drop_conn_ask()                                       # _on_filter_select
        self.assertEqual(self.cancelled, [1])
        self.done[1](True, '', page(5, 5))
        self.assertEqual(w.applied, [])
        w._update_conn_his()                                     # a new round asks again
        self.assertEqual(len(self.asked), 2)
        w._conn_closed = True
        w._drop_conn_ask()
        self.done[2](True, '', page(5, 5))
        w._update_conn_his()
        self.assertEqual((w.applied, len(self.asked), self.cancelled), ([], 2, [1, 2]))

    def test_refusal_keeps_the_table_and_asks_again(self):
        w = self.win
        w._update_conn_his()
        self.done[1](False, 'refused', None)
        self.assertEqual(w.applied, [])
        w._update_conn_his()
        self.assertEqual(len(self.asked), 2)

    def test_stand_in_reads_at_once(self):
        with mock.patch('gui.bbs_gui.bbs_async_snap._async_ok', lambda _o: False):
            self.win._update_conn_his()
        self.assertEqual((self.sync, self.asked, self.win.applied), (['mh.conn_hist'], [], [(3, 3)]))


class TestWindowCloses(unittest.TestCase):
    def test_close_and_filter_drop_the_ask(self):
        src = fq.FwdQPanel._close_panel.__code__.co_names + fq.FwdQPanel._on_filter_select.__code__.co_names
        self.assertEqual(src.count('_drop_conn_ask'), 2)


if __name__ == '__main__':
    unittest.main()
