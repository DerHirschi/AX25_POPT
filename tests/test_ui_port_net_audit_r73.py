"""
R73 (SECURITY KANN 2, KOORDINATION): every command of a network client goes into the security audit
('gui', 'net_command', call=account, ip=peer, role, command, args redacted); a refusal as 'net_command_refused'
(throttled per client, command and reason); a query writes no line; an audit error never stops the command.
Calls invented (MD<n>xxx), addresses RFC 5737.
"""
import unittest
from unittest import mock

from core.ui_port import commands
from core.ui_port.client import LocalClient, NetSession
from core.ui_port.clients import registry
from core.ui_port.commands import COMMANDS, CommandRefused, command
from core.ui_port.queries import QUERIES, query
from tests.test_ui_port_s2_facade import Conn, fake_core, tasker_round


class FakeSecurity:
    def __init__(self, fail=False):
        self.lines = []
        self.fail = fail

    def audit(self, service, action, call='', ip='', **detail):
        if self.fail:
            raise OSError('disk full')
        self.lines.append((service, action, call, ip, detail))


class Base(unittest.TestCase):
    def setUp(self):
        self.core = fake_core({3: Conn(3)})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.sec = FakeSecurity()
        p = mock.patch('core.security.get_security', lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)
        commands._REFUSED_AUDIT.reset()
        self.ran = []
        pc = mock.patch.dict(COMMANDS)
        pq = mock.patch.dict(QUERIES)
        pc.start(), pq.start()
        self.addCleanup(pc.stop)
        self.addCleanup(pq.stop)
        command('t.write', role='operator', local_only=False, args={'name': str, 'password': str})(
            lambda core, **a: self.ran.append(a))
        command('t.core', role='admin', local_only=True, args={'value': int})(
            lambda core, **a: self.ran.append(a))
        query('t.read', role='viewer', local_only=False)(lambda core: {'ok': True})

    def net(self, role, account='MD1ADM', peer='192.0.2.7'):
        session = NetSession(self.core, role, account)
        registry(self.core).get(session.client_id).peer = peer
        return session

    def run_jobs(self):
        tasker_round(self.core)


class TestWritten(Base):
    def test_net_admin_command_one_line(self):
        adm = self.net('admin')
        adm.call('t.core', value=5)
        adm.call('t.write', name='relay', password='geheim')
        self.run_jobs()
        self.assertEqual(len(self.ran), 2)
        self.assertEqual([line[:4] for line in self.sec.lines],
                         [('gui', 'net_command', 'MD1ADM', '192.0.2.7')] * 2)
        first, second = (line[4] for line in self.sec.lines)
        self.assertEqual((first['command'], first['role']), ('t.core', 'admin'))
        self.assertIn("'value': 5", first['args'])
        self.assertEqual(second['command'], 't.write')
        self.assertNotIn('geheim', second['args'])      # redacted like the S5 log
        self.assertIn('***', second['args'])

    def test_not_audited_args(self):
        with mock.patch.object(commands, 'ARGS_NOT_AUDITED', frozenset({'t.write'})):
            self.net('admin').call('t.write', name='relay', password='geheim')
        self.assertEqual(self.sec.lines[0][4]['args'], '{}')

    def test_chan_send_no_line_here(self):
        """ chan.send has its own summed line (net_chan.audit_send): never a line per QSO line, never the text """
        COMMANDS.pop('chan.send', None)                 # the real entry (the table is a patched copy)
        command('chan.send', role='operator', local_only=False, args={'ch_id': int, 'text': str})(
            lambda core, **a: self.ran.append(a))
        self.net('admin').call('chan.send', ch_id=1, text='geheimer QSO-Text')
        self.run_jobs()
        self.assertEqual(self.ran, [{'ch_id': 1, 'text': 'geheimer QSO-Text'}])
        self.assertEqual(self.sec.lines, [])
        self.assertIn('chan.send', commands.AUDIT_OWN_LINE)

    def test_query_writes_no_line(self):
        self.core.ui_tasker_thread = __import__('threading').current_thread()     # answered in this thread
        self.assertEqual(self.net('viewer').query('t.read'), {'ok': True})
        self.assertEqual(self.sec.lines, [])

    def test_local_client_writes_no_line(self):
        LocalClient(self.core).call('t.core', value=1)
        self.run_jobs()
        self.assertEqual(self.ran, [{'value': 1}])
        self.assertEqual(self.sec.lines, [])

    def test_long_args_cut(self):
        self.net('operator').call('t.write', name='x' * 2000, password='')
        self.assertLessEqual(len(self.sec.lines[0][4]['args']), commands.AUDIT_ARGS_MAX + 3)


class TestRefused(Base):
    def test_refusal_its_line(self):
        op = self.net('operator', account='MD2OPR', peer='198.51.100.4')
        with self.assertRaises(CommandRefused):
            op.call('t.core', value=1)                  # local_only below admin
        self.run_jobs()
        self.assertEqual(self.ran, [])
        self.assertEqual(len(self.sec.lines), 1)
        service, action, call, ip, detail = self.sec.lines[0]
        self.assertEqual((service, action, call, ip), ('gui', 'net_command_refused', 'MD2OPR', '198.51.100.4'))
        self.assertEqual(detail['command'], 't.core')
        self.assertIn('t.core', detail['reason'])
        self.assertNotIn('args', detail)

    def test_refusals_throttled(self):
        op = self.net('operator')
        for _ in range(20):
            with self.assertRaises(CommandRefused):
                op.call('t.core', value=1)
        self.assertEqual(len(self.sec.lines), 1)
        with self.assertRaises(CommandRefused):
            op.call('t.nothing')                        # another command: its own line
        self.assertEqual(len(self.sec.lines), 2)

    def test_unknown_client_id_only(self):
        with self.assertRaises(CommandRefused):
            commands.dispatch(self.core, 'net', 'admin', 't.core', {'value': 1}, client='forged')
        self.assertEqual(self.sec.lines[0][:4], ('gui', 'net_command_refused', '', ''))


class TestAuditFailure(Base):
    def test_audit_error_does_not_stop_the_command(self):
        self.sec.fail = True
        adm = self.net('admin')
        adm.call('t.core', value=7)
        with self.assertRaises(CommandRefused):        # the refusal stays a refusal
            self.net('operator').call('t.core', value=8)
        self.run_jobs()
        self.assertEqual(self.ran, [{'value': 7}])

    def test_hook_error_still_writes_the_security_line(self):
        commands.set_audit_hook(lambda *a: 1 / 0)
        self.addCleanup(commands.set_audit_hook, None)
        self.net('admin').call('t.core', value=2)
        self.run_jobs()
        self.assertEqual(self.ran, [{'value': 2}])
        self.assertEqual(len(self.sec.lines), 1)


if __name__ == '__main__':
    unittest.main()
