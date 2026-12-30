"""
B28 A4 (gap audit R82, PRIO 71; KOORDINATION>CORE-437): more events in the audit window.
  * mesh link lost / back and the MCast server (new member, member gone, loop) in the ring
    ax25/ax25_ports/port_events through record_limited: one line per (port, kind, key) in 10 min, at most 30 of
    an area in 10 min, the rest as one line '<area>_more' (CORE-437 a); texts printable only
  * the planner (PRIO 69): core/statistics/sched_provider reads Planner.history(): errors and refused runs,
    title printable and fixed length (CORE-437 c)
  * a mesh port never writes port_down/port_up for a lost link (its link reconnects by itself, the port loop's
    _reconnect is not used): no line twice (CORE-437 b)
Counter-checks: without the per-key throttle test_per_key_once_in_window is red, without the area cap
test_area_cap_and_more_line, without printable test_text_printable.
Example values: RFC 5737 addresses, ports 10093+n, calls MD<n>xxx.
"""
import ast
import logging
import os
import re
import time
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import port_events as pe
from core.security import net_mask as _NM
from core.statistics import sched_provider as sp
from core.statistics.port_provider import PortStatProvider
from cfg.string_tab_stat import STR_TABLE_STAT


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class Ring(unittest.TestCase):
    def setUp(self):
        pe.clear()
        self.addCleanup(pe.clear)
        self.clock = Clock()

    def lines(self):
        return pe.entries(0, 0, clock=self.clock)

    def put(self, kind, key='', text='', port=4):
        return pe.record_limited(port, kind, key=key, text=text, clock=self.clock)


class TestLimit(Ring):
    def test_per_key_once_in_window(self):
        self.assertTrue(self.put(pe.MCAST_NEW, 'MD1AAA', 'MD1AAA'))
        self.assertFalse(self.put(pe.MCAST_NEW, 'MD1AAA', 'MD1AAA'))
        self.assertTrue(self.put(pe.MCAST_NEW, 'MD2BBB', 'MD2BBB'))       # another key: its own line
        self.assertTrue(self.put(pe.MCAST_GONE, 'MD1AAA', 'MD1AAA'))      # another kind too
        self.clock.t += pe.LIMIT_WINDOW_S
        self.assertTrue(self.put(pe.MCAST_NEW, 'MD1AAA', 'MD1AAA'))       # next window
        got = [(e[2], e[3]) for e in self.lines()]
        self.assertEqual(got.count((pe.MCAST_MORE, '1')), 1)              # the one held back is counted
        self.assertEqual([k for k, _t in got].count(pe.MCAST_NEW), 3)

    def test_area_cap_and_more_line(self):
        for n in range(100):
            self.put(pe.MCAST_NEW, f'MD{n % 10}X{n:03d}', 'x')
        self.assertEqual(len(self.lines()), pe.LIMIT_AREA)                 # the 'more' line waits for the end
        self.assertTrue(self.put(pe.MESH_LOST, '', 'Meshtastic'))         # another area: its own cap
        self.clock.t += pe.LIMIT_WINDOW_S + 1
        more = [e for e in self.lines() if e[2] == pe.MCAST_MORE]
        self.assertEqual([(e[1], e[3]) for e in more], [(4, str(100 - pe.LIMIT_AREA))])
        self.assertLessEqual(more[0][0], 1_000_000.0 + pe.LIMIT_WINDOW_S)  # dated to the window's end
        self.assertEqual(len([e for e in self.lines() if e[2] == pe.MCAST_MORE]), 1)   # once only

    def test_flood_stays_small(self):
        for n in range(5000):
            self.put(pe.MCAST_GONE, f'MD{n % 10}Y{n:04d}', 'x')
            self.clock.t += 0.5
        self.clock.t += pe.LIMIT_WINDOW_S
        lines = self.lines()
        # 2500 s of a flood (5 windows): per window 30 lines and one 'more' - never the whole ring
        self.assertLessEqual(len(lines), 5 * (pe.LIMIT_AREA + 1))
        self.assertEqual(sum(int(e[3]) for e in lines if e[2] == pe.MCAST_MORE) + sum(
            1 for e in lines if e[2] == pe.MCAST_GONE), 5000)
        self.assertLessEqual(len(pe._LIM['last']), pe.LIMIT_KEYS_MAX)

    def test_text_printable(self):
        self.put(pe.MCAST_NEW, 'MD1AAA', 'MD1\x1b[31mAAA\n' + 'x' * 500)
        text = self.lines()[0][3]
        self.assertTrue(text.isprintable())
        self.assertEqual(len(text), pe.TEXT_MAX)
        pe.record(2, pe.PORT_DOWN, 'bad\x00dev\r', clock=self.clock)
        self.assertEqual(self.lines()[-1][3], 'baddev')

    def test_never_raises(self):
        self.assertFalse(pe.record_limited('x', pe.MCAST_NEW, clock=self.clock))
        self.assertFalse(pe.record_limited(1, pe.MCAST_NEW, down_s='x', clock=self.clock))


class TestProvider(Ring):
    def test_kinds_severity_and_texts(self):
        prov = PortStatProvider(get_ports=lambda: {4: SimpleNamespace(portname='MESH')}, get_mh=lambda: None,
                                get_port_cfgs=lambda: {})
        now = time.time()
        clock = Clock(now)
        pe.record_limited(4, pe.MESH_LOST, text='Meshtastic', clock=clock)
        pe.record_limited(4, pe.MESH_BACK, text='Meshtastic', down_s=12.34, clock=clock)
        pe.record_limited(4, pe.MCAST_LOOP, key='MD9SRV', text='MD9SRV', clock=clock)
        evs = prov.events(now - 10, 0)
        self.assertEqual([(e.kind, e.severity) for e in evs],
                         [('mesh_lost', 'warn'), ('mesh_back', 'info'), ('mcast_loop', 'warn')])
        self.assertEqual(evs[1].args['down_s'], '12.3')
        self.assertEqual(evs[0].args['entity'], '4 MESH')
        for kind in pe.KINDS:
            with self.subTest(kind=kind):
                self.assertIn(kind, PortStatProvider.EVENT_SEVERITY)
                texts = STR_TABLE_STAT['stat_e_' + kind]
                self.assertEqual(len(texts), 11)
                for text in texts:
                    text.format(entity='4 MESH', text='x', down_s='1')


class TestMesh(Ring):
    def test_lost_and_back(self):
        from meshtastic_fake import FakeDriver, wait_for
        from ax25.ax25_ports.mesh.link import MeshLink
        from ax25.ax25_ports.mesh.config import CONN_TCP
        driver = FakeDriver()
        link = MeshLink(5, dict(conn=CONN_TCP, host='192.0.2.10', port=10093),
                        dict(tx_gap=0.0, reconnect_min=0.01, reconnect_max=0.05), driver=driver)
        self.addCleanup(link.stop, 1.0)
        link.start()
        self.assertTrue(wait_for(lambda: link.is_connected))
        self.assertEqual(pe.entries(0, 0), [])                  # the first connect is no 'back'
        driver.lose()
        self.assertTrue(wait_for(lambda: len(driver.opened) == 2 and link.is_connected))
        got = [(e[1], e[2], e[3]) for e in pe.entries(0, 0)]
        self.assertEqual(got, [(5, pe.MESH_LOST, 'Meshtastic'), (5, pe.MESH_BACK, 'Meshtastic')])
        self.assertIsNotNone(pe.entries(0, 0)[1][4])            # down_s
        link.stop(1.0)
        self.assertEqual(len(pe.entries(0, 0)), 2)              # a stop is no loss

    def test_mesh_port_no_port_down_twice(self):
        """ CORE-437 b: the port loop's _reconnect (port_down / port_up) is not used for a lost mesh link """
        from test_meshtastic_port import PortCase
        from meshtastic_fake import wait_for

        class Case(PortCase):
            def runTest(self):
                pass
        case = Case()
        case.setUp()
        self.addCleanup(case.doCleanups)
        port = case.connected_port()
        case.driver.lose()
        self.assertTrue(wait_for(lambda: len(case.driver.opened) == 2 and port.link.is_connected))
        for _ in range(5):
            port._rx()
        kinds = [e[2] for e in pe.entries(0, 0) if e[1] == port.port_id]
        self.assertEqual(kinds, [pe.MESH_LOST, pe.MESH_BACK])
        self.assertFalse(getattr(port, '_device_lost', False))
        self.assertFalse(port._want_reconnect())
        self.assertTrue(port.device_is_running)


class TestMcast(Ring):
    def _env(self):
        from mcast_fake import McastEnv, mcast_cfg, IP_A, IP_B

        class Env(McastEnv):
            def runTest(self):
                pass
        env = Env()
        env.setUp() if hasattr(env, 'setUp') else None
        env.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD2BBB': (IP_B, 10094)},
                                  channels={0: ['MD1AAA', 'MD2BBB']}))
        self.addCleanup(env.doCleanups)
        return env

    def kinds(self):
        return [(e[2], e[3]) for e in pe.entries(0, 0)]

    def test_loop_new_gone(self):
        from mcast_fake import make_frame, SERVER_CALL, IP_C, IP_D
        env = self._env()
        for n in range(5):
            env.rx(make_frame(SERVER_CALL, IP_D, 10093 + n, payload=f'n{n}'))
        self.assertEqual(self.kinds(), [(pe.MCAST_LOOP, SERVER_CALL)])        # throttled: once
        env.rx(make_frame('MD3CCC', IP_C, 10095))
        env.srv.register_new_member('MD3CCC', port_id=env.port.port_id)
        self.assertIn((pe.MCAST_NEW, 'MD3CCC'), self.kinds())
        env.srv.del_member('MD3CCC')
        self.assertIn((pe.MCAST_GONE, 'MD3CCC'), self.kinds())
        for (kind, text) in self.kinds():
            self.assertNotIn(IP_C, text)
            self.assertNotIn(IP_D, text)

    def test_timeout_is_gone(self):
        from mcast_fake import make_frame, IP_A, IP_B
        env = self._env()
        env.rx(make_frame('MD1AAA', IP_A, 10093))
        env.rx(make_frame('MD2BBB', IP_B, 10094))
        env.srv._next_prune = 0
        env.rx(make_frame('MD1AAA', IP_A, 10093))               # prune: both active
        self.assertEqual(self.kinds(), [])
        env.srv._mcast_member_timeout['MD2BBB'] = time.time() - 10 * 3600
        env.srv._next_prune = 0
        env.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(self.kinds(), [(pe.MCAST_GONE, 'MD2BBB')])


class _Planner:
    def __init__(self, recs):
        self.recs = recs

    def history(self, limit=100, kinds=None, results=None, since=None, eid=None):
        out = [dict(r) for r in reversed(self.recs) if (not results or r['result'] in results)
               and (since is None or r['ts'] >= since)]
        return out[:limit]


class TestSched(unittest.TestCase):
    def rec(self, ts, result, reason='', title='Bake', eid='b1'):
        return dict(ts=ts, eid=eid, kind='beacon', title=title, result=result, reason=reason)

    def test_error_and_refused(self):
        from schedule.planner_const import ERROR, OK, SKIPPED
        self.assertEqual((OK, SKIPPED, ERROR), ('ok', 'skipped', 'error'))     # the literals of the provider
        now = time.time()
        recs = [self.rec(now - 50, 'ok'), self.rec(now - 40, 'error', 'exception: OSError'),
                self.rec(now - 30, 'skipped', 'window'), self.rec(now - 25, 'skipped', 'paused'),
                self.rec(now - 20, 'skipped', 'send_brake: 1 per 10 min for this entry'),
                self.rec(now - 10, 'skipped', 'remote_forbidden'), self.rec(now - 5, 'skipped', 'port busy'),
                self.rec(now - 900, 'error', 'old')]
        prov = sp.SchedStatProvider(lambda: _Planner(recs))
        evs = prov.events(now - 100, 0)
        self.assertEqual([(e.kind, e.severity) for e in evs],
                         [('sched_error', 'warn'), ('sched_refused', 'info'), ('sched_refused', 'info'),
                          ('sched_refused', 'info')])
        self.assertEqual(evs[1].args['text'], 'send_brake: 1 per 10 min for this entry')
        self.assertEqual([e.kind for e in prov.events(now - 100, 0, kinds=['sched_error'])], ['sched_error'])
        self.assertEqual(prov.available(), (True, ''))

    def test_title_printable_fixed_length(self):
        now = time.time()
        title = 'Bake\x1b]0;x\x07\n' + 'Ä' * 200
        prov = sp.SchedStatProvider(lambda: _Planner([self.rec(now, 'error', 'r\x00' * 100, title=title)]))
        ev = prov.events(now - 1, 0)[0]
        self.assertTrue(ev.args['entity'].isprintable())
        self.assertEqual(len(ev.args['entity']), sp.TITLE_MAX)
        self.assertTrue(ev.args['text'].isprintable())
        self.assertLessEqual(len(ev.args['text']), sp.REASON_MAX)

    def test_no_planner_and_broken_history(self):
        self.assertEqual(sp.SchedStatProvider(lambda: None).events(0, 0), [])
        self.assertEqual(sp.SchedStatProvider(lambda: None).available(), (False, 'stat_sched_none'))

        class Broken:
            def history(self, **kw):
                raise RuntimeError('x')
        self.assertEqual(sp.SchedStatProvider(lambda: Broken()).events(0, 0), [])

        def boom():
            raise RuntimeError('y')
        self.assertEqual(sp.SchedStatProvider(boom).events(0, 0), [])

    def test_make_and_hub(self):
        from core.statistics import hub
        self.assertIn('core.statistics.sched_provider:make', hub.DEFAULT_PROVIDERS)
        self.assertIsNone(sp.make(None))
        planner = _Planner([])
        core = SimpleNamespace(get_scheduled_tasker=lambda: SimpleNamespace(get_planner=lambda: planner))
        self.assertIs(sp.make(core)._planner(), planner)
        for key in ('stat_area_sched', 'stat_sched_none', 'stat_e_sched_error', 'stat_e_sched_refused'):
            self.assertEqual(len(STR_TABLE_STAT[key]), 11, key)


class TestSchedReasonNoAddress(unittest.TestCase):
    """ SECURITY>CORE-182 KANN: the reason of a sched event is res[1] of an action. Every reason the planner and
    its actions write from source (schedule/*.py) is a fixed code: no IP address, host name or host:port. An
    f-string reason may only fill in a REASON_* code or type(ex).__name__ - a later action with an address in
    its reason turns this red. """
    HOSTPORT = re.compile(r'[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+:\d{1,5}|\blocalhost\b|(?<![\w])[a-z0-9-]+\.[a-z]{2,}\b',
                          re.IGNORECASE)

    @staticmethod
    def _is_result(node):
        return isinstance(node, ast.Name) and node.id in ('SKIPPED', 'ERROR')

    def _reasons(self, tree):
        """ (lineno, reason node) of 'return SKIPPED|ERROR, x', '_record(.., SKIPPED|ERROR, x)' and
        '.report(eid, r, x)' """
        for node in ast.walk(tree):
            if isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple) and len(node.value.elts) == 2 \
                    and self._is_result(node.value.elts[0]):
                yield node.lineno, node.value.elts[1]
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                args = node.args
                if node.func.attr == '_record':
                    for i, arg in enumerate(args[:-1]):
                        if self._is_result(arg):
                            yield node.lineno, args[i + 1]
                elif node.func.attr == 'report' and len(args) >= 3:
                    yield node.lineno, args[2]

    def _allowed_value(self, node):
        if isinstance(node, ast.Name):
            return node.id.startswith('REASON_')
        return (isinstance(node, ast.Attribute) and node.attr == '__name__' and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name) and node.value.func.id == 'type')

    def _check_text(self, where, text):
        for m in _NM._ADDR.finditer(text):
            self.assertFalse(_NM._is_address(m), f'{where}: address in reason {text!r}')
        self.assertIsNone(self.HOSTPORT.search(text), f'{where}: host in reason {text!r}')

    def test_reasons_from_source_have_no_address(self):
        import schedule
        folder = os.path.dirname(os.path.abspath(schedule.__file__))
        seen = 0
        for name in sorted(os.listdir(folder)):
            if not name.endswith('.py'):
                continue
            with open(os.path.join(folder, name), encoding='utf-8') as f:
                tree = ast.parse(f.read(), name)
            for node in ast.walk(tree):           # the codes: module constants REASON_* = '...'
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) \
                        and isinstance(node.value.value, str) \
                        and any(isinstance(t, ast.Name) and t.id.startswith('REASON_') for t in node.targets):
                    self._check_text(f'{name}:{node.lineno}', node.value.value)
            for line, node in self._reasons(tree):
                where = f'{name}:{line}'
                seen += 1
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    self._check_text(where, node.value)
                elif isinstance(node, ast.JoinedStr):
                    for part in node.values:
                        if isinstance(part, ast.Constant):
                            self._check_text(where, part.value)
                        else:
                            self.assertTrue(self._allowed_value(part.value),
                                            f'{where}: free value in an f-string reason')
        self.assertGreater(seen, 20)              # the scan found the planner's reasons at all

    def test_scan_sees_an_address(self):
        """ counter-check: the scan reports an address, a host:port and a free f-string value """
        tree = ast.parse("def a(h):\n    return SKIPPED, 'peer 192.0.2.7 down'\n"
                         "def b(h):\n    return ERROR, 'no route to md1xxx.example:10093'\n"
                         "def c(h):\n    return ERROR, f'down: {h}'\n")
        nodes = [n for _l, n in self._reasons(tree)]
        self.assertEqual(len(nodes), 3)
        with self.assertRaises(AssertionError):
            self._check_text('a', nodes[0].value)
        with self.assertRaises(AssertionError):
            self._check_text('b', nodes[1].value)
        self.assertFalse(self._allowed_value(nodes[2].values[1].value))
        for ok in ('send_brake: 1 per 10 min for this entry', 'exception', 'backup: busy', 'conn_not_started'):
            self._check_text('ok', ok)


if __name__ == '__main__':
    unittest.main()
