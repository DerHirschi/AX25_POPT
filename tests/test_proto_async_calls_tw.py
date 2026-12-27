"""
fern_gui.md 5.1b snapshot_versions and 5.2b call_async, test points 9c/9d (R68 GUI waiting points).
Independent tests of DEV-Testwache from the spec text: LocalClient (built); the NetClient part (S4, DEV-GUI)
is skipped until a NetClient exists. Own test commands and snapshots (names tw_r68.*), calls made up.
9c: the same numbers as snapshot_version per name; missing: unknown, not a snapshot, local_only over the net,
    above the role, a raising check; for EVERY registered snapshot and origin/role: present exactly when reading
    it with query would pass (rights ratchet); 65 names / a str / not str items: ValueError; never waits.
9d: ticket 0 and no done (unknown name, wrong arguments, choices, role, local_only, limit full); one done per
    ticket, only inside poll(); result of result=True; JobFailed -> done(False, text, None); order of two
    commands of one client; cancel before / after the end: no done, the command still runs; close():
    done(False, 'no connection to the core', None) for every open one.
"""
import cli  # noqa: F401
import threading
import time
import unittest

from core.ui_port import LocalClient, commands, queries
from core.ui_port.commands import COMMANDS, command, CommandRefused
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import SNAPSHOTS, snapshot
from test_ui_port_s2_facade import fake_core

try:
    from core.ui_port import NetClient  # noqa: F401
    HAVE_NET = True
except ImportError:
    HAVE_NET = False

P = 'tw_r68.'
RUN = []
GATE = threading.Event()
NAMES = []


def _reg_cmd(name, **kw):
    fnc = kw.pop('fnc')
    command(P + name, **kw)(fnc)
    NAMES.append(('c', P + name))


def _reg_snap(name, **kw):
    snapshot(P + name, **kw)(lambda core: 1)
    NAMES.append(('s', P + name))


def setUpModule():
    GATE.set()
    _reg_cmd('ok', role='viewer', local_only=False, args={'n': int}, fnc=lambda core, n: RUN.append(n))
    _reg_cmd('res', role='viewer', local_only=False, result=True, args={'n': int}, fnc=lambda core, n: {'twice': 2 * n})
    _reg_cmd('fail', role='viewer', local_only=False, fnc=lambda core: (_ for _ in ()).throw(JobFailed('tw broke')))
    _reg_cmd('admin', role='admin', local_only=False, fnc=lambda core: RUN.append('admin'))
    _reg_cmd('loc', role='viewer', local_only=True, fnc=lambda core: RUN.append('loc'))
    _reg_cmd('pick', role='viewer', local_only=False, args={'c': str}, choices={'c': ('a', 'b')},
             fnc=lambda core, c: RUN.append(c)) if 'choices' in command.__code__.co_varnames else None
    _reg_cmd('gate', role='viewer', local_only=False, args={'n': int},
             fnc=lambda core, n: (GATE.wait(5), RUN.append(n)))
    _reg_cmd('area', role='viewer', local_only=False, key='area', args={'area': str, 'n': int},
             fnc=lambda core, area, n: (GATE.wait(5), RUN.append((area, n))))
    _reg_snap('a', role='viewer', local_only=False)
    _reg_snap('loc', role='viewer', local_only=True)
    _reg_snap('adm', role='admin', local_only=False)
    _reg_snap('op', role='operator', local_only=False)


def tearDownModule():
    GATE.set()
    for kind, n in NAMES:
        if kind == 'c':
            COMMANDS.pop(n, None)
        else:
            SNAPSHOTS.pop(n, None)
            queries.QUERIES.pop(n, None)


class Rec:
    def __init__(self):
        self.got, self.threads = [], []

    def __call__(self, ok, error, result):
        self.got.append((ok, error, result))
        self.threads.append(threading.get_ident())


class Base(unittest.TestCase):
    def setUp(self):
        GATE.set()
        RUN.clear()
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.c = LocalClient(self.core)
        self.addCleanup(self.c.close)

    def drive(self, until, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.core.ui_jobs.run_fast()
            self.c.poll()
            if until():
                return True
            time.sleep(0.005)
        return False

    def settle(self, s=0.3):
        self.drive(lambda: False, s)


class TestSnapshotVersions(Base):
    def test_same_numbers_as_snapshot_version(self):
        names = [P + 'a', P + 'adm', P + 'op', P + 'loc']
        got = self.c.snapshot_versions(names)
        self.assertEqual(got, {n: self.c.snapshot_version(n) for n in names})

    def test_missing_not_error(self):
        got = self.c.snapshot_versions([P + 'a', 'tw_r68.nosuch', P + 'ok', 'channels'])
        self.assertNotIn('tw_r68.nosuch', got)
        self.assertNotIn(P + 'ok', got, 'a command is no snapshot')
        self.assertIn(P + 'a', got)

    def test_net_roles(self):
        names = [P + 'a', P + 'loc', P + 'adm', P + 'op']
        sv = queries.snapshot_versions
        self.assertEqual(set(sv(self.core, 'net', 'viewer', names)), {P + 'a'})
        self.assertEqual(set(sv(self.core, 'net', 'operator', names)), {P + 'a', P + 'op'})
        # S4 core_only: a network admin sees local_only too (net_admin.py), viewer and operator never
        self.assertEqual(set(sv(self.core, 'net', 'admin', names)), {P + 'a', P + 'op', P + 'adm', P + 'loc'})
        self.assertEqual(set(sv(self.core, 'local', 'admin', names)), set(names))

    def test_rights_ratchet_over_every_registered_snapshot(self):
        """ never more than reading it: present exactly when the snapshot query would pass the checks """
        import core.ui_port as up  # noqa: F401  (registers the real snapshots)
        from core.ui_port import net_admin
        names = sorted(SNAPSHOTS)
        diff = []
        for origin, role in (('net', 'viewer'), ('net', 'operator'), ('net', 'admin'), ('local', 'viewer'),
                             ('local', 'admin')):
            for i in range(0, len(names), queries.SNAP_NAMES_MAX):
                part = names[i:i + queries.SNAP_NAMES_MAX]
                got = set(queries.snapshot_versions(self.core, origin, role, part))
                for n in part:
                    q = queries.QUERIES.get(n) or SNAPSHOTS[n]
                    local = q.local_only and origin != 'local'
                    if local and role == 'admin':       # S4 core_only: the net_admin table decides
                        local = bool(net_admin.refusal(q, origin, role, probe=True))
                    may = commands.role_rank(role) >= commands.role_rank(q.role) and not local
                    if (n in got) != may:
                        diff.append((origin, role, n, n in got))
        self.assertEqual(diff, [])

    def test_local_only_prefix_never_over_net(self):
        """ below admin never; a network admin (S4 core_only) only what net_admin lets through - over every
        registered snapshot, not the first part (which names are in it depends on what was imported before) """
        import core.ui_port as up  # noqa: F401  (registers the real snapshots)
        import core.security.security_ui_port  # noqa: F401  (security.icon: the case of the R70 full run)
        from core.ui_port import areas, net_admin
        areas.load()
        names = sorted(SNAPSHOTS)
        bad = []
        for role in ('viewer', 'operator', 'admin'):
            for i in range(0, len(names), queries.SNAP_NAMES_MAX):
                for n in queries.snapshot_versions(self.core, 'net', role, names[i:i + queries.SNAP_NAMES_MAX]):
                    if not n.startswith(commands.LOCAL_ONLY_PREFIXES):
                        continue
                    q = queries.QUERIES.get(n) or SNAPSHOTS[n]
                    if role != 'admin' or net_admin.refusal(q, 'net', role, probe=True):
                        bad.append((role, n))
        self.assertEqual(bad, [])

    def test_bad_arguments_value_error(self):
        sv = self.c.snapshot_versions
        for bad in (P + 'a', [P + 'a'] * (queries.SNAP_NAMES_MAX + 1), [P + 'a', 3], None, {P + 'a': 1},
                    [b'x']):
            with self.subTest(bad=repr(bad)[:40]), self.assertRaises(ValueError):
                sv(bad)
        self.assertEqual(len(sv((P + 'a',) * queries.SNAP_NAMES_MAX)), 1, 'a tuple of 64 is fine')

    def test_never_waits(self):
        t = time.monotonic()
        for _ in range(200):
            self.c.snapshot_versions([P + 'a', P + 'adm'])
        self.assertLess(time.monotonic() - t, 1.0)


class TestCallAsync(Base):
    def test_refused_at_once_ticket_0_no_done(self):
        r = Rec()
        bad = [('tw_r68.nosuch', {}), (P + 'ok', {'n': 'x'}), (P + 'ok', {}), (P + 'ok', {'n': 1, 'z': 2})]
        if P + 'pick' in COMMANDS:
            bad.append((P + 'pick', {'c': 'zz'}))
        for name, args in bad:
            with self.subTest(name=name, args=args):
                self.assertEqual(self.c.call_async(name, args, done=r), 0)
        self.settle()
        self.assertEqual(r.got, [])
        self.assertEqual(RUN, [])

    def test_role_and_local_only(self):
        """ net/viewer client in this process (origin net): admin command and local_only refused at once """
        try:
            v = LocalClient(self.core, origin='net', role='viewer')
        except TypeError:
            self.skipTest('LocalClient takes no origin/role here')
        self.addCleanup(v.close)
        r = Rec()
        self.assertEqual(v.call_async(P + 'admin', {}, done=r), 0)
        self.assertEqual(v.call_async(P + 'loc', {}, done=r), 0)
        self.settle()
        self.assertEqual((r.got, RUN), ([], []))

    def test_one_done_only_inside_poll(self):
        r = Rec()
        t = self.c.call_async(P + 'res', {'n': 21}, done=r)
        self.assertGreater(t, 0)
        end = time.monotonic() + 3
        while time.monotonic() < end and not self.core.ui_jobs.run_fast() and False:
            pass
        for _ in range(50):
            self.core.ui_jobs.run_fast()
            time.sleep(0.005)
        self.assertEqual(r.got, [], 'nothing before poll()')
        self.c.poll()
        self.assertEqual(r.got, [(True, '', {'twice': 42})])
        self.assertEqual(r.threads, [threading.get_ident()])
        self.settle()
        self.assertEqual(len(r.got), 1, 'exactly once')

    def test_no_result_command_gives_none(self):
        r = Rec()
        self.c.call_async(P + 'ok', {'n': 1}, done=r)
        self.assertTrue(self.drive(lambda: r.got))
        self.assertEqual(r.got, [(True, '', None)])

    def test_job_failed(self):
        r = Rec()
        self.c.call_async(P + 'fail', {}, done=r)
        self.assertTrue(self.drive(lambda: r.got))
        ok, err, res = r.got[0]
        self.assertEqual((ok, res), (False, None))
        self.assertTrue(err)

    def test_cancel_before_end_command_still_runs(self):
        GATE.clear()
        r = Rec()
        t = self.c.call_async(P + 'gate', {'n': 7}, done=r)
        self.c.cancel(t)
        GATE.set()
        self.drive(lambda: RUN, 3)
        self.settle()
        self.assertEqual((r.got, RUN), ([], [7]))

    def test_cancel_after_end_before_poll(self):
        r = Rec()
        t = self.c.call_async(P + 'ok', {'n': 8}, done=r)
        for _ in range(100):
            self.core.ui_jobs.run_fast()
            if RUN:
                break
            time.sleep(0.005)
        self.c.cancel(t)
        self.settle()
        self.assertEqual((r.got, RUN), ([], [8]))

    def test_two_of_one_client_in_order(self):
        """ 5.2b order: two cfg.set of different areas arrive in their order """
        GATE.clear()
        r1, r2 = Rec(), Rec()
        t1 = self.c.call_async(P + 'area', {'area': 'routing', 'n': 1}, done=r1)
        t2 = self.c.call_async(P + 'area', {'area': 'web', 'n': 2}, done=r2)
        GATE.set()
        self.assertTrue(self.drive(lambda: r1.got and r2.got))
        self.assertTrue(t1 > 0 and t2 > 0)
        self.assertEqual(RUN, [('routing', 1), ('web', 2)])

    def test_job_name_rule_as_call(self):
        """ 5.2b (0b0ec923d): the same command and key while the first waits -> ticket 0, no done; the first
        runs and ends once; after its done the same command is taken again """
        GATE.clear()
        r1, r2, r3 = Rec(), Rec(), Rec()
        t1 = self.c.call_async(P + 'gate', {'n': 1}, done=r1)
        t2 = self.c.call_async(P + 'gate', {'n': 2}, done=r2)
        self.assertGreater(t1, 0)
        self.assertEqual(t2, 0)
        GATE.set()
        self.assertTrue(self.drive(lambda: r1.got))
        self.settle()
        self.assertEqual((len(r1.got), r2.got, RUN), (1, [], [1]))
        self.assertGreater(self.c.call_async(P + 'gate', {'n': 3}, done=r3), 0, 'taken again after the done')
        self.assertTrue(self.drive(lambda: r3.got))
        self.assertEqual(RUN, [1, 3])

    def test_job_name_rule_same_key_only(self):
        GATE.clear()
        a = self.c.call_async(P + 'area', {'area': 'routing', 'n': 1}, done=Rec())
        b = self.c.call_async(P + 'area', {'area': 'routing', 'n': 2}, done=Rec())
        c = self.c.call_async(P + 'area', {'area': 'web', 'n': 3}, done=Rec())
        GATE.set()
        self.assertEqual((a > 0, b, c > 0), (True, 0, True))

    def test_done_none_is_fire_and_forget(self):
        """ 5.2b signature call_async(name, args, done=None, owner=None): without done the command runs, nothing
        raises (sound.speak and the like need no answer) """
        t = self.c.call_async(P + 'ok', {'n': 5})
        self.assertGreater(t, 0)
        self.assertTrue(self.drive(lambda: RUN == [5]))
        self.settle()
        self.assertGreater(self.c.call_async(P + 'ok', {'n': 6}), 0, 'the ticket ended: not held open')

    def test_cancel_owner(self):
        GATE.clear()
        owner, r = 'tw-window-1', Rec()
        for n in range(3):
            self.c.call_async(P + 'gate', {'n': n}, done=r, owner=owner)
        self.c.cancel_owner(owner)
        GATE.set()
        self.drive(lambda: len(RUN) == 3, 3)
        self.settle()
        self.assertEqual(r.got, [])

    def test_close_ends_every_open_one(self):
        GATE.clear()
        recs = [Rec() for _ in range(3)]
        for i, r in enumerate(recs):        # other targets: not held by the one-per-name rule of the job queue
            self.assertGreater(self.c.call_async(P + 'area', {'area': f'a{i}', 'n': i}, done=r), 0)
        self.c.close()
        self.c.poll()
        for r in recs:
            self.assertEqual(r.got, [(False, 'no connection to the core', None)])
        GATE.set()
        self.settle()
        for r in recs:
            self.assertEqual(len(r.got), 1, 'no second end after close')

    def test_limit_64_local(self):
        from core.ui_port.clients import MAX_OPEN_CALLS
        self.assertEqual((MAX_OPEN_CALLS['local'], MAX_OPEN_CALLS['net']), (64, 8))
        GATE.clear()
        ts = [self.c.call_async(P + 'area', {'area': f'a{i}', 'n': i}, done=Rec()) for i in range(64)]
        # the core's job queue may be full before 64 (a refusal of the list): never more than 64 open
        self.assertGreater(sum(1 for t in ts if t > 0), 0)
        self.assertEqual(self.c.call_async(P + 'area', {'area': 'a99', 'n': 99}, done=Rec()), 0)
        GATE.set()

    def test_tickets_distinct_from_query_tickets(self):
        t = self.c.call_async(P + 'ok', {'n': 1}, done=Rec())
        q = self.c.query_async(P + 'a', None, done=lambda *a: None) if hasattr(self.c, 'query_async') else 0
        self.assertNotEqual(t, q)
        self.c.cancel(q)
        self.assertTrue(self.drive(lambda: RUN == [1]), 'cancelling the query ticket leaves the call alone')

    def test_never_waits(self):
        GATE.clear()
        t = time.monotonic()
        for i in range(30):
            self.c.call_async(P + 'area', {'area': f'a{i}', 'n': i}, done=Rec())
        self.assertLess(time.monotonic() - t, 0.5)
        GATE.set()


@unittest.skipUnless(HAVE_NET, 'NetClient (S4, DEV-GUI) not built')
class TestNetClient(unittest.TestCase):
    def test_placeholder_until_s4(self):
        self.fail('write the NetClient rows of 9c/9d (loss/resync -> RESULT_UNKNOWN, limit 8, versions table)')


if __name__ == '__main__':
    unittest.main()
