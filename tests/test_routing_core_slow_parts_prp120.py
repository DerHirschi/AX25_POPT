"""
PRP-120 (live log 2.127.97, KOORDINATION): _routing_task up to 3 s with no GC share. The slow round log named the
part ('events' up to 2.5 s, 'cli' up to 3.6 s) but not what ran: now it names the slowest L4 event (kind, session,
the session's last CLI command) and the last CLI command of the slowest session. Engine double from the R71 budget
test, real methods; invented calls only.
"""
import time
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import log_helpers
from core.routing import engine as E
from test_routing_core_budget_r71 import Eng, Sess


class CliSess(Sess):
    """ an L4 session whose CLI runs a command: 'data' runs it at once, the CLI cron is slow afterwards """
    def __init__(self, uid, cmd, cost=0.0, cron_cost=0.0):
        super().__init__(uid)
        self.cmd_cost = cost
        self.cli = SimpleNamespace(last_cmd='', cli_cron=lambda: time.sleep(cron_cost))
        self._cmd = cmd

    def receive_netrom_data(self, data, link_done=False):
        self.cli.last_cmd = self._cmd
        time.sleep(self.cmd_cost)


class TestSlowParts(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()
        self.addCleanup(log_helpers._THROTTLE.reset)

    def logged(self, eng):
        with self.assertLogs('PoPT', 'WARNING') as cm:
            eng.core_task()
        return '\n'.join(cm.output)

    def test_slow_event_names_kind_session_and_command(self):
        """ one 'data' event runs a command for 0.6 s: the log names the event, its session and the command """
        quick, slow = CliSess('MD1AAA', 'MH'), CliSess('MD1BBB', 'NODES', cost=0.6)
        eng = Eng([quick, slow])
        eng._sess_events.extend([(quick, 'data', (b'MH\r', False)), (slow, 'data', (b'N\r', False))])
        text = self.logged(eng)
        self.assertIn('slowest event data MD1BBB 0.6', text)
        self.assertIn('(command NODES)', text)
        self.assertNotIn('slowest event data MD1AAA', text)

    def test_slow_call_event_names_its_method(self):
        s = Sess('MD2AAA', cost=0.6)
        eng = Eng()
        eng._sess_events.append((s, 'call', ('work', (1,), {})))
        self.assertIn('slowest event call:work MD2AAA', self.logged(eng))

    def test_cir_data_names_the_circuit_session(self):
        slow = CliSess('MD3AAA', 'MAP', cost=0.6)
        cir = SimpleNamespace(my_id=3, created=1.0, session=slow)
        eng = Eng()
        eng._sess_events.append((None, 'cir_data', (cir, (3, 1.0), b'MAP\r')))
        text = self.logged(eng)
        self.assertIn('slowest event cir_data MD3AAA', text)
        self.assertIn('(command MAP)', text)

    def test_slow_cli_cron_names_the_last_command(self):
        """ the part 'cli': the CLI cron of a session works on for 0.6 s after its command (e.g. a table) """
        s = CliSess('MD4AAA', 'DUMP', cron_cost=0.6)
        s.cli.last_cmd = 'DUMP'
        text = self.logged(Eng([s]))
        self.assertIn('slowest session MD4AAA cli 0.6', text)
        self.assertIn('(command DUMP)', text)
        self.assertNotIn('slowest event', text)

    def test_without_cli_no_command(self):
        """ BBS session, no CLI command yet: the line stays as before """
        text = self.logged(Eng([Sess('MD5FWD', cost=0.6, bbs=True)]))
        self.assertIn('slowest session MD5FWD bbs', text)
        self.assertNotIn('command', text)

    def test_event_reset_each_round(self):
        """ a slow event of an earlier round is not named again in a later slow round """
        slow = CliSess('MD6AAA', 'NODES', cost=0.6)
        eng = Eng([Sess('MD6CRN', cost=0.6)])
        eng._sess_events.append((slow, 'data', (b'N\r', False)))
        self.logged(eng)
        log_helpers._THROTTLE.reset()
        text = self.logged(eng)
        self.assertNotIn('slowest event', text)

    def test_dispatch_outside_core_task(self):
        """ shutdown calls dispatch_sessions without core_task: no error, events handled """
        s = CliSess('MD7AAA', 'MH')
        eng = Eng()
        eng._sess_events.append((s, 'data', (b'MH\r', False)))
        self.assertEqual(E.RoutingEngine.dispatch_sessions(eng), 1)


class TestCliKeepsTheName(unittest.TestCase):
    def test_find_cmd_sets_last_cmd_before_it_runs(self):
        """ the real NODE CLI: the name of the command is known while it runs; unknown input changes nothing """
        from cli_fake import make_cli, resolve
        c, _sent = make_cli('NODE')
        self.assertEqual(c.last_cmd, '')
        seen = []
        c._command_set = {k: (v[0], (lambda name: (lambda: seen.append((name, c.last_cmd)) or name))(k), v[2], v[3])
                          for k, v in c._command_set.items()}
        c._resolve_patched = True
        self.assertEqual(resolve(c, 'MH'), 'MH')
        self.assertEqual(seen, [('MH', 'MH')])
        resolve(c, 'XQZW')
        self.assertEqual(c.last_cmd, 'MH')

if __name__ == '__main__':
    unittest.main()
