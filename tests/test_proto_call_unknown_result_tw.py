"""
fern_gui.md 5.2a / test point 9b (PRIO 98, R68): "connection lost - result unknown", against the book
core/ui_port/call_book.PendingCalls (the client side the NetClient uses; the NetClient of S4 is not built yet).
Independent tests of DEV-Testwache, written from the spec text only:
- a call without an answer: a local id < 0 and exactly one job_done with unknown: true, ok false, the fixed text;
- accepted, then connection loss / resync / logout / close (lost()): one unknown job_done per open command, none
  for finished ones; also for commands still being sent;
- an error answer: 0 / no job_done ever;
- a late real job_done after the unknown end is dropped; kept ENDED_KEEP_S and at most ENDED_MAX;
- exactly once: every sent command gets exactly one end, whatever the order of events;
- MAX_OPEN: beyond it the oldest waiting one ends as unknown at once; all being sent -> refused (0), not sent;
- never repeated: the book gives the driver nothing to send again;
- the form: id, name, ok False, error RESULT_UNKNOWN, unknown True; is_unknown only for that.
A small driver (Client below) plays the NetClient of 5.2a over the book: call() returns >0 / <0 / 0 and
delivers job_done to its subscribers like the core would. Calls and names made up.
"""
import cli  # noqa: F401
import random
import unittest

try:
    from core.ui_port import call_book as cb
except ImportError:         # before R68 (feature/core-r68-unknown-result)
    cb = None


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Client:
    """ the NetClient side of 5.2a over the book: transport outcomes are given by the test """
    def __init__(self, max_open=None, clock=None):
        kw = {}
        if max_open is not None:
            kw['max_open'] = max_open
        if clock is not None:
            kw['clock'] = clock
        self.book = cb.PendingCalls(**kw)
        self.delivered = []          # job_done fields the subscribers got
        self.posts = []              # (name, args) really sent

    def _deliver(self, ends):
        self.delivered += ends

    def call(self, name, outcome, job_id=0, **args):
        """ outcome: 'accepted' (job_id), 'error', 'no_answer', 'nothing_sent' """
        local, ends = self.book.sending(name)
        self._deliver(ends)
        if local == 0:
            return 0
        if outcome == 'nothing_sent':
            self.book.refused(local)
            return 0
        self.posts.append((name, args))
        if outcome == 'accepted':
            return self.book.accepted(local, job_id)
        if outcome == 'error':
            self.book.refused(local)
            return 0
        self._deliver(self.book.no_answer(local))
        return local

    def stream_job_done(self, job_id, ok=True):
        if self.book.done(job_id):
            self.delivered.append({'id': job_id, 'name': '?', 'ok': ok, 'error': ''})

    def lost(self):
        self._deliver(self.book.lost())

    def ends_of(self, job):
        return [d for d in self.delivered if d['id'] == job]


@unittest.skipUnless(cb is not None, 'call_book (R68 5.2a) not built')
class TestForm(unittest.TestCase):
    def test_constants_of_the_spec(self):
        self.assertEqual(cb.RESULT_UNKNOWN, 'connection lost - result unknown')
        self.assertEqual((cb.MAX_OPEN, cb.ENDED_KEEP_S, cb.ENDED_MAX), (64, 3600.0, 4096))

    def test_unknown_job_done_form(self):
        c = Client()
        job = c.call('cfg.set', 'no_answer', area='routing')
        (d,) = c.ends_of(job)
        self.assertEqual(d, {'id': job, 'name': 'cfg.set', 'ok': False, 'error': cb.RESULT_UNKNOWN,
                             'unknown': True})
        self.assertTrue(cb.is_unknown(d))

    def test_is_unknown_only_for_true(self):
        for f in ({'ok': False, 'error': 'x'}, {'unknown': 1}, {'unknown': 'true'}, None, [], {'ok': True}):
            self.assertFalse(cb.is_unknown(f), f)


@unittest.skipUnless(cb is not None, 'call_book (R68 5.2a) not built')
class TestOutcomes(unittest.TestCase):
    def test_no_answer_local_negative_one_end(self):
        c = Client()
        job = c.call('chan.set_courtesy', 'no_answer')
        self.assertLess(job, 0)
        self.assertEqual(len(c.ends_of(job)), 1)
        c.lost()
        self.assertEqual(len(c.ends_of(job)), 1, 'not ended twice by a later loss')

    def test_local_ids_distinct(self):
        c = Client()
        ids = [c.call('x.y', 'no_answer') for _ in range(20)]
        self.assertEqual(len(set(ids)), 20)
        self.assertTrue(all(i < 0 for i in ids))

    def test_error_answer_zero_no_job_done(self):
        c = Client()
        self.assertEqual(c.call('cfg.set', 'error'), 0)
        self.assertEqual(c.call('cfg.set', 'nothing_sent'), 0)
        c.lost()
        self.assertEqual(c.delivered, [])
        self.assertEqual(len(c.book), 0)

    def test_accepted_then_lost_one_unknown_each_open(self):
        c = Client()
        j1 = c.call('cfg.set', 'accepted', job_id=11)
        j2 = c.call('routing.audit_set', 'accepted', job_id=12)
        j3 = c.call('chan.set_courtesy', 'accepted', job_id=13)
        self.assertEqual((j1, j2, j3), (11, 12, 13))
        c.stream_job_done(12)                       # finished
        c.lost()                                    # connection / resync / logout / close
        self.assertEqual([d.get('unknown', False) for d in c.ends_of(11)], [True])
        self.assertEqual([d.get('unknown', False) for d in c.ends_of(12)], [False], 'none for a finished one')
        self.assertEqual([d.get('unknown', False) for d in c.ends_of(13)], [True])

    def test_lost_ends_commands_still_being_sent(self):
        c = Client()
        local, _ = c.book.sending('cfg.set')        # POST under way
        c.lost()
        self.assertEqual([cb.is_unknown(d) for d in c.ends_of(local)], [True])
        self.assertEqual(c.book.no_answer(local), [], 'its no_answer after the loss: no second end')
        self.assertEqual(c.book.accepted(local, 77), local, 'answer after the loss: the caller keeps the local id')
        c.stream_job_done(77)
        self.assertEqual(c.ends_of(77), [], 'its real job_done is dropped (ended already)')

    def test_late_real_job_done_dropped(self):
        c = Client()
        c.call('cfg.set', 'accepted', job_id=21)
        c.lost()
        c.stream_job_done(21)
        self.assertEqual(len(c.ends_of(21)), 1)

    def test_job_done_of_another_way_passes(self):
        c = Client()
        c.stream_job_done(999)
        self.assertEqual(len(c.ends_of(999)), 1, 'not sent by the book: passed on unchanged')

    def test_lost_twice_nothing_more(self):
        c = Client()
        c.call('cfg.set', 'accepted', job_id=31)
        c.lost()
        c.lost()
        self.assertEqual(len(c.ends_of(31)), 1)

    def test_nothing_sent_again(self):
        c = Client()
        c.call('cfg.set', 'no_answer', area='a')
        c.call('cfg.set', 'accepted', job_id=41, area='b')
        c.lost()
        c.stream_job_done(41)
        self.assertEqual(len(c.posts), 2, 'the client never sends an unknown command again')

    def test_bad_job_ids_in_stream(self):
        c = Client()
        c.call('cfg.set', 'accepted', job_id=1)
        self.assertFalse(c.book.done(True), 'bool is no job id (True == 1)')
        for bad in (None, 'x', []):
            c.book.done(bad)                        # never raises
        self.assertEqual(len(c.book), 1, 'job 1 still open')


@unittest.skipUnless(cb is not None, 'call_book (R68 5.2a) not built')
class TestKeep(unittest.TestCase):
    def test_kept_one_hour_then_a_late_one_passes(self):
        clk = Clock()
        c = Client(clock=clk)
        c.call('cfg.set', 'accepted', job_id=51)
        c.lost()
        clk.t += cb.ENDED_KEEP_S - 1
        c.stream_job_done(51)
        self.assertEqual(len(c.ends_of(51)), 1, 'within 1 h: dropped')
        c2 = Client(clock=clk)
        c2.call('cfg.set', 'accepted', job_id=52)
        c2.lost()
        clk.t += cb.ENDED_KEEP_S + 1
        c2.stream_job_done(52)
        self.assertEqual(len(c2.ends_of(52)), 2, 'beyond ENDED_KEEP_S the spec allows a second end')

    def test_at_most_ended_max(self):
        c = Client(max_open=10000)
        for j in range(1, cb.ENDED_MAX + 2):
            c.call('x.y', 'accepted', job_id=j)
        c.lost()
        c.stream_job_done(1)
        c.stream_job_done(cb.ENDED_MAX + 1)
        self.assertEqual(len(c.ends_of(1)), 2, 'the oldest was forgotten (limit)')
        self.assertEqual(len(c.ends_of(cb.ENDED_MAX + 1)), 1, 'the newest is still dropped')


@unittest.skipUnless(cb is not None, 'call_book (R68 5.2a) not built')
class TestMaxOpen(unittest.TestCase):
    def test_beyond_max_the_oldest_waiting_ends_unknown(self):
        c = Client()
        for j in range(1, cb.MAX_OPEN + 1):
            c.call('x.y', 'accepted', job_id=j)
        self.assertEqual(c.delivered, [])
        c.call('x.y', 'accepted', job_id=1000)
        self.assertEqual([cb.is_unknown(d) for d in c.ends_of(1)], [True], 'the oldest at once')
        self.assertEqual(len(c.book), cb.MAX_OPEN)
        c.stream_job_done(1)
        self.assertEqual(len(c.ends_of(1)), 1, 'its late job_done is dropped')

    def test_all_being_sent_refused_not_sent(self):
        c = Client()
        locals_ = [c.book.sending('x.y')[0] for _ in range(cb.MAX_OPEN)]
        self.assertTrue(all(i < 0 for i in locals_))
        n = len(c.posts)
        self.assertEqual(c.call('x.y', 'accepted', job_id=5), 0)
        self.assertEqual(len(c.posts), n, 'refused with 0 and not sent')
        self.assertEqual(c.delivered, [])


@unittest.skipUnless(cb is not None, 'call_book (R68 5.2a) not built')
class TestExactlyOnce(unittest.TestCase):
    def test_random_orders(self):
        rnd = random.Random(98)
        for run in range(300):
            c = Client(max_open=8)
            sent, job, done_once = [], 100, set()
            for _ in range(rnd.randint(1, 30)):
                ev = rnd.choice(('acc', 'acc', 'noans', 'err', 'done', 'done', 'lost'))
                if ev == 'acc':
                    job += 1
                    r = c.call('x.y', 'accepted', job_id=job)
                    if r:
                        sent.append(r)
                elif ev == 'noans':
                    r = c.call('x.y', 'no_answer')
                    if r:
                        sent.append(r)
                elif ev == 'err':
                    self.assertEqual(c.call('x.y', 'error'), 0)
                elif ev == 'done' and sent:
                    pos = [j for j in sent if j > 0 and j not in done_once]
                    if pos:                         # the core sends one job_done per job
                        j = rnd.choice(pos)
                        done_once.add(j)
                        c.stream_job_done(j)
                else:
                    c.lost()
            c.lost()
            for s in sent:
                self.assertEqual(len(c.ends_of(s)), 1, f'run {run}: {s} {c.ends_of(s)}')
            self.assertEqual(len(c.book), 0)


if __name__ == '__main__':
    unittest.main()
