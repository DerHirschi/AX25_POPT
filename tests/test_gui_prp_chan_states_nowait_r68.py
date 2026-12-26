import cli  # noqa: F401  (import order: avoids circular imports)
"""
R68, DEV-GUI waits #12 (berichte/WARTESTELLEN_R67.md), KOORDINATION>PRP-70: the PRP page of the side frame read
prp.chan_states as a snapshot - snapshot_version and the snapshot query, each a wait in the Tk thread. Now the
rows come over query_async:
  * no read of the page waits (no query, no snapshot_version);
  * the first answer paints the page and takes the check boxes over; the same rows again paint nothing;
  * asked again at most every CHAN_STATES_EVERY_S, at once after a command of the page or a channel switch, never
    a second time while one is on its way;
  * a failed answer keeps the last rows;
  * a client without query_async (refused at once): the snapshot as before, every read.
No Tk; invented calls (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.client import UiClient
from gui.prp import guiPRP_control
from gui.prp.guiPRP_control import PRP_ControlFrame, CHAN_STATES

ROW = {'ch_id': 2, 'uid': 'prp-uid-2', 'inst': 4, 'call': 'MD2ABC', 'listed': False, 'handshake': True,
       'hs_pending': False, 'rem': {'login_ok': False}, 'own': {'cli_esc': True}, 'pending': [],
       'login_pending': False, 'rem_mon_wish': {}}


class _AsyncClient(UiClient):
    origin, role, client_id = 'local', 'admin', 'local1'

    def __init__(self):
        self.asked, self.waits = [], []

    def query_async(self, name, args=None, done=None, owner=None):
        self.asked.append((name, done))
        return len(self.asked)

    def query(self, name, /, **args):
        self.waits.append(('query', name))
        return None

    def snapshot_version(self, name):
        self.waits.append(('snapshot_version', name))
        return 1

    def answer(self, value, ok=True):
        """ the collector's beat: done of the last query_async """
        self.asked[-1][1](ok, '' if ok else 'timeout', value)


class _OldClient(_AsyncClient):
    """ a client without query_async (as before S3.4c): the core refuses at once """

    def __init__(self, rows):
        super().__init__()
        self.rows, self.version = rows, 0

    def query_async(self, name, args=None, done=None, owner=None):
        raise NotImplementedError

    def query(self, name, /, **args):
        self.waits.append(('query', name))
        return self.rows

    def snapshot_version(self, name):
        self.version += 1
        return self.version


class _Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def _frame(client, ch=2):
    frame = PRP_ControlFrame.__new__(PRP_ControlFrame)
    frame._main_gui = SimpleNamespace(channel_index=ch, ui_client=client)
    frame._get_station, frame._station = None, None
    frame.painted = []
    frame.refresh = lambda sync_vars=False: frame.painted.append(sync_vars)
    return frame


class ChanStatesNoWaitTest(unittest.TestCase):
    def setUp(self):
        from core.ui_port.queries import QUERIES
        patch = mock.patch.dict(QUERIES, {CHAN_STATES: object()})
        patch.start()
        self.addCleanup(patch.stop)
        self.clock = _Clock()
        patch_t = mock.patch.object(guiPRP_control.time, 'monotonic', self.clock)
        patch_t.start()
        self.addCleanup(patch_t.stop)

    def test_no_read_waits_and_the_answer_paints(self):
        c = _AsyncClient()
        f = _frame(c)
        self.assertIsNone(f._get_prp(), 'before the first answer: no link shown, nothing waited for')
        self.assertEqual([n for n, _ in c.asked], [CHAN_STATES])
        c.answer({'2': ROW})
        self.assertEqual(f.painted, [True], 'the first answer paints and takes the check boxes over')
        prp = f._get_prp()
        self.assertEqual((prp.uid, prp.is_handshake), ('prp-uid-2', True))
        self.assertEqual(c.waits, [], 'no query and no snapshot_version in the Tk thread')

    def test_asked_again_only_after_the_interval_never_twice_at_once(self):
        c = _AsyncClient()
        f = _frame(c)
        f._get_prp()
        f._get_prp()
        self.assertEqual(len(c.asked), 1, 'one on its way: not asked again')
        c.answer({'2': ROW})
        f._get_prp()
        self.assertEqual(len(c.asked), 1, 'within the interval: the last rows')
        self.clock.t += guiPRP_control.CHAN_STATES_EVERY_S
        f._get_prp()
        self.assertEqual(len(c.asked), 2)
        c.answer({'2': ROW})
        self.assertEqual(f.painted, [True], 'the same rows: nothing painted again')
        self.assertEqual(c.waits, [])

    def test_command_and_channel_switch_ask_at_once(self):
        c = _AsyncClient()
        f = _frame(c)
        f._get_prp()
        c.answer({'2': ROW})
        f._mark_cmd_pending()
        f._get_prp()
        self.assertEqual(len(c.asked), 2, 'after a command: its effect asked at once')
        c.answer({'2': dict(ROW, rem={'login_ok': True})})
        self.assertEqual(f.painted, [True, False], 'changed rows: painted, the check boxes stay')
        self.assertTrue(f._get_prp().get_rem_state_by_key('login_ok'))
        f._main_gui.channel_index = 3
        self.assertIsNone(f._get_prp(), 'channel 3 has no PRP link in the last rows')
        self.assertEqual(len(c.asked), 3, 'a channel switch asks at once')
        c.answer({'2': ROW, '3': dict(ROW, ch_id=3, uid='prp-uid-3')})
        self.assertEqual(f.painted[-1], True, 'after a channel switch the check boxes are taken over')
        self.assertEqual(f._get_prp().uid, 'prp-uid-3')
        self.assertEqual(c.waits, [])

    def test_failed_answer_keeps_the_last_rows(self):
        c = _AsyncClient()
        f = _frame(c)
        f._get_prp()
        c.answer({'2': ROW})
        self.clock.t += guiPRP_control.CHAN_STATES_EVERY_S
        f._get_prp()
        c.answer(None, ok=False)
        self.assertEqual(f._get_prp().uid, 'prp-uid-2')
        self.assertEqual(f.painted, [True])

    def test_frame_gone_while_the_answer_comes(self):
        import tkinter as tk
        c = _AsyncClient()
        f = _frame(c)
        f._get_prp()

        def gone(sync_vars=False):
            raise tk.TclError('invalid command name')
        f.refresh = gone
        c.answer({'2': ROW})            # no exception out of the collector's beat

    def test_client_without_query_async_reads_the_snapshot_as_before(self):
        c = _OldClient({'2': ROW})
        f = _frame(c)
        self.assertEqual(f._get_prp().uid, 'prp-uid-2')
        c.rows = {}
        self.assertIsNone(f._get_prp(), 'every read the snapshot (its version moved): no interval')
        self.assertEqual(c.waits, [('query', CHAN_STATES)] * 2)


if __name__ == '__main__':
    unittest.main()
