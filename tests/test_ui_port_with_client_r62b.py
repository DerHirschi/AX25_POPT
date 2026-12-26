"""R62b (DEV-TNC, KOORDINATION>TNC-32): opt-in with_client=True for ui_port handlers. Such a handler gets the id of
the calling client as keyword 'client' - from the dispatcher (the id the core issued), never from the arguments;
handlers without the opt-in are called as before. A session token bound to that id is refused to another client.
"""
import threading
import unittest
from unittest import mock

from core.ui_port.client import LocalClient
from core.ui_port.clients import registry
from core.ui_port.commands import COMMANDS, CommandRefused, command, dispatch
from core.ui_port.queries import QUERIES, QueryRefused, query, run_query
from tests.test_ui_port_s2_facade import fake_core


class TestWithClient(unittest.TestCase):
    def setUp(self):
        for table in (COMMANDS, QUERIES):
            patcher = mock.patch.dict(table)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.core = fake_core()
        self.core.ui_tasker_thread = threading.current_thread()      # queries run inline (as in the tasker)
        self.ran = []
        self.owner = {}                                              # token -> client id (as a facade keeps it)
        command('t.old', role='viewer', local_only=False, args={'n': int})(lambda core, n: self.ran.append(('old', n)))
        query('t.old_q', role='viewer', local_only=False, args={'n': int})(lambda core, n: ('old', n))

        def _open(core, client, token):
            self.owner[token] = client
            self.ran.append(('open', client, token))
        command('t.open', role='viewer', local_only=False, args={'token': str}, with_client=True)(_open)

        def _read(core, client, token):
            if self.owner.get(token) != client:
                return {'refused': 'not your session'}               # a reason, no exception
            return {'client': client}
        query('t.read', role='viewer', local_only=False, args={'token': str}, with_client=True)(_read)

    def test_old_handlers_unchanged(self):
        client = LocalClient(self.core, role='viewer')
        client.call('t.old', n=3)
        self.core.ui_jobs.run_fast()
        self.assertEqual(self.ran, [('old', 3)])
        self.assertEqual(client.query('t.old_q', n=4), ['old', 4])
        self.assertFalse(COMMANDS['t.old'].with_client)

    def test_handler_gets_issued_id(self):
        client = LocalClient(self.core, role='viewer')
        self.assertTrue(client.client_id.startswith('local'))       # the fixed local id the core issued
        client.call('t.open', token='abc')
        self.core.ui_jobs.run_fast()
        self.assertEqual(self.ran, [('open', client.client_id, 'abc')])
        self.assertEqual(client.query('t.read', token='abc'), {'client': client.client_id})

    def test_client_argument_refused(self):
        client = LocalClient(self.core, role='viewer')
        with self.assertRaises(CommandRefused):
            client.call('t.open', token='abc', client='local99')
        with self.assertRaises(QueryRefused):
            client.query('t.read', token='abc', client=client.client_id)
        self.core.ui_jobs.run_fast()
        self.assertEqual(self.ran, [])
        with self.assertRaises(ValueError):                         # nor can a handler declare it
            command('t.bad', args={'client': str}, with_client=True)(lambda core, client: None)
        with self.assertRaises(ValueError):
            query('t.bad_q', args={'client': str}, with_client=True)(lambda core, client: None)

    def test_other_client_same_token_refused(self):
        first, second = LocalClient(self.core, role='viewer'), LocalClient(self.core, role='viewer')
        first.call('t.open', token='abc')
        self.core.ui_jobs.run_fast()
        self.assertNotEqual(first.client_id, second.client_id)
        self.assertEqual(second.query('t.read', token='abc'), {'refused': 'not your session'})
        net = registry(self.core).register('net', 'viewer').id
        self.assertEqual(run_query(self.core, 'net', 'viewer', 't.read', {'token': 'abc'}, client=net),
                         {'refused': 'not your session'})
        self.assertEqual(first.query('t.read', token='abc'), {'client': first.client_id})

    def test_snapshot_with_client_refused(self):
        # R62b KANN 1 (SECURITY>KOORDINATION-306): a snapshot is one value for all clients
        from core.ui_port.queries import _register
        with self.assertRaises(ValueError):
            _register('t.snap', lambda core, client: None, 'snapshot', 'viewer', None, with_client=True)
        self.assertNotIn('t.snap', QUERIES)

    def test_net_command_gets_its_id(self):
        net = registry(self.core).register('net', 'viewer').id
        dispatch(self.core, 'net', 'viewer', 't.open', {'token': 'n1'}, client=net)
        self.core.ui_jobs.run_fast()
        self.assertEqual(self.ran, [('open', net, 'n1')])


if __name__ == '__main__':
    unittest.main()
