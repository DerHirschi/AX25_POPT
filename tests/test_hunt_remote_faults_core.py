"""
DEV-Core hunt (R82, KOORDINATION after CORE-261, NOT PRIO): the remote way under a bad line - the real GuiListener
and the PoPT NetClient with tests/bb_tools/faultproxy.TcpFaultProxy between them (127.0.0.1, port 0):
  - delay + jitter + chunks cut small: a large result in parts comes whole, the next query as usual;
  - the line gone in the middle of a large result (at the first part request): the query ends in a bounded time
    with the whole result or a clean error, the login goes on (resume), the next query as usual;
  - the line gone while a slow query's job runs: its result comes or a clean error, never a hang;
  - a command sent while the line is gone: it runs at most once, the caller learns its end;
  - after every case: nothing left open at the core (open queries / async of the login, transfers), no proxy
    thread left.
Harness of tests/test_tw_parts_r77.py (fake core, real GuiApi, real listener). Calls MD<n>GUI, 127.0.0.1 only.
"""
import os
import sys
import threading
import time
import unittest

import cli  # noqa: F401
from core.ui_port import commands, queries
from core.ui_port.commands import COMMANDS
from core.ui_port.queries import QUERIES
from bb_tools.faultproxy import TcpFaultProxy
from test_gui_listener_loopback_r66 import CALL, LOCAL
from test_tw_parts_r77 import NetHelper, _Parts, big

SEED = int(os.environ.get('POPT_FUNK_HUNT_SEED', '82'))     # other seeds: other cut points / chunk times
BOUND_S = 40.0          # a query / command under faults ends within this (resume ~60 s window, REQUEST_TIMEOUT 10.5)


class _Hunt(_Parts):
    def proxy(self, **kw):
        px = TcpFaultProxy((LOCAL, self.port), seed=kw.pop('seed', SEED), **kw)
        self.addCleanup(px.close)
        self.listener._allowed_hosts.add(f'{LOCAL}:{px.address[1]}')
        return px

    def client(self, px):
        return NetHelper(self).client(px.address[1], CALL)

    def pump(self, nc, until, max_s=BOUND_S):
        end = time.monotonic() + max_s
        while time.monotonic() < end and not until():
            nc.poll()
            time.sleep(0.02)
        return until()

    def settled(self, nc):
        """ back to 'connected' (a resume) and the next small query as usual """
        self.assertTrue(self.pump(nc, lambda: nc.state == 'connected'), f'state {nc.state}')
        self.assertEqual(nc.query('zztw.big', size=1000), big(1000), 'the next query as usual')

    def nothing_open(self):
        """ the core holds nothing of the logins any more: open queries / async, transfers """
        self.assertTrue(self._records(), 'the check reads the core\'s client records (not empty)')
        store = self.listener.api.transfers
        end = time.monotonic() + 5
        while time.monotonic() < end:
            open_ = [(r.id, r.open_queries, r.open_async) for r in self._records()
                     if r.open_queries or r.open_async]
            busy = store.count()
            if not open_:
                print(f'\nHUNT {self._testMethodName}: transfers held {busy} ({store.held_bytes()} bytes)',
                      file=sys.stderr)
                return
            time.sleep(0.1)
        self.fail(f'left open at the core: {open_}, transfers {busy}')

    def _records(self):
        reg = getattr(self.core, 'ui_clients', None)
        clients = getattr(reg, '_clients', {}) if reg is not None else {}
        return list(clients.values())

    def trip_at_first_part(self, px, seconds):
        """ the line goes at the first part request of a large result """
        api = self.listener.api
        orig = api._part
        tripped = []

        def part(login, body):
            if not tripped and body.get('cancel') is not True:
                tripped.append(time.monotonic())
                threading.Timer(0.05, px.gone, (seconds,)).start()
            return orig(login, body)
        api._part = part
        self.addCleanup(setattr, api, '_part', orig)
        return tripped


class TestBadLine(_Hunt):
    def test_delay_jitter_small_chunks_whole_result(self):
        px = self.proxy(delay=0.03, jitter=0.04, split=1400)
        nc = self.client(px)
        t0 = time.monotonic()
        self.assertEqual(nc.query('zztw.big', size=900_000, seed=3), big(900_000, 3))
        self.assertLess(time.monotonic() - t0, BOUND_S)
        self.settled(nc)
        self.nothing_open()

    def test_gone_in_the_middle_of_a_large_result(self):
        px = self.proxy(delay=0.01)
        nc = self.client(px)
        tripped = self.trip_at_first_part(px, 1.5)
        t0 = time.monotonic()
        try:
            got, err = nc.query('zztw.big', size=1_200_000, seed=5), None
        except Exception as ex:     # noqa: BLE001 - a clean error is allowed, its text is checked
            got, err = None, ex
        took = time.monotonic() - t0
        self.assertTrue(tripped, 'the line went during the transfer')
        self.assertGreater(px.accepted, 1, 'the client had to connect again (the cut was real)')
        self.assertLess(took, BOUND_S, f'ended after {took:.1f} s ({err!r})')
        if err is None:
            self.assertEqual(got, big(1_200_000, 5), 'whole or not at all')
        else:
            self.assertTrue(str(err), f'a reason: {err!r}')
        self.settled(nc)
        self.nothing_open()

    def test_gone_while_a_slow_job_runs(self):
        gate = threading.Event()
        orig = QUERIES['zztw.big_slow'].fnc

        def slow(core, size=0, seed=0):
            gate.wait(5)
            return orig(core, size, seed)
        QUERIES['zztw.big_slow'].fnc = slow
        self.addCleanup(setattr, QUERIES['zztw.big_slow'], 'fnc', orig)
        px = self.proxy(delay=0.01)
        nc = self.client(px)
        done = []
        nc.query_async('zztw.big_slow', {'size': 300_000, 'seed': 9}, done=lambda *a: done.append(a))
        time.sleep(0.5)
        before = px.accepted
        px.gone(1.5)
        time.sleep(0.3)
        gate.set()
        self.assertTrue(self.pump(nc, lambda: bool(done)), 'done came (result or reason), no hang')
        ok, error, value = done[0][0], done[0][1], done[0][2] if len(done[0]) > 2 else None
        if ok:
            self.assertEqual(value, big(300_000, 9))
        else:
            self.assertTrue(error, done[0])
        self.assertEqual(len(done), 1, 'done exactly once')
        self.settled(nc)
        self.assertGreater(px.accepted, before, 'the client connected again (the cut was real)')
        self.nothing_open()

    def test_command_while_gone_runs_at_most_once(self):
        ran = []
        commands.command('zzhunt.mark', role='operator', local_only=False, args={'n': (int, 0)})(
            lambda core, n: ran.append(n))
        self.addCleanup(COMMANDS.pop, 'zzhunt.mark', None)
        px = self.proxy(delay=0.01)
        nc = self.client(px)
        px.gone(1.5)
        done = []
        nc.call_async('zzhunt.mark', {'n': 7}, done=lambda *a: done.append(a))
        self.assertTrue(self.pump(nc, lambda: bool(done)), 'the caller learns the end')
        for _ in range(25):
            nc.poll()
            time.sleep(0.02)
        self.assertLessEqual(len(ran), 1, f'ran {len(ran)} times')
        self.assertEqual(len(done), 1, done)
        if not ran:
            self.assertIsNot(done[0][0], True, f'not run, so never "ok": {done[0]}')
        self.settled(nc)
        self.nothing_open()

    def test_repeated_short_cuts_during_many_small_queries(self):
        px = self.proxy(delay=0.005, jitter=0.01)
        nc = self.client(px)
        errors, good = [], 0
        t0 = time.monotonic()
        for i in range(60):
            if i in (10, 30, 45):
                px.gone(0.3)
            try:
                self.assertEqual(nc.query('zztw.big', size=2000, seed=i), big(2000, i))
                good += 1
            except AssertionError:
                raise
            except Exception as ex:     # noqa: BLE001 - counted, the hunt goes on
                errors.append(f'{i}: {ex!r}')
                if not self.pump(nc, lambda: nc.state == 'connected', 15):
                    self.fail(f'no way back after query {i} (state {nc.state}): {errors}')
        self.assertLess(time.monotonic() - t0, 3 * BOUND_S)
        self.assertGreaterEqual(good, 50, errors)
        self.settled(nc)
        self.nothing_open()

    def test_gone_five_seconds_mid_transfer(self):
        """ longer than one resume try, shorter than the resume window """
        px = self.proxy(delay=0.01)
        nc = self.client(px)
        self.trip_at_first_part(px, 5.0)
        t0 = time.monotonic()
        try:
            got, err = nc.query('zztw.big', size=1_200_000, seed=6), None
        except Exception as ex:     # noqa: BLE001
            got, err = None, ex
        self.assertLess(time.monotonic() - t0, BOUND_S, repr(err))
        if err is None:
            self.assertEqual(got, big(1_200_000, 6))
        self.settled(nc)
        self.nothing_open()

    def test_gone_past_the_resume_window_ends_cleanly(self):
        """ a line away longer than the login waits: 'lost' within a bound, the core ends the login, a new login
        works, nothing left open """
        api = self.listener.api
        api.store.resume_s = 10.0       # the shortest window the core allows (RESUME_MIN_S)
        px = self.proxy(delay=0.01)
        nc = self.client(px)
        done = []
        nc.query_async('zztw.big', {'size': 1000}, done=lambda *a: done.append(a))
        self.assertTrue(self.pump(nc, lambda: bool(done)))
        px.gone(18.0)
        t0 = time.monotonic()
        try:
            nc.query('zztw.big', size=1000)
        except Exception:               # noqa: BLE001 - no connection: expected
            pass
        self.assertTrue(self.pump(nc, lambda: nc.state == 'lost', 30), f'state {nc.state}')
        self.assertLess(time.monotonic() - t0, 30)
        time.sleep(max(0.0, 18.5 - (time.monotonic() - t0)))
        nc2 = self.client(px)
        self.assertEqual(nc2.query('zztw.big', size=1000), big(1000), 'a new login over the same line works')
        self.nothing_open()


if __name__ == '__main__':
    unittest.main()
