"""
Testwache PRIO 147, part BBS: bbs.fwd_queue (the forward queue table, a snapshot, at most QUEUE_ROWS_MAX rows),
bbs.fwd_q_state (the forward queue window, a snapshot), bbs.fwd_partners, bbs.fwd_paths (slow, its own caps).
Blind as part MH: a network answer fits into wire.MAX_TEXT_BYTES or is a clean refusal with a text; over the real
listener the forward queue window gets its table at x1 and the client stays connected. x1 = 7070 queue entries (live),
100 forward nodes, 150 paths. Calls MD<n>xxx.
"""
import cli  # noqa: F401
import time
import unittest
from types import SimpleNamespace

import bbs.bbs_ui_port as bp
import bbs.bbs_ui_port_paths as bpp
import tw_bloat_p147 as bl
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import _sized
from test_tw_load_mh_p147 import LIMIT, _Net, ask, note


def core_for(factor, path_len=100):
    bbs = bl.BbsStub(bl.BASE['fwd_queue'] * factor, bl.BASE['fwd_nodes'] * factor, bl.BASE['fwd_paths'] * factor,
                     path_len)
    core = SimpleNamespace(get_bbs=lambda: bbs)
    setattr(core, bp.QUEUE_ATTR, {'active_only': False, 'ts': 1.0,
                                  'rows': bl.fwd_queue_rows(bl.BASE['fwd_queue'] * factor)[-bp.QUEUE_ROWS_MAX:]})
    return core


class Sizes(unittest.TestCase):
    def check(self, name, core, factor, slow=False, **kw):
        try:
            value, dt = bl.timed(lambda: ask(core, name, **kw))
            if slow:
                value = _sized(name, value)          # what the job runner does with a slow answer
        except JobFailed as ex:
            self.assertTrue(str(ex))
            note(name, kw, f'x{factor}', 'refused', ex)
            return None
        size = bl.wire_size(value)
        note(name, kw, f'x{factor}', f'{size} bytes', f'{dt:.3f} s')
        if name == 'bbs.fwd_queue':
            return value        # R76: a local_only snapshot, the window reads bbs.fwd_queue_page (test below)
        self.assertLessEqual(size, LIMIT, f'{name} x{factor}: {size} bytes > wire.MAX_TEXT_BYTES')
        return value

    def test_every_answer_fits_a_wire_message_or_is_refused(self):
        for factor in bl.FACTORS:
            core = core_for(factor)
            for name, slow in (('bbs.fwd_queue', False), ('bbs.fwd_q_state', False), ('bbs.fwd_partners', False),
                               ('bbs.fwd_paths', True)):
                with self.subTest(factor=factor, name=name):
                    self.check(name, core, factor, slow)

    def test_fwd_queue_pages_fit_and_are_complete(self):
        """ TW-P147-3 (R75): the window reads the table in pages of bbs.fwd_queue_page - every page fits a wire
        message, together they are the whole table """
        for factor in bl.FACTORS:
            core = core_for(factor)
            whole = len(getattr(core, bp.QUEUE_ATTR)['rows'])
            with self.subTest(factor=factor):
                got, offset = 0, 0
                for _ in range(1000):
                    page = ask(core, 'bbs.fwd_queue_page', offset=offset, limit=bp.PAGE_MAX)
                    self.assertLessEqual(bl.wire_size(page), LIMIT, f'page at {offset} x{factor}')
                    rows = page.get('rows') or []
                    got += len(rows)
                    offset += len(rows)
                    if not page.get('more') or not rows:
                        break
                note('bbs.fwd_queue_page', f'x{factor}', f'{got} of {whole} rows')
                self.assertEqual(got, whole)

    def test_fwd_paths_with_longest_fields(self):
        """ fwdPaths.path is varchar(300): at the cap of 600 rows the answer is complete-but-capped or refused """
        for factor in (1, 4, 10):
            with self.subTest(factor=factor):
                v = self.check('bbs.fwd_paths', core_for(factor, path_len=300), factor, slow=True)
                if v is not None and bl.BASE['fwd_paths'] * factor > bpp.PATHS_MAX:
                    self.assertTrue(v['more'], 'cut rows are marked')


class OverTheLine(_Net):
    def setUp(self):
        super().setUp()
        c = core_for(1)
        self.env.core.get_bbs = c.get_bbs
        setattr(self.env.core, bp.QUEUE_ATTR, getattr(c, bp.QUEUE_ATTR))
        snaps = self.env.core.ui_snapshots          # the harness core started before the BBS was there
        before = {n: snaps.get(n)[0] for n in ('bbs.fwd_queue', 'bbs.fwd_q_state')}
        snaps.mark_dirty()
        end = time.monotonic() + 10
        while time.monotonic() < end and any(snaps.get(n)[0] == v for n, v in before.items()):
            time.sleep(0.02)

    def test_fwd_queue_table_arrives_and_client_stays(self):
        for name in ('bbs.fwd_queue', 'bbs.fwd_q_state'):
            with self.subTest(name=name):
                c = self.client()                   # each its own connection: a lost one says nothing of the next
                try:
                    value = c.query(name)
                except Exception as ex:     # noqa: BLE001
                    if name == 'bbs.fwd_queue' and 'too large' in str(ex) and c.state == 'connected':
                        note(name, 'over the line', 'refused, client connected', ex)
                        continue            # R76: a clear refusal, the connection stays (TESTWACHE-95)
                    self.fail(f'{name} at x1 over the line: {type(ex).__name__}: {ex} (client {c.state})')
                self.assertEqual(c.state, 'connected')
                if name == 'bbs.fwd_queue':
                    self.assertEqual(len((value or {}).get('rows') or []), bl.BASE['fwd_queue'],
                                     'the window gets the whole table (or a clear refusal), never an empty one')
                else:
                    self.assertEqual(len((value or {}).get('partners') or {}), bl.BASE['fwd_nodes'])


if __name__ == '__main__':
    unittest.main()
