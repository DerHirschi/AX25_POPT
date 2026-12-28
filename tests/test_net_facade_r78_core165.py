"""
R78 (KOORDINATION>CORE-165, findings of doc/protokolle/fern_gui_net_commands.md §6):
F1 converse.user_store_* audit the remote account and its address; F2 chan.linkholder / chan.cli_remote take
uid / gen (P151), cli_remote on from the net only with the uid; F3 chan.connect and chan.disconnect_all refuse the
action limit with the REFUSAL_KEYS text and retry_s; F5 chan.send (and the other chan names of the net): the rights
before the lookup, characters the encoding does not hold refused; F6 a store refusal is JobFailed; F4 a net
admin's chan.connect is in the audit with account and address. Calls MD<n>xxx, addresses RFC 5737.
"""
import re
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import converse.converse_ui_port as CV
from core.ui_port import actions as A
from core.ui_port import commands as C
from core.ui_port import net_chan as N
from core.ui_port.jobs import JobFailed
import test_net_chan_prio108 as P

ACCOUNT, Base = P.ACCOUNT, P.Base


class FakeConv:
    def __init__(self, answer=(True, 'stored')):
        self.answer, self.calls = answer, []

    @staticmethod
    def console_call():
        return 'MD1NOD'

    def _call(self, fnc, *args, **kw):
        self.calls.append((fnc, args, kw))
        return self.answer

    def user_store_set(self, *args, **kw):
        return self._call('set', *args, **kw)

    def user_store_del(self, *args, **kw):
        return self._call('del', *args, **kw)

    def user_store_clear_net(self, *args, **kw):
        return self._call('clear', *args, **kw)


class TestConverseStoreWho(Base):
    """ F1 / F6 """
    def setUp(self):
        super().setUp()
        self.conv = FakeConv()
        self.core.get_loConverse = lambda: self.conv
        rec = self.core.ui_clients.get(self.admin)
        rec.peer = '192.0.2.44'

    def run_cmd(self, what, client, **args):
        return C.COMMANDS[what].fnc(self.core, client, **args)

    def test_declared_with_client(self):
        for name in ('converse.user_store_set', 'converse.user_store_del'):
            entry = C.COMMANDS[name]
            self.assertEqual((entry.role, entry.local_only, entry.with_client), ('admin', False, True), name)

    def test_net_admin_is_named_with_its_address(self):
        self.run_cmd('converse.user_store_set', self.admin, name='md2abc', host='', nick='Ali', pers=None)
        self.run_cmd('converse.user_store_del', self.admin, name='md2abc', host='', all_net=False)
        self.run_cmd('converse.user_store_del', self.admin, name='', host='', all_net=True)
        for fnc, _args, kw in self.conv.calls:
            self.assertEqual((kw['who'], kw['by']), ('MD4ADM', {'by': 'net', 'ip': '192.0.2.44'}), fnc)

    def test_local_window_keeps_the_console_call(self):
        local_admin = self.core.ui_clients.register('local', 'admin').id
        self.run_cmd('converse.user_store_set', local_admin, name='md2abc', host='', nick=None, pers='x')
        self.assertEqual((self.conv.calls[0][2]['who'], self.conv.calls[0][2]['by']), ('MD1NOD', None))

    def test_unknown_client_is_not_the_window(self):
        self.run_cmd('converse.user_store_set', 'gone', name='md2abc', host='', nick=None, pers='x')
        who, by = self.conv.calls[0][2]['who'], self.conv.calls[0][2]['by']
        self.assertEqual((who, by['by']), ('client:gone', 'unknown'))

    def test_refusal_is_job_failed(self):
        self.conv.answer = (False, 'no such entry')
        with self.assertRaisesRegex(JobFailed, '^no such entry$'):
            self.run_cmd('converse.user_store_del', self.admin, name='md9zzz', host='', all_net=False)
        self.conv.answer = (False, '')
        with self.assertRaisesRegex(JobFailed, 'refused'):
            self.run_cmd('converse.user_store_set', self.admin, name='md2abc', host='', nick='x', pers=None)

    def test_local_converse_puts_it_into_the_audit(self):
        from cli.LocalConverse import LocalConverse
        lc = LocalConverse.__new__(LocalConverse)
        lc._engine = SimpleNamespace(pers_set=lambda *a, **k: (True, 'stored'), name_of=lambda n: n.lower(),
                                     pers_delete=lambda *a: (True, 'deleted'),
                                     pers_store=SimpleNamespace(clear_net=lambda: 2))
        by = {'by': 'net', 'ip': '192.0.2.44'}
        lc.user_store_set('MD2ABC', '', nick='Ali', who='MD4ADM', by=by)
        lc.user_store_del('MD2ABC', '', who='MD4ADM', by=by)
        lc.user_store_clear_net(who='MD4ADM', by=by)
        for call in self.sec.audit.call_args_list:
            self.assertEqual((call.args[0], call.kwargs['call'], call.kwargs['ip'], call.kwargs['by']),
                             ('converse', 'MD4ADM', '192.0.2.44', 'net'))
        self.sec.audit.reset_mock()
        lc.user_store_set('MD2ABC', '', nick='Ali', who='MD1NOD')      # the window: as before, no address
        self.assertNotIn('ip', self.sec.audit.call_args.kwargs)


class TestConnBound(Base):
    """ F2: linkholder and cli_remote only on the connection the user acted on """
    def setUp(self):
        super().setUp()
        self.local_admin = self.core.ui_clients.register('local', 'admin').id

    def test_another_connection_is_not_touched(self):
        for client in (self.op, self.admin):
            with self.subTest(client):
                with self.assertRaisesRegex(JobFailed, C.CONN_CHANGED):
                    A._chan_linkholder(self.core, client, ch_id=1, on=True, interval_min=20, text=None, uid='old')
                with self.assertRaisesRegex(JobFailed, C.CONN_CHANGED):
                    A._chan_cli_remote(self.core, client, ch_id=1, on=False, uid='old')
        self.assertEqual((self.conns[1].link_holder_on, self.conns[1].cli_remote), (False, False))
        A._chan_linkholder(self.core, self.op, ch_id=1, on=True, interval_min=20, text=None, uid='u1')
        self.assertTrue(self.conns[1].link_holder_on)

    def test_cli_remote_on_from_the_net_needs_the_uid(self):
        with self.assertRaisesRegex(JobFailed, re.escape(A.CLI_REMOTE_NEEDS_UID)):
            A._chan_cli_remote(self.core, self.admin, ch_id=3, on=True)
        self.assertFalse(self.conns[3].cli_remote)
        A._chan_cli_remote(self.core, self.admin, ch_id=3, on=True, uid='u3')
        self.assertTrue(self.conns[3].cli_remote)
        A._chan_cli_remote(self.core, self.admin, ch_id=3, on=False)       # off needs none
        self.assertFalse(self.conns[3].cli_remote)
        A._chan_cli_remote(self.core, self.local_admin, ch_id=3, on=True)  # the window: as before
        self.assertTrue(self.conns[3].cli_remote)

    def test_declared_and_bound_in_the_gui(self):
        for name in ('chan.linkholder', 'chan.cli_remote'):
            self.assertEqual(C.COMMANDS[name].args.get('uid'), (str, ''), name)
            self.assertEqual(C.COMMANDS[name].args.get('gen'), (int, 0), name)
        from gui.guiMain.chan_refusal import CONN_BOUND
        self.assertTrue({'chan.send', 'chan.disconnect', 'chan.linkholder', 'chan.cli_remote'} <= set(CONN_BOUND))


class TestNoChannelOracle(Base):
    """ F5: from the net below admin an empty and a foreign channel answer the same """
    def test_empty_and_foreign_alike(self):
        self.conns.pop(4)
        answers = []
        for ch in (3, 4):           # 3 foreign, 4 empty
            with self.assertRaises(JobFailed) as ex:
                A._chan_send(self.core, self.op, ch_id=ch, text='hi', encoding='', use_prp=True)
            answers.append(str(ex.exception))
        self.assertEqual(answers, [f'chan.send: {C.WRITE_DENIED}'] * 2)
        with self.assertRaisesRegex(JobFailed, C.WRITE_DENIED):     # never CONN_CHANGED on a foreign channel
            A._chan_send(self.core, self.op, ch_id=3, text='hi', encoding='', use_prp=True, uid='x')
        for name, call in (('chan.disconnect', lambda: A._chan_disconnect(self.core, self.op, ch_id=4)),
                           ('chan.linkholder', lambda: A._chan_linkholder(self.core, self.op, ch_id=4, on=False,
                                                                          interval_min=0, text=None)),
                           ('chan.cli_remote', lambda: A._chan_cli_remote(self.core, self.op, ch_id=4, on=False)),
                           ('chan.set_rnr', lambda: C._chan_set_rnr(self.core, self.op, ch_id=4, on=True))):
            with self.subTest(name), self.assertRaisesRegex(JobFailed, f'^{re.escape(name)}: {C.WRITE_DENIED}$'):
                call()
        self.assertTrue(any(c.kwargs.get('reason') == 'no connection' for c in self.sec.audit.call_args_list))

    def test_admin_and_local_keep_the_lookup(self):
        self.conns.pop(4)
        for client in (self.admin, self.local):
            with self.subTest(client), self.assertRaises(LookupError):
                A._chan_send(self.core, client, ch_id=4, text='hi', encoding='', use_prp=True)

    def test_own_channel_still_sends(self):
        A._chan_send(self.core, self.op, ch_id=1, text='hi\n', encoding='', use_prp=True, uid='u1')
        self.assertEqual(self.conns[1].sent, [b'hi\r'])


class TestEncoding(Base):
    """ F5: characters the encoding does not hold are refused, nothing is dropped without a word """
    def test_refused_with_their_names(self):
        with self.assertRaises(JobFailed) as ex:
            A._chan_send(self.core, self.admin, ch_id=3, text='a€b€☃', encoding='ascii', use_prp=True)
        self.assertIn(A.NOT_ENCODABLE, str(ex.exception))
        self.assertIn('U+20AC U+2603', str(ex.exception))          # each once
        self.assertEqual(self.conns[3].sent, [])
        A._chan_send(self.core, self.admin, ch_id=3, text='ä', encoding='cp437', use_prp=True)
        self.assertEqual(self.conns[3].sent, [b'\x84'])

    def test_no_bytes_of_the_limit_taken(self):
        with self.assertRaises(JobFailed):
            A._chan_send(self.core, self.op, ch_id=1, text='€' * 10, encoding='ascii', use_prp=True)
        self.assertEqual(N.retry_s(f'account:{ACCOUNT}', None, N.NET_SEND_BURST), 0)


class TestLimitText(Base):
    """ F3: the action limit of chan.connect and chan.disconnect_all as the other chan commands """
    def setUp(self):
        super().setUp()             # as test_net_chan_prio108.TestConnect (not inherited: its tests ran twice)
        p = mock.patch('core.ui_port.net_admin.remote_system_on', return_value=True)
        p.start()
        self.addCleanup(p.stop)
        from cfg.popt_config import POPT_CFG
        p = mock.patch.object(POPT_CFG, 'get_stat_CFG_fm_call',
                              side_effect=lambda call: {'stat_parm_cli': 'NO-CLI'} if call == 'MD2OPS-8' else {})
        p.start()
        self.addCleanup(p.stop)
        self.built = []

        def new_outgoing_connection(**kw):
            conn = P.Conn(f'n{len(self.built)}', my_call=kw['own_call'])
            self.built.append((kw, conn))
            self.conns[kw['channel']] = conn
            return conn, ''
        self.core.connection_manager.new_outgoing_connection = new_outgoing_connection
        self.core.get_MH = SimpleNamespace(get_AXIP_fm_DB_MH=lambda call: ('10.0.0.7', 10093))

    def connect(self):
        from core.ui_port.conn_port import _chan_connect
        return _chan_connect(self.core, self.op, ch_id=5, dest_call='MD5ABC', own_call='MD2OPS-8', via=[],
                             port_id=0, axip_host='', axip_port=0, local=False)

    def use_up(self, key):
        while N.take_action(key):
            pass

    def test_connect(self):
        self.use_up(f'account:{ACCOUNT}')
        with self.assertRaises(JobFailed) as ex:
            self.connect()
        text = str(ex.exception)
        self.assertTrue(text.startswith(f'chan.connect: {C.SEND_LIMIT_DENIED}'), text)
        self.assertEqual(C.refusal_key(text), 'rcon_chan_send_limit')
        self.assertGreater(C.retry_s_of(text), 0)
        self.assertEqual(self.built, [])

    def test_disconnect_all(self):
        self.use_up(f'account:{ACCOUNT}')
        with self.assertRaises(JobFailed) as ex:
            A._chan_disconnect_all(self.core, self.op)
        self.assertEqual(C.refusal_key(str(ex.exception)), 'rcon_chan_send_limit')
        self.assertGreater(C.retry_s_of(str(ex.exception)), 0)


class TestAdminConnectAudited(Base):
    """ F4 (no change): a net admin builds connections without the rules below admin (N172); the audit line of
    the command names its account, its address and what it built """
    def test_net_command_line(self):
        rec = self.core.ui_clients.get(self.admin)
        rec.peer = '198.51.100.7'
        self.assertNotIn('chan.connect', C.AUDIT_OWN_LINE)
        args = {'ch_id': 5, 'dest_call': 'MD5ABC', 'own_call': 'MD3OTH', 'via': [], 'port_id': 0,
                'axip_host': '203.0.113.9', 'axip_port': 10093, 'local': False}
        with mock.patch.object(C, '_SAME_AUDIT', C._SameRuns()):
            C._audit_net(rec.id, 'admin', 'chan.connect', args, rec=rec)
        call = self.sec.audit.call_args
        self.assertEqual((call.args, call.kwargs['call'], call.kwargs['ip'], call.kwargs['command']),
                         (('gui', 'net_command'), 'MD4ADM', '198.51.100.7', 'chan.connect'))
        for part in ('MD3OTH', 'MD5ABC', "'axip_host': '***'"):     # the AXIP address redacted (AUDIT_REDACT)
            self.assertIn(part, call.kwargs['args'])
        self.assertNotIn('203.0.113.9', call.kwargs['args'])


if __name__ == '__main__':
    unittest.main()
