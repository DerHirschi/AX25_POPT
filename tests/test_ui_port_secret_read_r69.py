"""R69 S4 secret_read (SKIZZE_FERN_ADMIN_TRANSPORT §3-§5, N172/N173, KOORDINATION 26.12.): a remote admin reads
a secret or an address only when the client asks for it (reveal), never by default.

  * without reveal nothing changes (421): redacted answers, secret_result refused before it runs
  * reveal from net admin: the answer unredacted but for leaks.NEVER_READ (hashes, key material: still '***'), one
    audit line secret_read (entry, target, field paths - never a value), job_done with secret=True
  * refused before anything runs: reveal below admin, StepUpRequired while gui.step_up is on without a step-up of
    the last 10 min (a read error of the switch = on), more than 30 reveals of one account an hour (notice once)
  * a secret_result command runs from the net only with reveal (udbsync.key_new: the new key is not lost)
  * local clients: no gate, no audit
Counter check: without the gate in queries._check / commands.dispatch, or with redact_result instead of
gate.out, these fail. Calls and addresses: MD<n>xxx, RFC 5737.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
import UserDB.userdb_sync_ui_port  # noqa: F401  registers udbsync.* before the tables are patched
from core.ui_port import commands, leaks, queries, secret_gate
from core.ui_port.clients import registry
from core.ui_port.commands import CommandRefused, command
from core.ui_port.queries import QueryRefused, query, snapshot
from test_ui_port_secret_result_r69 import (Base, CMD, CMD_SECRET, Q_FAST, Q_SECRET, Q_SECRET_SLOW, Q_SLOW,
                                            REDACTED, SECRET, SNAP)
from test_ui_port_s2_facade import tasker_round

R = leaks.REDACTED
Q_HASH = 'test_sr.hash'
HASHES = {'gui_pw_hash': 'ab12', 'prp_pw_sha256': 'cd34', 'host_mask': 'm', 'telnet_pw_hash': 'ef',
          'password': 'MDpw-9', 'pw_set': True}


class Gate(Base):
    def setUp(self):
        super().setUp()
        secret_gate._reset()
        self.addCleanup(secret_gate._reset)
        query(Q_HASH, role='admin', local_only=False)(lambda core: dict(HASHES))
        self.sec = mock.MagicMock()
        p = mock.patch('core.security.get_security', lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)
        self.switch(False)

    def switch(self, on):
        p = mock.patch.object(secret_gate, 'step_up_on', lambda: on)
        p.start()
        self.addCleanup(p.stop)

    def audits(self):
        return [c for c in self.sec.audit.call_args_list if c.args[:2] == ('gui', 'secret_read')]

    def rec(self, client=None):
        return registry(self.core).get((client or self.net).client_id)


class TestReveal(Gate):
    def test_without_reveal_unchanged(self):
        tasker_round(self.core)
        self.assertEqual(self.net.query(Q_FAST), REDACTED)
        with self.assertRaises(QueryRefused):
            self.net.query(Q_SECRET)
        self.assertEqual(self.audits(), [])

    def test_fast_query_revealed_and_audited(self):
        tasker_round(self.core)
        self.assertEqual(self.net.query_reveal(Q_FAST), SECRET)
        (audit,) = self.audits()
        self.assertEqual(audit.kwargs['entry'], Q_FAST)
        self.assertEqual(audit.kwargs['call'], 'MD1ADM')
        self.assertEqual(audit.kwargs['login'], self.net.client_id)
        fields = audit.kwargs['fields'].split(',')
        self.assertEqual(set(fields), {'password', 'auth_password', 'host', 'axip', 'rows.0.secret', 'rows.0.ip'})
        self.assertNotIn('MDpw-1234', str(audit))                     # never a value

    def test_never_read_stays_masked(self):
        tasker_round(self.core)
        got = self.net.query_reveal(Q_HASH)
        self.assertEqual(got, dict(HASHES, gui_pw_hash=R, prp_pw_sha256=R, host_mask=R, telnet_pw_hash=R))
        self.assertEqual(self.audits()[0].kwargs['fields'], 'password')

    def test_slow_query_job_done_secret(self):
        done = self.done_of(self.net, lambda: self.net.query_reveal(Q_SLOW))
        self.assertEqual((done['ok'], done['result'], done.get('secret')), (True, SECRET, True))
        plain = self.done_of(self.net, lambda: self.net.query(Q_SLOW))
        self.assertNotIn('secret', plain)                              # unchanged without reveal

    def test_async_query(self):
        done = self.done_of(self.net, lambda: queries.submit_query(self.core, 'net', 'admin', Q_FAST,
                                                                   client=self.net.client_id, reveal=True)[1])
        self.assertEqual((done['result'], done.get('secret')), (SECRET, True))

    def test_snapshot(self):
        tasker_round(self.core)
        self.assertEqual(self.net.query_reveal(SNAP), SECRET)
        self.assertEqual(len(self.audits()), 1)

    def test_secret_result_query_runs_with_reveal(self):
        tasker_round(self.core)
        self.assertEqual(self.net.query_reveal(Q_SECRET), 'MDsys')
        self.assertEqual(self.audits()[0].kwargs['fields'], '*')     # the answer is the secret itself
        done = self.done_of(self.net, lambda: self.net.query_reveal(Q_SECRET_SLOW))
        self.assertEqual((done['result'], done['secret']), ('MDsys', True))

    def test_command_result(self):
        done = self.done_of(self.net, lambda: self.net.call_reveal(CMD))
        self.assertEqual((done['ok'], done['result'], done.get('secret')), (True, SECRET, True))
        done = self.done_of(self.net, lambda: self.net.call(CMD))
        self.assertEqual((done['result'], done.get('secret')), (REDACTED, None))

    def test_secret_result_command_only_with_reveal(self):
        with self.assertRaises(CommandRefused):
            self.net.call(CMD_SECRET)
        self.assertEqual(self.ran, [])
        done = self.done_of(self.net, lambda: self.net.call_reveal(CMD_SECRET))
        self.assertEqual((done['result'], done['secret']), ({'key': 'MD-new-key'}, True))
        self.assertEqual(self.ran, [CMD_SECRET])

    def test_result_only_to_the_asking_client(self):
        """ SECURITY>CORE-67: a revealed result reaches the sender alone - not another login of the same account,
        not the local GUI, not a subscription without a client (the Tk collector, a log) """
        from core.ui_port.client import NetSession
        from test_ui_port_s2_facade import Rec
        other, seen = NetSession(self.core, 'admin', 'MD1ADM'), {}
        subs = {}
        for key, client in (('other', other), ('local', self.loc)):
            seen[key] = Rec()
            subs[key] = client.subscribe(seen[key], kinds={'job_done'})
        seen['bus'] = Rec()
        self.core.ui_events.subscribe(seen['bus'], kinds={'job_done'})
        done = self.done_of(self.net, lambda: self.net.call_reveal(CMD_SECRET))
        self.assertEqual(done['result'], {'key': 'MD-new-key'})
        for sub in subs.values():
            sub.drain()
        for key in ('other', 'local'):
            self.assertEqual([f for k, f in seen[key].got if f.get('id') == done['id']], [], key)
        self.assertTrue(all('result' not in f for _k, f in seen['bus'].got), seen['bus'].got)

    def test_key_new_notice_each_time(self):
        """ SECURITY>CORE-67: the real udbsync.key_new is marked; each granted reveal of it raises a warn notice,
        with the partner, never the key """
        real = commands.COMMANDS['udbsync.key_new']
        self.assertTrue(real.secret_result and real.result)
        self.assertIn('udbsync.key_new', secret_gate.NOTICE_ENTRIES)
        rec = self.rec()
        rec.peer = '192.0.2.44'
        for _ in range(2):
            gate = secret_gate.open_gate(rec, 'net', 'admin', real, {'call': 'MD5PAR'}, reveal=True)
            self.assertEqual(gate.out({'key': 'ab' * 16}), {'key': 'ab' * 16})
        notices = [c for c in self.sec.notice.call_args_list if c.args[:2] == ('gui', 'secret_read_key_new')]
        self.assertEqual(len(notices), 2)
        self.assertEqual(notices[0].kwargs['severity'], 'warn')
        self.assertIn('MD5PAR', notices[0].kwargs['text'])
        self.assertNotIn('abab', str(notices))
        self.assertEqual(self.audits()[0].kwargs['ip'], '192.0.2.44')
        self.assertEqual(self.audits()[0].kwargs['target'], 'call=MD5PAR')

    def test_reveal_on_command_without_result_refused(self):
        name = 'test_sr.noresult'
        command(name, role='admin', local_only=False)(lambda core: None)
        with self.assertRaises(CommandRefused):
            self.net.call_reveal(name)

    def test_local_no_gate_no_audit(self):
        tasker_round(self.core)
        self.assertEqual(queries.run_query(self.core, 'local', 'admin', Q_FAST, client=self.loc.client_id,
                                           reveal=True), SECRET)
        self.assertEqual(self.loc.query(Q_HASH), HASHES)                # the local GUI as before
        self.assertEqual(self.audits(), [])


class TestRefused(Gate):
    def test_below_admin(self):
        from core.ui_port.client import NetSession
        query('test_sr.op', role='operator', local_only=False)(lambda core: dict(SECRET))
        op = NetSession(self.core, 'operator', 'MD3OPR')
        tasker_round(self.core)
        self.assertEqual(op.query('test_sr.op'), REDACTED)
        with self.assertRaises(QueryRefused) as ctx:
            op.query_reveal('test_sr.op')
        self.assertIn("needs role 'admin'", str(ctx.exception))
        self.assertEqual(self.audits(), [])

    def test_step_up_required(self):
        self.switch(True)
        tasker_round(self.core)
        with self.assertRaises(QueryRefused) as ctx:
            self.net.query_reveal(Q_SECRET)
        self.assertTrue(str(ctx.exception).startswith(secret_gate.STEP_UP_REQUIRED), ctx.exception)
        with self.assertRaises(CommandRefused):
            self.net.call_reveal(CMD_SECRET)
        self.assertEqual((self.ran, self.audits()), ([], []))           # nothing ran, nothing read
        import time
        self.rec().mark_step_up()                                       # the listener's step-up (DEV-Web)
        self.assertEqual(self.net.query_reveal(Q_SECRET), 'MDsys')
        self.rec().mark_step_up(time.monotonic() - secret_gate.STEP_UP_S - 1)
        with self.assertRaises(QueryRefused):
            self.net.query_reveal(Q_SECRET)

    def test_switch_read_error_counts_as_on(self):
        with mock.patch('cfg.popt_config.POPT_CFG.get_web_cfg', side_effect=RuntimeError('broken')):
            with self.assertLogs('PoPT', 'WARNING'):
                self.assertTrue(_real_step_up_on())
        with mock.patch('cfg.popt_config.POPT_CFG.get_web_cfg', return_value={'gui': {}}):
            self.assertFalse(_real_step_up_on())                        # off by default
        with mock.patch('cfg.popt_config.POPT_CFG.get_web_cfg', return_value={'gui': {'step_up': True}}):
            self.assertTrue(_real_step_up_on())
        with mock.patch('cfg.popt_config.POPT_CFG.get_web_cfg', return_value={'gui': 'bogus'}):
            self.assertTrue(_real_step_up_on())

    def test_brake_per_account_and_notice_once(self):
        from core.ui_port.client import NetSession
        tasker_round(self.core)
        for _ in range(secret_gate.READS_PER_HOUR):
            self.net.query_reveal(Q_FAST)
        other = NetSession(self.core, 'admin', 'MD1ADM')               # a new login of the same account
        for client in (self.net, other, self.net):
            with self.assertRaises(QueryRefused) as ctx:
                client.query_reveal(Q_FAST)
            self.assertIn(secret_gate.LIMIT_TEXT, str(ctx.exception))
        self.assertEqual(self.sec.notice.call_count, 1)
        self.assertEqual(self.sec.notice.call_args.kwargs['severity'], 'warn')
        self.assertEqual(len(self.audits()), secret_gate.READS_PER_HOUR)
        self.assertEqual(self.net.query(Q_FAST), REDACTED)              # without reveal it goes on
        third = NetSession(self.core, 'admin', 'MD4ADM')                # another account has its own
        self.assertEqual(third.query_reveal(Q_FAST), SECRET)

    def test_brake_window(self):
        for i in range(secret_gate.READS_PER_HOUR):
            self.assertTrue(secret_gate._take('MD1ADM', 1000.0 + i))
        self.assertFalse(secret_gate._take('MD1ADM', 1000.0 + secret_gate.WINDOW_S - 1))
        self.assertTrue(secret_gate._take('MD1ADM', 1000.0 + secret_gate.WINDOW_S))


class TestParts(unittest.TestCase):
    def test_step_up_on_the_record(self):
        from core.ui_port.clients import ClientRecord
        rec = ClientRecord('net9', 'net', 'admin', 'MD1ADM')
        self.assertFalse(rec.step_up_ok(100.0))
        rec.mark_step_up(100.0)
        self.assertTrue(rec.step_up_ok(100.0 + secret_gate.STEP_UP_S - 1))
        self.assertFalse(rec.step_up_ok(100.0 + secret_gate.STEP_UP_S))
        self.assertFalse(rec.step_up_ok(50.0))                          # a clock jump back: no step-up
        rec.step_up_until = True
        self.assertFalse(rec.step_up_ok(100.0))
        self.assertFalse(secret_gate.step_up_ok(object()))              # a record without it


    def test_reveal_paths(self):
        value, paths = leaks.reveal({'a': [{'ip': '192.0.2.1', 'n': 1}], 'pw': None, 'priv_key': 'k',
                                     'secrets': {'password': 'x', 'gui_pw_hash': 'h'}})
        self.assertEqual(value, {'a': [{'ip': '192.0.2.1', 'n': 1}], 'pw': None, 'priv_key': R,
                                 'secrets': {'password': 'x', 'gui_pw_hash': R}})
        self.assertEqual(paths, ['a.0.ip', 'secrets', 'secrets.password'])

    def test_fields_fit_into_the_audit_value(self):
        paths = [f'area.list.{i}.password' for i in range(40)]
        text = secret_gate._fields(paths)
        self.assertLessEqual(len(text), secret_gate.FIELDS_MAX_CHARS)
        shown = text.split(',')
        self.assertEqual(int(shown[-1][1:]) + len(shown) - 1, 40)
        self.assertEqual(secret_gate._fields([]), '*')

    def test_audit_lost_never_raises(self):
        sec = mock.MagicMock()
        sec.audit.side_effect = RuntimeError('full')
        with mock.patch('core.security.get_security', lambda: sec):
            gate = secret_gate.Reveal(mock.Mock(account='MD1ADM', id='net1'), 'admin', 'x.y', {'area': 'db_cfg'})
            with self.assertLogs('PoPT', 'WARNING'):
                self.assertEqual(gate.out({'password': 'p'}), {'password': 'p'})

    def test_target_in_the_audit(self):
        sec = mock.MagicMock()
        with mock.patch('core.security.get_security', lambda: sec):
            secret_gate.Reveal(mock.Mock(account='MD1ADM', id='net1'), 'admin', 'cfg.get',
                               {'area': 'db_cfg', 'value': 'MDpw'}).out({'password': 'p'})
        self.assertEqual(sec.audit.call_args.kwargs['target'], 'area=db_cfg')
        self.assertNotIn('MDpw', str(sec.audit.call_args))


def _real_step_up_on():
    return _STEP_UP_ON()


_STEP_UP_ON = secret_gate.step_up_on


if __name__ == '__main__':
    unittest.main()
