"""
TESTWACHE R83: self test of the test tools in tests/bb_tools (fuzz frame, fuzz targets, state sequences, fault proxy).

Short part (normal suite, < 5 s together on a normal machine):
  * the mutator is deterministic per seed and case
  * counter checks (GEGENPROBE) - each tool finds a fault built in on purpose:
      fuzz runner: IndexError at length 7, endless loop at 0xC0 (timeout), memory eater (RLIMIT_AS), os._exit
      (crash), leak (RSS), and a clean target gives nothing; seed and case are in every fund and make the input again
      statefuzz: a station stub that doubles data after unrnr_b, and a wrong invariant: found, seed + step, shrunk
      fault proxy: loss 0.5 with seed X drops the same datagrams again, delay measurable, "gone" drops everything,
      TCP gone closes, no thread left
  * every real fuzz target a short smoke run (fixed seed); a real fund does NOT make the test red: it is printed and
    written to a file under tempfile (path printed)
Long part: POPT_FUNK_BB_LONG=1 (POPT_FUNK_BB_CASES cases per target, default 10^5, at most POPT_FUNK_BB_DEADLINE s per
target, default 120; statefuzz POPT_FUNK_BB_SEQS sequences, default 1000).
"""
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

import cli  # noqa: F401  (import order of PoPT)
from tests.bb_tools import broken_targets as bt
from tests.bb_tools import faultproxy, fuzz, fuzz_targets, statefuzz
from tests.bb_tools.fuzz import Mutator, run_fuzz

LONG = fuzz.long_run()
LINUX = sys.platform.startswith('linux')
SEED = 4711
SMOKE_SEED = 8300
SMOKE_CASES = {'lzhuf': 20}
SMOKE_DEFAULT = 100


TIMES = os.environ.get('POPT_FUNK_BB_TIMES', '') == '1'


class _Timed(unittest.TestCase):
    """ POPT_FUNK_BB_TIMES=1: the time of each test on stderr (Python < 3.12 has no --durations) """

    def setUp(self):
        if TIMES:
            t0 = time.monotonic()
            self.addCleanup(lambda: sys.stderr.write('[bb times] %.2f s %s\n' % (time.monotonic() - t0, self.id())))


def _report(name, funds):
    """ real funds: print and keep them in a file under tempfile; -> path """
    path = os.path.join(tempfile.gettempdir(), 'popt_bb_funds_%s_%d.json' % (name, os.getpid()))
    with open(path, 'w') as f:
        json.dump(funds, f, indent=1, default=str)
    return path


class TestMutator(_Timed):
    SEEDS = [b'\x00\x01\x02\x03\x04\x05\x06\x07\x08', b'MD1ABC', b'\xc0\x00abc\xc0']

    def test_deterministic_per_seed_and_case(self):
        one, two = Mutator(SEED, self.SEEDS), Mutator(SEED, self.SEEDS)
        cases = [one.case(n) for n in range(300)]
        self.assertEqual(cases, [two.case(n) for n in range(300)])
        self.assertEqual(cases[123], Mutator(SEED, self.SEEDS).case(123))       # one case alone, without the others
        self.assertNotEqual(cases[3:], [Mutator(SEED + 1, self.SEEDS).case(n) for n in range(3, 300)])
        self.assertEqual(cases[:3], self.SEEDS)                                  # the seeds run first, unchanged

    def test_every_operation(self):
        import random
        m = Mutator(1, self.SEEDS)
        for op in Mutator.OPS:
            with self.subTest(op=op):
                out = m.apply(op, bytearray(self.SEEDS[0]), random.Random(op))
                self.assertIsInstance(out, bytearray)
        self.assertEqual(len(m.apply('grow', b'abc', random.Random(1))), 4)
        self.assertEqual(len(m.apply('shrink', b'abc', random.Random(1))), 2)
        with self.assertRaises(ValueError):
            m.apply('nope', b'', random.Random(1))
        ops = set()
        for n in range(3, 400):
            ops.update(m.case_ops(n)[1])
        self.assertEqual(ops, set(Mutator.OPS))

    def test_seeds_from_env_folder(self):
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, 'kiss_stream'))
            with open(os.path.join(d, 'kiss_stream', 'a.bin'), 'wb') as f:
                f.write(b'\xc0\x00x\xc0')
            with open(os.path.join(d, 'kiss_stream', 'b.hex'), 'w') as f:
                f.write('c0 00 41 c0\nzz\n')
            env = {fuzz.ENV_SEEDS: d}
            self.assertEqual(fuzz.seeds_from_env('kiss_stream', env), [b'\xc0\x00x\xc0', b'\xc0\x00A\xc0'])
            self.assertEqual(fuzz.seeds_from_env('netrom', env), [])
        self.assertEqual(fuzz.seeds_from_env('kiss_stream', {}), [])


class TestFuzzRunnerCounterChecks(_Timed):
    """ GEGENPROBE: the runner finds each built-in fault and says seed + case """

    def _one(self, target, **kw):
        kw.setdefault('max_hits', 1)
        res = run_fuzz(target, SEED, kw.pop('cases', 200), **kw)
        self.assertTrue(res.funds, res.summary())
        fund = res.funds[0]
        self.assertEqual(fund['seed'], SEED)
        self.assertIn('seed %d case %d' % (SEED, fund['case']), str(fund))
        again = Mutator(SEED, target.seeds()).case(fund['case'])         # the repro gives the same input
        self.assertTrue(again.hex().startswith(fund['input_hex'].rstrip('.')[:64]))
        return fund, again

    def test_index_error_at_length_7(self):
        fund, data = self._one(bt.INDEX7)
        self.assertEqual(fund['kind'], 'exception')
        self.assertTrue(fund['detail'].startswith('IndexError'), fund)
        self.assertEqual(len(data), 7)
        self.assertIn('broken_targets.py', fund['tb'])

    def test_endless_loop_is_a_timeout(self):
        fund, data = self._one(bt.HANG_C0, timeout_s=0.2)
        self.assertEqual(fund['kind'], 'timeout')
        self.assertEqual(data[:1], b'\xc0')

    @unittest.skipUnless(LINUX, 'RLIMIT_AS is enforced on Linux only (macOS ignores it, Windows has no resource)')
    def test_memory_eater_hits_rlimit(self):
        fund, data = self._one(bt.EAT_DB, mem_mb=256)
        self.assertIn(fund['kind'], ('memory', 'crash'))
        self.assertEqual(data[:1], b'\xdb')

    def test_dying_child_is_a_crash(self):
        fund, data = self._one(bt.DIE_FF)
        self.assertEqual(fund['kind'], 'crash')
        self.assertIn('exit code 3', fund['detail'])
        self.assertEqual(data[:1], b'\xff')

    @unittest.skipUnless(LINUX, 'current RSS from /proc (elsewhere only the peak)')
    def test_leak_is_rss_growth(self):
        fund, _data = self._one(bt.LEAK, rss_grow_mb=24, cases=60)
        self.assertEqual(fund['kind'], 'rss')

    def test_clean_target_has_no_fund(self):
        res = run_fuzz(bt.CLEAN, SEED, 100)
        self.assertEqual(res.funds, [])
        self.assertEqual(res.done, 100)

    def test_allowed_exception_is_no_fund_but_others_are(self):
        res = run_fuzz(bt.INDEX7, SEED, 150)
        self.assertTrue(all(f['detail'].startswith('IndexError') for f in res.funds), res.funds)


SEQ_8833 = [('connect', None), ('send_b', 1000), ('run', 1), ('send_b', 129), ('send_b', 127), ('send_a', 1),
            ('port_off', None), ('send_a', 127), ('send_a', 1000), ('send_a', 127), ('send_a', 127), ('run', 60),
            ('send_a', 1000), ('send_a', 129), ('send_a', 127), ('send_a', 1000), ('param_a', ('paclen', 32)),
            ('rnr_b', None), ('unrnr_b', None), ('run', 200), ('param_a', ('maxframe', 1)), ('send_b', 128),
            ('param_b', ('paclen', 256))]


class TestStatefuzzCounterChecks(_Timed):
    def test_sequence_deterministic(self):
        self.assertEqual(statefuzz.generate(5, 50), statefuzz.generate(5, 50))
        self.assertNotEqual(statefuzz.generate(5, 50), statefuzz.generate(6, 50))
        self.assertEqual(statefuzz.generate(5, 50)[0], ('connect', None))

    def test_broken_station_found_and_shrunk(self):
        recs = statefuzz.run_campaign(1, 12, steps=20, world_ref='tests.bb_tools.broken_targets:broken_world',
                                      max_fails=1)
        self.assertTrue(recs, 'the doubled data of the stub was not found')
        rec = recs[0]
        self.assertEqual(rec['kind'], 'fail', rec)
        self.assertTrue(rec['error'].startswith('data A->B'), rec)
        self.assertIsNotNone(rec['step'])
        small = rec['small']
        self.assertLess(len(small), len(rec['actions']))
        names = [a[0] for a in small]
        self.assertIn('unrnr_b', names)
        self.assertIn('send_a', names)
        self.assertIn('seed %d step %s' % (rec['seed'], rec['step']), statefuzz.describe(rec))

    def test_wrong_invariant_found_and_shrunk(self):
        recs = statefuzz.run_campaign(1, 12, steps=20, world_ref='tests.bb_tools.broken_targets:bad_invariant_world',
                                      max_fails=1)
        self.assertTrue(recs)
        rec = recs[0]
        self.assertTrue(rec['error'].startswith('bad invariant'), rec)
        self.assertLess(len(rec['small']), len(rec['actions']))
        self.assertIn('send_a', [a[0] for a in rec['small']])

    def test_frozen_link_red_after_idle(self):
        """ lang1 30.12.: the end check waits as long as the link makes progress; a link without progress is red
            after SETTLE_TICKS idle ticks """
        actions = [('connect', None), ('run', 20), ('rnr_b', None), ('send_a', 300), ('run', 5)]
        fail = statefuzz.run_sequence(3, actions, world_factory=bt.frozen_world)
        self.assertIsNotNone(fail)
        self.assertIn('not delivered after %d ticks' % statefuzz.SETTLE_TICKS, fail['error'])

    def test_slow_link_delivers_seed_8833(self):
        """ lang1 30.12. (seeds 8301/8302): paclen 32 and maxframe 1 deliver 3638 bytes in ~408 virtual s - more
            than the old fixed 400 s, a false 'not delivered' then """
        self.assertIsNone(statefuzz.run_sequence(8833, SEQ_8833))

    def test_real_stations_smoke(self):
        recs = statefuzz.run_campaign(SMOKE_SEED, 2, steps=25)
        for rec in recs:
            print('\n[statefuzz] REAL FUND ' + statefuzz.describe(rec))
        if recs:
            print('[statefuzz] funds in ' + _report('statefuzz', recs))


def _udp_sink():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(('127.0.0.1', 0))
    s.settimeout(0.05)
    return s


def _drain(sock, until, want=None):
    """ datagrams until the time is up, or as soon as want of them are there """
    got = []
    while time.monotonic() < until and (want is None or len(got) < want):
        try:
            data, _a = sock.recvfrom(65536)
        except socket.timeout:
            continue
        got.append((time.monotonic(), data))
    return got


class TestFaultProxyCounterChecks(_Timed):
    def _loss_run(self, seed):
        sink = _udp_sink()
        self.addCleanup(sink.close)
        client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(client.close)
        with faultproxy.UdpFaultProxy(sink.getsockname(), seed=seed, loss=0.5) as px:
            for i in range(40):
                client.sendto(b'%03d' % i, px.address)
                time.sleep(0.001)
            end = time.monotonic() + 2.0
            while px.count['up'] < 40 and time.monotonic() < end:
                time.sleep(0.005)
            dropped = [n for d, n in px.dropped if d == 'up']
            got = _drain(sink, time.monotonic() + 2.0, want=40 - len(dropped))
            got += _drain(sink, time.monotonic() + 0.03)            # nothing more may come
        received = sorted(int(data) for _t, data in got)
        self.assertEqual(sorted(set(range(40)) - set(dropped)), received)
        return dropped

    def test_loss_reproducible_per_seed(self):
        first = self._loss_run(7)
        self.assertEqual(first, self._loss_run(7))
        self.assertTrue(8 <= len(first) <= 32, first)
        self.assertNotEqual(first, self._loss_run(8))

    def test_delay_measurable_and_gone_drops_all(self):
        sink = _udp_sink()
        self.addCleanup(sink.close)
        client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(client.close)
        with faultproxy.UdpFaultProxy(sink.getsockname(), seed=1, delay=0.08) as px:
            t0 = time.monotonic()
            client.sendto(b'x', px.address)
            got = _drain(sink, t0 + 2.0, want=1)
            self.assertEqual([d for _t, d in got], [b'x'])
            self.assertGreaterEqual(got[0][0] - t0, 0.075)
            px.gone(0.15)
            for i in range(10):
                client.sendto(b'g%d' % i, px.address)
            self.assertEqual(_drain(sink, time.monotonic() + 0.16), [])
            self.assertEqual(px.gone_dropped, 10)
            client.sendto(b'back', px.address)
            self.assertEqual([d for _t, d in _drain(sink, time.monotonic() + 2.0, want=1)], [b'back'])

    def test_dup_and_reorder(self):
        sink = _udp_sink()
        self.addCleanup(sink.close)
        client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(client.close)
        with faultproxy.UdpFaultProxy(sink.getsockname(), seed=3, dup=1.0) as px:
            client.sendto(b'a', px.address)
            self.assertEqual([d for _t, d in _drain(sink, time.monotonic() + 2.0, want=2)], [b'a', b'a'])
        with faultproxy.UdpFaultProxy(sink.getsockname(), seed=3, reorder=1.0) as px:
            client.sendto(b'1', px.address)
            time.sleep(0.02)
            client.sendto(b'2', px.address)
            self.assertEqual([d for _t, d in _drain(sink, time.monotonic() + 2.0, want=2)], [b'2', b'1'])
            self.assertEqual(px.swapped, [('up', 0)])

    def test_only_loopback(self):
        with self.assertRaises(ValueError):
            faultproxy.UdpFaultProxy(('203.0.113.1', 10093))

    def test_tcp_split_gone_and_clean_stop(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(('127.0.0.1', 0))
        srv.listen(4)
        self.addCleanup(srv.close)
        stop = threading.Event()

        def echo():
            srv.settimeout(0.05)
            conns = []
            while not stop.is_set():
                try:
                    c, _a = srv.accept()
                    c.settimeout(0.05)
                    conns.append(c)
                except socket.timeout:
                    pass
                except OSError:
                    break
                for c in list(conns):
                    try:
                        data = c.recv(4096)
                        if data:
                            c.sendall(data)
                        else:
                            conns.remove(c)
                            c.close()
                    except socket.timeout:
                        pass
                    except OSError:
                        conns.remove(c)
            for c in conns:
                c.close()
        th = threading.Thread(target=echo, name='tw-bb-echo', daemon=True)
        th.start()
        self.addCleanup(th.join, 2)
        self.addCleanup(stop.set)
        px = faultproxy.TcpFaultProxy(srv.getsockname(), seed=2, delay=0.03, split=3)
        try:
            c = socket.create_connection(px.address, timeout=2)
            t0 = time.monotonic()
            c.sendall(b'hello MD1ABC')
            got = b''
            while len(got) < 12:
                got += c.recv(100)
            self.assertEqual(got, b'hello MD1ABC')
            self.assertGreaterEqual(time.monotonic() - t0, 0.055)         # delay both ways
            px.gone(0.3)
            c.settimeout(1.0)
            try:
                closed = c.recv(100) == b''
            except OSError:
                closed = True
            self.assertTrue(closed)
            c.close()
            c2 = socket.create_connection(px.address, timeout=2)
            c2.settimeout(1.0)
            try:
                self.assertEqual(c2.recv(100), b'')
            except OSError:
                pass
            c2.close()
            self.assertGreaterEqual(px.refused, 1)
        finally:
            px.close()
        self.assertEqual(px.alive_threads(), [])
        self.assertEqual([t.name for t in threading.enumerate() if t.name.startswith('faultproxy-')], [])


class TestRealTargetsSmoke(_Timed):
    """ every real target a short run; a real fund is reported, never red """

    def test_smoke_all_targets(self):
        funds, lines = [], []
        for name in fuzz_targets.TARGETS:
            res = run_fuzz(fuzz_targets.ref(name), SMOKE_SEED, SMOKE_CASES.get(name, SMOKE_DEFAULT), timeout_s=5.0)
            lines.append(res.summary())
            funds.extend(res.funds)
        print('\n[fuzz smoke] ' + '\n[fuzz smoke] '.join(lines))
        for f in funds:
            print('[fuzz smoke] REAL FUND %s | %s' % (f, f['tb']))
        if funds:
            print('[fuzz smoke] funds in ' + _report('smoke', funds))
        self.assertEqual(len(lines), len(fuzz_targets.TARGETS))

    def test_every_target_documents_its_allowed_list(self):
        for name, target in fuzz_targets.TARGETS.items():
            with self.subTest(target=name):
                self.assertTrue(target.why)
                self.assertTrue(target.seeds() if not target.skip_reason() else True)


@unittest.skipUnless(LONG, 'long fuzz run only with POPT_FUNK_BB_LONG=1')
class TestLongRun(_Timed):
    """ POPT_FUNK_BB_ONLY: 'fuzz' or 'statefuzz' runs only that part (default both) """
    ONLY = os.environ.get('POPT_FUNK_BB_ONLY', '')
    SEED = int(os.environ.get('POPT_FUNK_BB_SEED', '83'))

    @unittest.skipIf(ONLY == 'statefuzz', 'POPT_FUNK_BB_ONLY=statefuzz')
    def test_long_all_targets(self):
        cases = int(os.environ.get('POPT_FUNK_BB_CASES', '100000'))
        deadline = float(os.environ.get('POPT_FUNK_BB_DEADLINE', '120'))
        funds = []
        for name in fuzz_targets.TARGETS:
            res = run_fuzz(fuzz_targets.ref(name), self.SEED, cases, timeout_s=10.0, group=5000, deadline_s=deadline,
                           max_same=2)
            print('[fuzz long] ' + res.summary(), flush=True)
            for f in res.funds:
                print('[fuzz long] REAL FUND %s | %s' % (f, f['tb']), flush=True)
            funds.extend(res.funds)
        print('[fuzz long] funds in ' + _report('long', funds), flush=True)

    @unittest.skipIf(ONLY == 'fuzz', 'POPT_FUNK_BB_ONLY=fuzz')
    def test_long_statefuzz(self):
        seqs = int(os.environ.get('POPT_FUNK_BB_SEQS', '1000'))
        deadline = float(os.environ.get('POPT_FUNK_BB_SEQ_DEADLINE', '300'))
        t0 = time.monotonic()
        recs = statefuzz.run_campaign(self.SEED, seqs, steps=60, max_fails=5, deadline_s=deadline,
                                      on_fail=lambda r: print('[statefuzz long] REAL FUND ' + statefuzz.describe(r),
                                                              flush=True))
        print('[statefuzz long] %d sequences of 60 steps from seed %d in %.0f s, %d funds'
              % (statefuzz.run_campaign.last_count, self.SEED, time.monotonic() - t0, len(recs)), flush=True)
        if recs:
            print('[statefuzz long] funds in ' + _report('long_statefuzz', recs), flush=True)


if __name__ == '__main__':
    unittest.main()
