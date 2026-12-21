"""PRIO 10: CLI ROUTING LOCKS [call] - the routing locks as text, same data as the GUI part 'locks'."""
import time
import threading
import unittest
from unittest import mock
from types import SimpleNamespace

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cli.cli_commands.cli_cmd_routing import CliCmdRouting
from core.routing import cli_view
from core.routing import locks as L
from core.routing.engine import RoutingEngine
from core.routing.route_check import DEAD, PairState
from core.routing.routing_db import Peer

NOW = time.mktime((2026, 12, 20, 21, 30, 0, 0, 0, -1))


class _Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def _peer(call, **cfg):
    return Peer(dict(call=call, port_id=0, **cfg))


class TestPeek(unittest.TestCase):
    def test_peek_changes_nothing(self):
        clock = _Clock()
        seen = L.LockSeen(clock)
        a = _peer('MD1AAA', no_export_via=['MD2BBB'])
        self.assertIsNone(L.build([a], seen=seen, observe=False)['entries'][0]['since'])
        self.assertTrue(seen.first)                         # the worker's first look is still to come
        L.build([a], seen=seen)                             # worker: lock older than PoPT
        clock.t = 1060.0
        a2 = _peer('MD1AAA', no_export_via=['MD2BBB', 'MD3CCC'])
        before = dict(seen._seen)
        entries = L.build([a2], seen=seen, observe=False)['entries']
        self.assertEqual([e['since'] for e in entries], [None, 1060.0])   # unseen lock: new (now)
        self.assertEqual(seen._seen, before)
        clock.t = 1100.0
        self.assertEqual([e['since'] for e in L.build([a2], seen=seen)['entries']], [None, 1100.0])

    def test_engine_cli_locks_reads_only(self):
        eng = RoutingEngine(popt_handler=None)
        eng.db.peers = [_peer('MD1AAA', no_transit_with=['MD2BBB'])]
        with eng.db.lock:
            locks = eng.cli_locks()
        self.assertEqual(locks['links']['MD1AAA']['codes'], 'T')
        self.assertTrue(eng.lock_seen.first)
        self.assertEqual(eng.lock_seen._seen, {})


class TestForCall(unittest.TestCase):
    def test_link_and_destination(self):
        a = _peer('MD1AAA', no_export_via=['MD2BBB'])
        auto = _peer('MD4AUT')
        auto.lock_transit_all = True
        db = SimpleNamespace(route_penalty={}, route_blocks={('MD7DST', 'MD1AAA'): 0})
        res = L.build([a, auto], None, db)
        self.assertEqual([(e['kind'], e['link'] or e['dest']) for e in L.for_call(res, 'MD1AAA')],
                         [('export', 'MD1AAA'), ('transit', 'MD4AUT'), ('route', 'MD7DST')])
        self.assertEqual([e['kind'] for e in L.for_call(res, 'MD7DST')], ['route'])   # no link: no '*'
        self.assertEqual(L.for_call(res, 'MD9XXX'), [])
        self.assertEqual([e['link'] for e in L.for_call(res, 'MD9XXX', is_link=True)], ['MD4AUT'])
        self.assertEqual([e['kind'] for e in L.for_call(res, 'MD1AAA', is_link=False)], ['export', 'route'])
        self.assertEqual(L.for_call({}, 'MD1AAA'), [])


def _locks():
    a = _peer('MD1AAA', no_export_via=['MD2BBB'])
    auto = _peer('MD4AUT')
    auto.lock_export_all = True
    state = PairState('MD7DST', 'MD1AAA')
    state.state, state.blocked, state.since, state.lock, state.level = DEAD, True, NOW - 600, 3600.0, 1
    check = SimpleNamespace(cfg={'blocked': [['MD6DST', 'MD2BBB']]}, pairs={('MD7DST', 'MD1AAA'): state})
    db = SimpleNamespace(route_penalty={('MD8DST', 'MD2BBB'): [4, 100]}, route_blocks={})
    res = L.build([a, auto], check, db)
    for e in res['entries']:
        if e['kind'] == 'export' and e['source'] == 'link_cfg':
            e['since'] = NOW - 2 * 86400                    # first seen two days ago
    return res


class TestShowLocks(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(cli_view.show_locks({}, now=NOW), 'No locks.\r')
        self.assertEqual(cli_view.show_locks(_locks(), 'md9xxx', now=NOW), 'No locks for MD9XXX.\r')

    def test_all(self):
        lines = cli_view.show_locks(_locks(), now=NOW).split('\r')
        self.assertEqual(lines[:2], list(cli_view.LOCK_MARKS))
        text = '\n'.join(lines)
        self.assertIn('MD1AAA     E< R1', text)
        self.assertIn('MD2BBB     E> R1 P1', text)
        self.assertIn('MD4AUT     E< E>', text)
        self.assertIn('MD8DST      P1         MD2BBB', text)
        self.assertIn('export   link_cfg  MD1AAA gets none via MD2BBB', text)
        self.assertIn('export   auto      MD4AUT gets none via * (both ways)', text)
        self.assertIn('route    manual    MD6DST via MD2BBB', text)
        self.assertIn('penalty  probation MD8DST via MD2BBB x4', text)
        rows = {line.split()[0] + line.split()[1]: line for line in lines if line[:1] in 'erpt' and '  ' in line}
        self.assertTrue(rows['exportlink_cfg'].endswith(time.strftime('%d.%m. %H:%M',
                                                                      time.localtime(NOW - 2 * 86400))))
        self.assertTrue(rows['exportauto'].endswith('start'))
        check_row = rows['routecheck']
        self.assertIn(time.strftime('%H:%M', time.localtime(NOW - 600)), check_row)     # since today
        self.assertTrue(check_row.endswith(time.strftime('%H:%M', time.localtime(NOW + 3000)) + ' (2x)'))
        self.assertEqual(lines[-1], '')
        self.assertLessEqual(max(len(line) for line in lines), 79)

    def test_filter(self):
        text = cli_view.show_locks(_locks(), 'MD7DST', now=NOW)
        self.assertIn('MD7DST      R1         MD1AAA', text)
        lines = text.split('\r')
        self.assertFalse([line for line in lines if line.startswith('MD1AAA')])   # only the asked call
        self.assertEqual([line.split()[0] for line in lines[5:] if line], ['route'])
        self.assertIn('export   auto      MD4AUT', cli_view.show_locks(_locks(), 'MD7DST', now=NOW, is_link=True))


class _Cmd(CliCmdRouting):
    def __init__(self, engine, args):
        self._popt_handler = SimpleNamespace(get_routing_engine=lambda: engine)
        self._test_args = args

    def _args(self):
        return self._test_args

    def _is_sysop(self):
        return False


class TestCommand(unittest.TestCase):
    def test_routing_locks_for_everybody(self):
        eng = RoutingEngine(popt_handler=None)
        eng.db.peers = [_peer('MD1AAA', no_transit_with=['MD2BBB'])]
        out = _Cmd(eng, 'LOCKS').cmd_routing()
        self.assertIn('transit  link_cfg  MD1AAA <> MD2BBB', out)
        self.assertIn('No locks for MD3CCC.', _Cmd(eng, 'LOCK md3ccc').cmd_routing())
        self.assertIn('MD2BBB     T', _Cmd(eng, 'LOCKS MD2BBB-0').cmd_routing())
        eng.db.peers.append(_peer('MD3CCC'))
        auto = _peer('MD4AUT')
        auto.lock_export_all = True
        eng.db.peers.append(auto)
        self.assertIn('MD4AUT gets none via *', _Cmd(eng, 'LOCKS MD3CCC').cmd_routing())   # a link
        self.assertIn('No locks for MD5DST.', _Cmd(eng, 'LOCKS MD5DST').cmd_routing())   # not a link
        self.assertTrue(eng.lock_seen.first)                    # the CLI never moves the tracker

    def test_busy_lock_gives_busy_text(self):
        from cli.cli_commands.cli_cmd_routing import BUSY_TEXT
        eng = RoutingEngine(popt_handler=None)
        held, release = threading.Event(), threading.Event()

        def hold():
            with eng.db.lock:
                held.set()
                release.wait(10)
        t = threading.Thread(target=hold, daemon=True)
        t.start()
        held.wait(5)
        try:
            with mock.patch('cli.cli_commands.cli_cmd_routing.CLI_WAIT', 0.05):
                self.assertEqual(_Cmd(eng, 'LOCKS').cmd_routing(), BUSY_TEXT)
        finally:
            release.set()
            t.join(5)


if __name__ == '__main__':
    unittest.main()
