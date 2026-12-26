"""
PRIO 98 (fern_gui.md §5.2a, §13 point 9b): a writing command whose end got lost on the net - result unknown.

The book core/ui_port/call_book.PendingCalls alone, and a small stand-in of the NetClient (S4, DEV-GUI) that drives
it the way §5.2a says, with the waiters of gui/guiMain/ui_access.core_call_then (a dict job id -> done). Counter-check:
the same stand-in without the book leaves the waiter without an end.
"""
import unittest

from core.ui_port import call_book
from core.ui_port.call_book import PendingCalls, RESULT_UNKNOWN, is_unknown


class _NoAnswer(OSError):
    pass


class _Refused(Exception):
    pass


class FakeNetClient:
    """ the client side as §5.2a describes it; transport(name, args) -> job id, raises _Refused (an error answer)
    or _NoAnswer (no complete answer) """

    def __init__(self, transport, use_book=True):
        self.transport = transport
        self.book = PendingCalls() if use_book else None
        self.out = []                       # job_done fields for the next delivery round
        self.waiters = {}                   # as ui_events_tk.job_waiters: id -> done(ok, error, fields)
        self.sent = []

    def call(self, name, **args):
        local, ends = self.book.sending(name) if self.book is not None else (0, [])
        self.out += ends
        if self.book is not None and local == 0:
            return 0                        # the book is full of commands still sending: not sent
        self.sent.append(name)
        try:
            job = self.transport(name, args)
        except _Refused:
            if self.book is not None:
                self.book.refused(local)
            return 0
        except _NoAnswer:
            if self.book is None:
                return 0
            self.out += self.book.no_answer(local)
            return local
        return self.book.accepted(local, job) if self.book is not None else job

    def stream_job_done(self, fields):
        if self.book is None or self.book.done(fields['id']):
            self.out.append(fields)

    def connection_lost(self):
        if self.book is not None:
            self.out += self.book.lost()

    def deliver(self):
        out, self.out = self.out, []
        for f in out:
            done = self.waiters.pop(f['id'], None)
            if done is not None:
                done(f)

    def call_then(self, name, done, **args):
        job = self.call(name, **args)
        if job:
            self.waiters[job] = done
        return job


class TestBook(unittest.TestCase):
    def test_accepted_then_done(self):
        b = PendingCalls()
        local, ends = b.sending('cfg.set')
        self.assertLess(local, 0)
        self.assertEqual(ends, [])
        self.assertEqual(b.accepted(local, 7), 7)
        self.assertTrue(b.done(7))
        self.assertEqual(b.lost(), [])          # nothing open: no unknown end
        self.assertEqual(len(b), 0)

    def test_no_answer_unknown_under_local_id(self):
        b = PendingCalls()
        local, _ = b.sending('chan.set_courtesy')
        ends = b.no_answer(local)
        self.assertEqual(ends, [{'id': local, 'name': 'chan.set_courtesy', 'ok': False, 'error': RESULT_UNKNOWN,
                                 'unknown': True}])
        self.assertTrue(is_unknown(ends[0]))
        self.assertEqual(b.lost(), [])          # exactly once

    def test_refused_no_end(self):
        b = PendingCalls()
        local, _ = b.sending('cfg.set')
        b.refused(local)
        self.assertEqual(b.no_answer(local), [])
        self.assertEqual(b.lost(), [])

    def test_lost_ends_every_open_once(self):
        b = PendingCalls()
        l1, _ = b.sending('a')
        b.accepted(l1, 11)
        l2, _ = b.sending('b')
        b.accepted(l2, 12)
        b.done(12)
        l3, _ = b.sending('c')                  # in flight
        ends = b.lost()
        self.assertEqual(sorted((e['id'], e['name']) for e in ends), [(l3, 'c'), (11, 'a')])
        self.assertTrue(all(is_unknown(e) and e['ok'] is False for e in ends))
        self.assertEqual(b.lost(), [])
        self.assertFalse(b.done(11))            # late real job_done dropped

    def test_answer_after_lost_keeps_the_local_id(self):
        b = PendingCalls()
        local, _ = b.sending('a')
        ends = b.lost()
        self.assertEqual([e['id'] for e in ends], [local])
        self.assertEqual(b.accepted(local, 21), local)      # the caller waits on the id its end came under
        self.assertFalse(b.done(21))

    def test_foreign_job_done_passes(self):
        self.assertTrue(PendingCalls().done(99))
        self.assertFalse(PendingCalls().done('x'))

    def test_full_ends_the_oldest(self):
        b = PendingCalls(max_open=2)
        for i, n in enumerate(('a', 'b'), 1):
            loc, _ = b.sending(n)
            b.accepted(loc, i)
        _loc, ends = b.sending('c')
        self.assertEqual([(e['id'], e['name']) for e in ends], [(1, 'a')])
        self.assertFalse(b.done(1))

    def test_all_sending_refuses_the_next(self):
        """ CORE-62 KANN 2: _sending is capped as well - nothing is sent then """
        b = PendingCalls(max_open=2)
        b.sending('a')
        b.sending('b')
        self.assertEqual(b.sending('c'), (0, []))
        self.assertEqual(len(b), 2)

    def test_ended_kept_by_time(self):
        """ CORE-62 KANN 1: an id that ended as unknown is remembered by time, not only by a small count """
        now = [100.0]
        b = PendingCalls(max_open=2, clock=lambda: now[0])
        loc, _ = b.sending('a')
        b.accepted(loc, 1)
        b.lost()
        for i in range(2, 600):                 # far more unknown ends than 4 * max_open
            loc, _ = b.sending('x')
            b.accepted(loc, i)
            b.lost()
        self.assertFalse(b.done(1))             # still dropped
        loc, _ = b.sending('a')
        b.accepted(loc, 900)
        b.lost()
        now[0] += call_book.ENDED_KEEP_S + 1
        self.assertTrue(b.done(900))            # past the limit: not remembered any more (spec limit)

    def test_bool_is_no_job_id(self):
        b = PendingCalls()
        loc, _ = b.sending('a')
        b.accepted(loc, 1)
        self.assertFalse(b.done(True))
        self.assertTrue(b.done(1))

    def test_is_unknown_only_the_field(self):
        self.assertFalse(is_unknown({'ok': False, 'error': RESULT_UNKNOWN}))
        self.assertFalse(is_unknown(None))
        self.assertEqual(call_book.MAX_OPEN, 64)


class TestClientSide(unittest.TestCase):
    def setUp(self):
        self.ends = []

    def done(self, f):
        self.ends.append(f)

    def test_no_answer_gives_one_unknown_end(self):
        def t(name, args):
            raise _NoAnswer('reset')
        c = FakeNetClient(t)
        job = c.call_then('cfg.set', self.done, area='routing')
        self.assertLess(job, 0)
        self.assertEqual(self.ends, [])         # never inside call()
        c.deliver()
        self.assertEqual(len(self.ends), 1)
        self.assertTrue(is_unknown(self.ends[0]))
        self.assertEqual(c.sent, ['cfg.set'])   # not sent again
        c.connection_lost()
        c.deliver()
        self.assertEqual(len(self.ends), 1)

    def test_accepted_then_loss(self):
        c = FakeNetClient(lambda n, a: 5)
        c.call_then('routing.audit_set', self.done)
        c.connection_lost()
        c.deliver()
        self.assertEqual([is_unknown(f) for f in self.ends], [True])
        c.stream_job_done({'id': 5, 'ok': True, 'error': ''})   # late, after a resync: dropped
        c.deliver()
        self.assertEqual(len(self.ends), 1)
        self.assertEqual(c.sent, ['routing.audit_set'])

    def test_real_end_no_unknown(self):
        c = FakeNetClient(lambda n, a: 5)
        c.call_then('chan.set_courtesy', self.done)
        c.stream_job_done({'id': 5, 'ok': True, 'error': ''})
        c.connection_lost()
        c.deliver()
        self.assertEqual(self.ends, [{'id': 5, 'ok': True, 'error': ''}])

    def test_refused_gives_0_and_no_end(self):
        def t(name, args):
            raise _Refused('CommandRefused')
        c = FakeNetClient(t)
        self.assertEqual(c.call_then('cfg.set', self.done), 0)
        c.connection_lost()
        c.deliver()
        self.assertEqual(self.ends, [])

    def test_counter_check_without_book(self):
        """ without the book: the accepted command never ends after a loss, the unanswered one gives 0 (no end) """
        c = FakeNetClient(lambda n, a: 5, use_book=False)
        c.call_then('cfg.set', self.done)
        c.connection_lost()
        c.deliver()
        self.assertEqual(self.ends, [])
        self.assertIn(5, c.waiters)


if __name__ == '__main__':
    unittest.main()
