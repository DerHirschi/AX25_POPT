"""
GCV-79 (live 2.127.101): "UI queries: 'qso' result too large (197910 bytes, at most 196608)", then the local GUI asked
again about 190 times a minute - the QSO window of that channel got nothing new any more. SeqRing.read limited an
answer to 500 entries, not to bytes: 500 large QSO entries went over the result limit, and every read of that 'since'
failed again.
Now: (1) one qso answer's entries stay under QSO_ANSWER_BYTES (the limit stays), the rest is 'more' and comes with
the next read from the answer's 'seq' - nothing lost, nothing twice; (2) a channel whose read failed waits (ask_again,
growing) instead of being asked each round. Checked with a channel QSO of more than 200 KB, local (LocalClient) and
remote (NetSession admin), and the GUI's reader (round_world). Calls MD<n>xxx. Tk-free.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import streams as S
from core.ui_port.dualport import SeqRing
from core.ui_port.queries import RESULT_MAX_BYTES
from gui.guiMain import ui_streams_tk as us
from tests.test_history_a12 import Conn

LINE = 1000                     # bytes of one RX chunk (hex in the entry: about twice that)
CHUNKS = 260                    # > 200 KB of QSO on the channel


def read(ring, since, **kw):
    try:
        return ring.read(since, **kw)
    except TypeError as ex:
        raise AssertionError(f'SeqRing.read without a byte budget: {ex}') from None


class TestRingBytes(unittest.TestCase):
    def test_answer_under_the_budget_rest_is_more(self):
        ring = SeqRing()
        ring.extend([{'text': 'x' * 2000, 'n': i} for i in range(300)])
        got = read(ring, 0, max_bytes=50000)
        self.assertTrue(got['more'])
        self.assertLess(len(got['entries']), 300)
        self.assertEqual(got['seq'], len(got['entries']))
        rest = read(ring, got['seq'], max_bytes=50000)
        self.assertEqual(rest['entries'][0]['n'], len(got['entries']))      # goes on, nothing twice

    def test_one_large_entry_still_comes(self):
        ring = SeqRing()
        ring.extend([{'text': 'x' * 9000}])
        self.assertEqual(len(read(ring, 0, max_bytes=100)['entries']), 1)

    def test_without_budget_as_before(self):
        ring = SeqRing()
        ring.extend([{'text': 'x' * 2000} for _ in range(300)])
        self.assertEqual(len(ring.read(0)['entries']), 300)


class TestLargeQso(unittest.TestCase):
    """ the real qso query over the facade: local and remote read the whole channel in pages, each under the limit """

    def setUp(self):
        from tests.test_ui_port_s2_facade import fake_core
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.conns = {}
        self.core.api = SimpleNamespace(get_stat_calls_fm_port=lambda port_id: ['MD2OPS'])
        self.st = S.streams(self.core)
        conn = self.core.conns[1] = Conn('MD5BIG:MD1ABC', 1, to_call='MD5BIG')
        for i in range(CHUNKS):
            conn.put('RX', (f'{i:05d} ' + 'y' * (LINE - 6)).encode())
        self.st.qso_on = True              # as after the first read
        self.st.pump_qso(self.core)
        ring = self.st.qso_ring(1)
        whole = sum(len(e.get('raw', '')) for e in ring.read(0, limit=10 ** 6)['entries'])
        self.assertGreater(whole, 200 * 1024, 'the channel holds more than 200 KB')

    def read_all(self, client):
        since, got, pages = 0, [], 0
        while True:
            try:
                res = client.query('qso', ch_id=1, since=since)
            except Exception as ex:     # noqa: BLE001 - the finding itself: red by assertion
                self.fail(f'qso since {since} failed: {ex}')
            pages += 1
            got += [bytes.fromhex(e['raw']).decode()[:5] for e in res['entries'] if 'raw' in e]
            since = res['seq']
            if not res.get('more'):
                return got, pages
            self.assertLess(pages, 50)

    def check(self, client):
        got, pages = self.read_all(client)
        self.assertGreater(pages, 1, 'more than one page')
        self.assertEqual(got, [f'{i:05d}' for i in range(CHUNKS)], 'every entry once, in order')

    def test_local(self):
        from core.ui_port.client import LocalClient
        self.check(LocalClient(self.core))

    def test_remote_admin(self):
        from core.ui_port.client import NetSession
        self.check(NetSession(self.core, 'admin', 'MD3ADM'))

    def test_budget_under_the_limit(self):
        self.assertLess(getattr(S, 'QSO_ANSWER_BYTES', RESULT_MAX_BYTES), RESULT_MAX_BYTES)


class TestReaderBackoff(unittest.TestCase):
    """ the GUI's reader: a channel whose qso read fails is not asked each round """

    def setUp(self):
        from round_world import RoundWorld
        self.asked = []

        def qso(core, ch_id, since):
            self.asked.append(ch_id)
            raise RuntimeError('result too large')
        self.world = RoundWorld(self, {
            'qso': (qso, {'ch_id': int, 'since': (int, 0)}),
            'monitor': (lambda core, since: {'entries': [], 'seq': since + 1, 'more': False}, {'since': (int, 0)}),
            'channels': lambda core: {}})
        self.gui = self.world.main
        self.gui.channel_index = 1
        self.reader = us.StreamReader(self.gui)
        patch = mock.patch.object(us, 'busy_channels', lambda owner: frozenset({1}))
        patch.start()
        self.addCleanup(patch.stop)

    def test_failing_channel_waits(self):
        for _ in range(30):                         # 30 tasker rounds (live: about 3 a second)
            self.world.settle()
            self.reader.qso_entries()
        self.assertGreaterEqual(len(self.asked), 1)
        self.assertLessEqual(len(self.asked), 2, f'asked {len(self.asked)} times in 30 rounds: a failure loop')
        later = time.monotonic() + 60.0
        with mock.patch('gui.guiMain.ask_again.time.monotonic', lambda: later):
            before = len(self.asked)
            for _ in range(3):
                self.world.settle()
                self.reader.qso_entries()
        self.assertGreater(len(self.asked), before, 'after the wait it is asked again')


if __name__ == '__main__':
    unittest.main()
