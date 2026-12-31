import cli  # noqa: F401  (import order: avoids circular imports)
""" Audit 122 A3 / PRIO 169 base (KOORDINATION>GUI-261/268, SKIZZE_P169 v2.6): the QSO and monitor streams of the main
window (gui/guiMain/ui_streams_tk.StreamReader) read without waiting - the remote GUI stood one round trip per
channel and page in the Tk thread. One page per stream on its way at most, 'more' asks the next page from its
answer, the entries come out in order at the next call; at most START_PER_ROUND channels start in a round, the
window's channel first; a failed page keeps the position and is asked again; a refusal that stays closes the
channel. Real LocalClient and collector (tests/round_world) with paged stand-in answers of 'qso' / 'monitor';
Tk-free. Counter-check: on the base every page waited (world.waited). Calls MD<n>xxx. """
import time as us_time
import unittest
from unittest import mock

from gui.guiMain import ui_streams_tk as us
from round_world import RoundWorld

PAGE = 2


class _Streams:
    """ a ring per channel: entries 'c<ch>-<n>' with seq n (1..), PAGE per answer, 'more' while there are more """

    def __init__(self):
        self.rings = {}
        self.asked = []

    def qso(self, core, ch_id, since):
        self.asked.append((ch_id, since))
        ring = self.rings.get(ch_id, [])
        rest = [(n, e) for n, e in enumerate(ring, 1) if n > since]
        page = rest[:PAGE]
        seq = page[-1][0] if page else since
        return {'entries': [e for _n, e in page], 'seq': seq, 'more': len(rest) > PAGE}


class _Base(unittest.TestCase):
    def setUp(self):
        self.st = _Streams()
        self.world = RoundWorld(self, {
            'qso': (self.st.qso, {'ch_id': int, 'since': (int, 0)}),
            'monitor': (lambda core, since: {'entries': [], 'seq': since + 1, 'more': False}, {'since': (int, 0)}),
            'channels': lambda core: {}})
        self.gui = self.world.main
        self.gui.channel_index = 0
        self.reader = us.StreamReader(self.gui)
        self.col = self.gui.ui_collector
        patch = mock.patch.object(us, 'busy_channels', lambda owner: frozenset())
        patch.start()
        self.addCleanup(patch.stop)

    def fill(self, ch, n):
        self.st.rings[ch] = [f'c{ch}-{i}' for i in range(1, n + 1)]

    def rounds(self, n=8):
        """ n tasker rounds: the collector drains, the reader hands out; {ch: [entries]} of all rounds """
        out = {}
        for _ in range(n):
            self.world.settle()
            for ch, entries in self.reader.qso_entries().items():
                out.setdefault(ch, []).extend(entries)
        return out


class TestQso(_Base):
    def test_pages_without_waiting_in_order(self):
        self.fill(1, 5)
        self.assertEqual(self.reader.qso_entries(), {})         # asked, not waited
        got = self.rounds()
        self.assertEqual(got, {1: ['c1-1', 'c1-2', 'c1-3', 'c1-4', 'c1-5']})
        self.assertEqual(self.st.asked, [(1, 0), (1, 2), (1, 4)])    # the pages one after another
        self.assertEqual(self.world.waited, [])
        self.assertEqual(self.reader.qso_seq[1], 5)

    def test_at_most_three_start_a_round_the_window_channel_first(self):
        for _ in range(3):              # A12: the first round waits for qso.history_index, then channel 1 is read
            self.reader.qso_entries()
            self.world.settle()
        self.reader.qso_entries()
        for ch in (2, 3, 4, 5, 6):
            self.fill(ch, 1)
        self.gui.channel_index = 6
        self.st.asked.clear()
        self.col.qso_pending = {2, 3, 4, 5, 6}
        n = self.world.sent.count('qso')
        self.reader.qso_entries()
        self.assertEqual(self.world.sent.count('qso') - n, us.START_PER_ROUND)
        self.world.settle()
        self.assertEqual(sorted(ch for ch, _s in self.st.asked), [2, 3, 6])     # 6 first, then the lowest
        got = self.rounds(4)
        self.assertEqual(sorted(got), [2, 3, 4, 5, 6])
        self.assertEqual(self.world.waited, [])

    def test_new_entries_while_on_its_way_are_asked_after(self):
        self.fill(1, 1)
        self.reader.qso_entries()                               # on its way
        self.st.rings[1].append('c1-2')
        self.col.qso_pending.add(1)                             # qso_new meanwhile
        self.reader.qso_entries()
        got = self.rounds()
        self.assertEqual(got, {1: ['c1-1', 'c1-2']})
        self.assertEqual(self.world.waited, [])

    def test_failed_page_keeps_the_position(self):
        self.fill(1, 3)
        fail = mock.patch.object(us, 'core_query_async', lambda owner, name, done, **a: done(False, 'timeout', None)
                                 or 5)
        with fail:
            self.assertEqual(self.reader.qso_entries(), {})
            self.assertEqual(self.reader.qso_entries(), {})     # kept: asked again (failing again)
        self.assertIn(1, self.col.qso_pending)
        # GCV-79: a failed channel waits (ask_again) before it is asked again - the wait passes here
        later = us_time.monotonic() + 60.0
        with mock.patch('gui.guiMain.ask_again.time.monotonic', lambda: later):
            got = self.rounds()
        self.assertEqual(got, {1: ['c1-1', 'c1-2', 'c1-3']})

    def test_a_refusal_that_stays_closes_the_channel(self):
        from core.ui_port.net_chan import NOT_READABLE
        refuse = mock.patch.object(us, 'core_query_async',
                                   lambda owner, name, done, **a: done(False, f'refused: {NOT_READABLE}', None) or 5)
        with refuse:
            self.reader.qso_entries()
            self.reader.qso_entries()
        self.assertIn(1, self.reader.closed)
        n = len(self.world.sent)
        self.reader.qso_entries()
        self.assertEqual(len(self.world.sent), n)               # closed: not asked in every round


class TestMonitor(_Base):
    def test_monitor_without_waiting_one_on_its_way(self):
        self.assertEqual(self.reader.monitor_confs(), [])
        self.assertEqual(self.reader.monitor_confs(), [])       # on its way: not asked twice
        self.assertEqual(self.world.sent.count('monitor'), 1)
        self.world.settle()
        self.reader.monitor_confs()
        self.assertTrue(self.reader._mon_started)
        self.assertEqual(self.reader.mon_seq, 1)
        n = self.world.sent.count('monitor')
        self.reader.monitor_confs()                             # started, no mon_new: no question
        self.assertEqual(self.world.sent.count('monitor'), n)
        self.assertEqual(self.world.waited, [])


if __name__ == '__main__':
    unittest.main()
