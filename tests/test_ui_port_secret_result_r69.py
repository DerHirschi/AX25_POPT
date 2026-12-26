"""R69 (SECURITY>KOORDINATION-421 MUSS, KOORDINATION>WEB): no secret in what a network client gets back.

  * every result of a command (result=True) and every answer of a query - fast, slow, async, snapshot - goes
    through leaks.redact_result for 'net': values of secret and address keys become leaks.REDACTED, a bool or
    None under such a key stays (a state, no secret); local answers stay as they are
  * secret_result=True (the answer IS the secret: udbsync.key_new, bbs.fwdneg_code, converse.console,
    userdb.access, cfg.get): refused for 'net' BEFORE the handler runs (key_new would replace the partner's key),
    slow queries before jobs.submit; snapshot_versions leaves such a snapshot out
Counter check: without the redact in commands._with_result / queries._answer / queries._for, or without
commands.refuse_secret, the tests of that part fail. Calls and addresses: MD<n>xxx, RFC 5737.
"""
import time
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.ui_port import commands, leaks, queries
from core.ui_port.client import LocalClient, NetSession
from core.ui_port.commands import COMMANDS, CommandRefused, command
from core.ui_port.queries import QUERIES, SNAPSHOTS, QueryRefused, query, snapshot
from test_ui_port_s2_facade import Rec, fake_core, tasker_round

R = leaks.REDACTED
SECRET = {'password': 'MDpw-1234', 'auth_password': 'MDsys', 'host': '192.0.2.7', 'axip': ['198.51.100.3', 8093],
          'pw_set': True, 'prp_set': False, 'token': None, 'n': 3, 'call': 'MD2ABC',
          'rows': [{'secret': 'k', 'ip': '203.0.113.9', 'ok': 1}]}
REDACTED = {'password': R, 'auth_password': R, 'host': R, 'axip': R,
            'pw_set': True, 'prp_set': False, 'token': None, 'n': 3, 'call': 'MD2ABC',
            'rows': [{'secret': R, 'ip': R, 'ok': 1}]}

CMD, CMD_SECRET = 'test_sr.cmd', 'test_sr.cmd_secret'
Q_FAST, Q_SLOW, Q_SECRET, Q_SECRET_SLOW, SNAP, SNAP_SECRET = (
    'test_sr.fast', 'test_sr.slow', 'test_sr.secret', 'test_sr.secret_slow', 'test_sr.snap', 'test_sr.snap_secret')


class Base(unittest.TestCase):
    def setUp(self):
        for table in (COMMANDS, QUERIES, SNAPSHOTS):
            patch = mock.patch.dict(table)
            patch.start()
            self.addCleanup(patch.stop)
        self.ran = []
        command(CMD, role='admin', local_only=False, result=True)(lambda core: dict(SECRET))
        command(CMD_SECRET, role='admin', local_only=False, result=True, secret_result=True)(
            lambda core: self.ran.append(CMD_SECRET) or {'key': 'MD-new-key'})
        query(Q_FAST, role='admin', local_only=False)(lambda core: dict(SECRET))
        query(Q_SLOW, role='admin', local_only=False, slow=True)(lambda core: dict(SECRET))
        query(Q_SECRET, role='admin', local_only=False, secret_result=True)(
            lambda core: self.ran.append(Q_SECRET) or 'MDsys')
        query(Q_SECRET_SLOW, role='admin', local_only=False, slow=True, secret_result=True)(
            lambda core: self.ran.append(Q_SECRET_SLOW) or 'MDsys')
        snapshot(SNAP, role='admin', local_only=False)(lambda core: dict(SECRET))
        snapshot(SNAP_SECRET, role='admin', local_only=False, secret_result=True)(lambda core: {'v': 'x'})
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.net = NetSession(self.core, 'admin', 'MD1ADM')
        self.loc = LocalClient(self.core, role='admin')

    def done_of(self, client, start):
        rec = Rec()
        sub = client.subscribe(rec, kinds={'job_done'})
        job_id = start()
        self.assertGreater(job_id, 0)
        end = time.monotonic() + 5
        while time.monotonic() < end:
            tasker_round(self.core)
            sub.drain()
            got = [f for k, f in rec.got if k == 'job_done' and f.get('id') == job_id]
            if got:
                return got[0]
            time.sleep(0.01)
        self.fail('no job_done')


class TestRedactResult(unittest.TestCase):
    def test_redact_result(self):
        self.assertEqual(leaks.redact_result(SECRET), REDACTED)
        self.assertEqual(leaks.redact_result([SECRET, 'MD2ABC', 5]), [REDACTED, 'MD2ABC', 5])

    def test_audit_redact_unchanged(self):
        """ the audit keeps redacting bools too (only results keep states) """
        self.assertEqual(leaks.redact({'pw_set': True})['pw_set'], R)
        self.assertEqual(R, '***')     # KOORDINATION>CORE-135 builds on the constant


class TestNetResults(Base):
    def test_command_result_redacted_for_net(self):
        done = self.done_of(self.net, lambda: self.net.call(CMD))
        self.assertTrue(done['ok'], done)
        self.assertEqual(done['result'], REDACTED)

    def test_command_result_local_unchanged(self):
        done = self.done_of(self.loc, lambda: self.loc.call(CMD))
        self.assertEqual(done['result'], SECRET)

    def test_fast_query(self):
        tasker_round(self.core)         # this thread is the tasker: the query runs at once
        self.assertEqual(self.net.query(Q_FAST), REDACTED)
        self.assertEqual(self.loc.query(Q_FAST), SECRET)

    def test_slow_query(self):
        done = self.done_of(self.net, lambda: self.net.query(Q_SLOW))
        self.assertTrue(done['ok'], done)
        self.assertEqual(done['result'], REDACTED)

    def test_async_query(self):
        done = self.done_of(self.net, lambda: queries.submit_query(self.core, 'net', 'admin', Q_FAST,
                                                                   client=self.net.client_id)[1])
        self.assertTrue(done['ok'], done)
        self.assertEqual(done['result'], REDACTED)

    def test_snapshot(self):
        tasker_round(self.core)
        self.assertEqual(self.net.query(SNAP), REDACTED)
        kind, value = queries.submit_query(self.core, 'net', 'admin', SNAP, client=self.net.client_id)
        self.assertEqual((kind, value), ('value', REDACTED))
        self.assertEqual(leaks.redact_result(self.loc.query(SNAP)), REDACTED)
        self.assertEqual(self.loc.query(SNAP)['password'], SECRET['password'])


class TestSecretResult(Base):
    def test_command_refused_before_it_runs(self):
        # the audit line itself is log_throttled per client: check the audit call, not the (maybe quiet) log
        with mock.patch.object(commands, '_audit_net', wraps=commands._audit_net) as audit:
            with self.assertRaises(CommandRefused) as ctx:
                self.net.call(CMD_SECRET)
        self.assertIn(commands.SECRET_REFUSED, str(ctx.exception))
        refused = [c for c in audit.call_args_list if c.kwargs.get('refused')]
        self.assertEqual(len(refused), 1, audit.call_args_list)
        self.assertIn(commands.SECRET_REFUSED, refused[0].kwargs['refused'])
        for _ in range(3):
            tasker_round(self.core)
        time.sleep(0.05)
        self.assertEqual(self.ran, [])

    def test_command_local_runs_with_result(self):
        done = self.done_of(self.loc, lambda: self.loc.call(CMD_SECRET))
        self.assertEqual((done['ok'], done['result']), (True, {'key': 'MD-new-key'}))
        self.assertEqual(self.ran, [CMD_SECRET])

    def test_queries_refused_before_they_run(self):
        tasker_round(self.core)
        for name in (Q_SECRET, Q_SECRET_SLOW, SNAP_SECRET):
            with self.subTest(name=name):
                with self.assertRaises(QueryRefused):
                    self.net.query(name)
                with self.assertRaises(QueryRefused):
                    queries.submit_query(self.core, 'net', 'admin', name, client=self.net.client_id)
        time.sleep(0.05)
        tasker_round(self.core)
        self.assertEqual(self.ran, [])
        self.assertEqual(self.loc.query(Q_SECRET), 'MDsys')

    def test_slow_refused_before_submit(self):
        """ DEV-Core: the refusal comes before jobs.submit, not by _still_allowed after the run """
        with mock.patch.object(self.core.ui_jobs, 'submit', side_effect=AssertionError('submitted')) as sub:
            with self.assertRaises(QueryRefused):
                self.net.query(Q_SECRET_SLOW)
        sub.assert_not_called()

    def test_snapshot_versions_leave_it_out(self):
        tasker_round(self.core)
        got = self.net.snapshot_versions([SNAP, SNAP_SECRET])
        self.assertIn(SNAP, got)
        self.assertNotIn(SNAP_SECRET, got)
        self.assertIn(SNAP_SECRET, self.loc.snapshot_versions([SNAP_SECRET]))


class TestMarkedNames(unittest.TestCase):
    """ the names of the MUSS list (WEB>KOORDINATION-69 A) carry the mark """
    COMMANDS_MARKED = ('udbsync.key_new', 'bbs.fwdneg_code', 'converse.console')
    QUERIES_MARKED = ('userdb.access', 'cfg.get')

    def test_marked(self):
        import UserDB.userdb_sync_ui_port  # noqa: F401
        import UserDB.userdb_ui_port  # noqa: F401
        import bbs.bbs_ui_port_settings  # noqa: F401
        import converse.converse_ui_port  # noqa: F401
        import core.ui_port.cfg_port  # noqa: F401
        for name in self.COMMANDS_MARKED:
            self.assertTrue(COMMANDS[name].secret_result, name)
        for name in self.QUERIES_MARKED:
            self.assertTrue(QUERIES[name].secret_result, name)
        self.assertFalse(COMMANDS['cfg.export'].secret_result)     # metadata only, the file stays

    def test_default_is_no_mark(self):
        import core.ui_port.cfg_transfer_port  # noqa: F401
        self.assertFalse(COMMANDS['cfg.import'].secret_result)


if __name__ == '__main__':
    unittest.main()
