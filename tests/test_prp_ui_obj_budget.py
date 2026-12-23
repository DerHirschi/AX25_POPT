"""
SECURITY>PRP-48 / KOORDINATION>PRP-48 (R43, MUST before PRP-UI is switched on):
1) ObjStore._make_room dropped entries a receiver still had open; write_block wrote on (.dat/.json), the orphan
   was outside the sum of _make_room - ui_obj_store_max could be passed, and _load took it all back after a
   restart. Now only an entry the store holds is written; the receiver closes its object.
2) ObjReceiver._open was limited per sender only: broadcasts under forged calls (SSIDs multiply them) or passive
   listening grew the RAM until ui_obj_idle_s. Now OPEN_MAX_TOTAL objects and OPEN_BUF_MAX candidate bytes.
"""
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from prp.prp_ui import obj_recv, obj_send, obj_store
from prp.prp_ui.obj_cfg import obj_cfg, OPEN_MAX_TOTAL, OPEN_PER_SENDER
from prp.prp_ui.obj_recv import ObjReceiver
from prp.prp_ui.obj_store import ObjStore
from tests.test_prp_ui_obj import Clock, _data

A = 'MD1ABC'


def _files(d):
    return sorted(n for n in os.listdir(d) if not n.startswith('handed')) if os.path.isdir(d) else []


class _Dir(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)


class TestStoreOrphan(_Dir):
    def _two(self):
        """ budget for about one object (two blocks each): opening the second drops the first (oldest, incomplete) """
        clock = Clock()
        st = ObjStore(self.dir, budget=lambda: 10000, clock=clock)
        ann1, body1, _ = obj_send.prepare(_data(9000, seed=1), 200)
        e1 = st.open(ann1, A, 'signed')
        st.write_block(e1, 0, body1[:6400], checked=True)
        clock.now += 10
        ann2, body2, _ = obj_send.prepare(_data(9000, seed=2), 200)
        e2 = st.open(ann2, A, 'signed')
        st.write_block(e2, 0, body2[:6400], checked=True)
        return st, (ann1, body1, e1), (ann2, body2, e2)

    def test_dropped_entry_is_never_written(self):
        st, (ann1, body1, e1), _second = self._two()
        self.assertTrue(e1.dropped)
        self.assertIsNone(st.get(ann1.hash))
        with self.assertRaises(OSError):
            st.write_block(e1, 1, body1[6400:], checked=True)
        with self.assertRaises(OSError):
            st.set_blist(e1, b'', True)
        st.mark_done(e1)                                     # no error, nothing written back
        self.assertFalse(any(n.startswith(e1.hex) for n in _files(self.dir)), _files(self.dir))
        self.assertLessEqual(st.used(), 10000)
        self.assertIsNone(ObjStore(self.dir).get(ann1.hash), 'not loaded back after a restart')

    def test_counter_check_without_the_guard_the_orphan_comes_back(self):
        """ Gegenprobe: with the old behaviour (every entry written) the orphan is on disk and _load takes it
        back - beyond the budget """
        st, (ann1, body1, e1), _second = self._two()
        with mock.patch.object(ObjStore, '_alive', lambda self, e: True):
            st.write_block(e1, 1, body1[6400:], checked=True)
        st2 = ObjStore(self.dir, budget=lambda: 10000)
        self.assertIsNotNone(st2.get(ann1.hash))
        self.assertGreater(st2.used(), 10000)

    def test_live_entry_still_written(self):
        st, _first, (ann2, body2, e2) = self._two()
        self.assertFalse(e2.dropped)
        st.mark_done(e2)
        self.assertTrue(ObjStore(self.dir).get(ann2.hash).done)


def _ctx(store, clock):
    sent = []
    return NS(clock=clock, rng=None, cfg=lambda: obj_cfg({'ui_obj_passive': True}), store=store, sig=None,
              put_octl=lambda *a, **k: sent.append(a), handover=lambda *a: True,
              notice=lambda *a: None, gap_wait=lambda bc: 60.0), sent


def _ann_octl(seed, size=900):
    ann, body, _bl = obj_send.prepare(_data(size, seed=seed), 200)
    return ann, body, NS(oid=ann.hash[:8], value=ann)


class TestReceiverLimits(_Dir):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.store = ObjStore(self.dir, clock=self.clock)
        self.ctx, self.sent = _ctx(self.store, self.clock)
        self.rx = ObjReceiver(self.ctx)

    def _listen(self, n, first_seed=1):
        """ n heard objects from as many senders as the per-sender limit needs """
        for i in range(n):
            sender = f'MD{i // OPEN_PER_SENDER % 10}H{chr(65 + i // 40)}{chr(65 + i % 26)}'
            _ann, _body, octl = _ann_octl(first_seed + i)
            self.rx.on_ann(0, sender, 'MD9OWN', (), octl, 'listener')
            self.clock.now += 1

    def test_open_total_limited(self):
        self._listen(OPEN_MAX_TOTAL)
        self.assertEqual(len(self.rx._open), OPEN_MAX_TOTAL)
        self._listen(5, first_seed=500)
        self.assertEqual(len(self.rx._open), OPEN_MAX_TOTAL)

    def test_counter_check_limit_is_what_refuses(self):
        with mock.patch.object(obj_recv, 'OPEN_MAX_TOTAL', 10_000):
            self._listen(OPEN_MAX_TOTAL + 5)
        self.assertEqual(len(self.rx._open), OPEN_MAX_TOTAL + 5)

    def test_signed_transfer_takes_the_place_of_the_quietest_heard_one(self):
        self._listen(OPEN_MAX_TOTAL)
        oldest = min(self.rx._open.values(), key=lambda o: o.heard)
        ann, _body, octl = _ann_octl(900)
        self.rx.on_ann(0, 'MD5SIG', 'MD9OWN', (), octl, 'directed')
        self.assertIn(('MD5SIG', ann.hash), self.rx._open)
        self.assertNotIn((oldest.sender, oldest.ann.hash), self.rx._open)
        self.assertEqual(len(self.rx._open), OPEN_MAX_TOTAL)

    def test_all_directed_full_refuses(self):
        with mock.patch.object(obj_recv, 'OPEN_MAX_TOTAL', 2):
            for i, sender in enumerate(('MD5AAA', 'MD5BBB', 'MD5CCC')):
                _ann, _body, octl = _ann_octl(700 + i)
                self.rx.on_ann(0, sender, 'MD9OWN', (), octl, 'directed')
        self.assertEqual(sorted(s for s, _h in self.rx._open), ['MD5AAA', 'MD5BBB'])

    def test_piece_buffer_limited(self):
        ann, body, octl = _ann_octl(42, size=3000)
        self.rx.on_ann(0, 'MD5BUF', 'MD9OWN', (), octl, 'listener')
        with mock.patch.object(obj_recv, 'OPEN_BUF_MAX', 600):
            for idx in range(ann.l, ann.l + ann.n):
                i = idx - ann.l
                self.rx.on_piece('MD5BUF', NS(oid4=ann.hash[:4], index=idx, data=body[i * 200:(i + 1) * 200],
                                              round=0, last=False))
        self.assertLessEqual(self.rx._buf_bytes(), 600)
        self.assertGreater(self.rx._buf_bytes(), 0)

    def _real(self):
        return sum(len(x) for o in self.rx._open.values() for cand in (o.cand, o.list_cand)
                   for lst in cand.values() for x in lst)

    def test_buffer_counter_matches_the_pieces(self):
        """ SECURITY>PRP-49 NIT: RxObj.buf (O(1)) always equals the bytes really held, also when checked blocks
        leave the candidates and after the object is done """
        ann, body, octl = _ann_octl(47, size=9000)
        self.rx.on_ann(0, 'MD5CNT', 'MD9OWN', (), octl, 'directed')
        o = self.rx._open[('MD5CNT', ann.hash)]
        seen_nonzero = False
        for idx in range(ann.l + ann.n):
            if idx < ann.l:
                data = (ann.blist or b'')[idx * 200:(idx + 1) * 200]
                if not data:
                    continue
            else:
                i = idx - ann.l
                data = body[i * 200:(i + 1) * 200]
            self.rx.on_piece('MD5CNT', NS(oid4=ann.hash[:4], index=idx, data=data, round=0, last=False))
            self.assertEqual(self.rx._buf_bytes(), self._real(), idx)
            seen_nonzero |= self.rx._buf_bytes() > 0
        self.assertTrue(seen_nonzero)
        self.assertTrue(o.entry.done or o.entry.dropped)
        self.assertEqual(o.buf, 0)

    def test_buffer_counter_duplicate_piece_counts_once(self):
        ann, body, octl = _ann_octl(48, size=3000)
        self.rx.on_ann(0, 'MD5DUP', 'MD9OWN', (), octl, 'listener')
        for _ in range(3):
            self.rx.on_piece('MD5DUP', NS(oid4=ann.hash[:4], index=ann.l, data=body[:200], round=0, last=False))
        self.assertEqual(self.rx._buf_bytes(), 200)
        self.assertEqual(self.rx._buf_bytes(), self._real())

    def test_receiver_closes_object_whose_entry_was_dropped(self):
        ann, body, octl = _ann_octl(43, size=3000)
        self.rx.on_ann(0, 'MD5DRP', 'MD9OWN', (), octl, 'listener')
        o = self.rx._open[('MD5DRP', ann.hash)]
        self.store.drop(o.entry)
        self.rx.on_piece('MD5DRP', NS(oid4=ann.hash[:4], index=ann.l, data=body[:200], round=0, last=False))
        self.assertNotIn(('MD5DRP', ann.hash), self.rx._open)
        self.assertEqual(_files(self.dir), [])

    def test_handed_over_object_stays_open(self):
        """ a done object whose blocks the hand-over removed still answers (HAVE=2) - not closed """
        ann, _body, octl = _ann_octl(46)
        self.rx.on_ann(0, 'MD5HND', 'MD9OWN', (), octl, 'listener')
        e = self.rx._open[('MD5HND', ann.hash)].entry
        e.done = True
        self.store.handed(e)
        self.assertTrue(e.dropped)
        self.rx.tick()
        self.assertIn(('MD5HND', ann.hash), self.rx._open)

    def test_tick_closes_dropped_too(self):
        ann, _body, octl = _ann_octl(44)
        self.rx.on_ann(0, 'MD5TCK', 'MD9OWN', (), octl, 'listener')
        self.store.drop(self.rx._open[('MD5TCK', ann.hash)].entry)
        self.rx.tick()
        self.assertEqual(self.rx._open, {})

    def test_ann_again_after_drop_opens_fresh(self):
        ann, _body, octl = _ann_octl(45)
        self.rx.on_ann(0, 'MD5AGN', 'MD9OWN', (), octl, 'listener')
        old = self.rx._open[('MD5AGN', ann.hash)].entry
        self.store.drop(old)
        self.rx.on_ann(0, 'MD5AGN', 'MD9OWN', (), octl, 'listener')
        new = self.rx._open[('MD5AGN', ann.hash)].entry
        self.assertIsNot(new, old)
        self.assertIs(self.store.get(ann.hash), new)


if __name__ == '__main__':
    unittest.main()
