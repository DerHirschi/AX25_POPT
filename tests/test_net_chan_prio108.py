"""
PRIO 108 (N196, DEV-Core/berichte/SKIZZE_PRIO108_OPERATOR_QSO.md, SECURITY>CORE-106): a remote operator works QSOs
on its own connections only - core/ui_port/net_chan.py. The rule (allow-list, fail closed, checked at every access),
the query qso (only the entries of the connection there now), the bus events with a channel (sysmsg, qso_new, ...),
the limits per account and the commands that follow it (send, disconnect_all, cli_remote, linkholder).
Calls MD<n>xxx, port 0.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from core.ui_port import actions as A
from core.ui_port import commands as C
from core.ui_port import net_chan as N
from core.ui_port.clients import ClientRegistry
from core.ui_port.events import KINDS, UiEvents
from core.ui_port.jobs import JobFailed
from core.ui_port.roles import KIND_ROLE
from tests.log_assert import assert_no_logs

ACCOUNT = 'MD2OPS'


class Conn:
    """ the attributes net_chan reads of an ax25Connection """
    def __init__(self, uid='u', incoming=False, own=False, my_call=ACCOUNT, to_call='MD5ABC'):
        self.uid, self.is_incoming_conn = uid, incoming
        if own:
            self.built_by_client = f'account:{ACCOUNT}'
        self.my_call_str, self.to_call_str, self.port_id = my_call, to_call, 0
        self.cli_type = 'USER'
        self.cli = SimpleNamespace(sysop_priv=False, _sys_login=None, _BaycomAuth_srv=None, cli_name='USER')
        self.is_link, self.l3_link, self.LINK_Connection, self.bbs_connection = False, None, None, None
        self.pipe = self.app_bind = self.ft_obj = None
        self.tx_buf_rawData, self.tx_buf_2send = SimpleNamespace(length=0), []
        self.sent, self.disco, self.cli_remote = [], 0, False
        self.user_db_ent, self.encoding = None, 'CP437'
        self.link_holder_interval, self.link_holder_on = 0, False

    def send_data(self, data, use_prp=True):
        self.sent.append(data)

    def conn_disco(self):
        self.disco += 1

    parm_PacLen = 128

    def calc_irtt(self):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        self.conns = {
            1: Conn('u1', own=True),                              # built by the account
            2: Conn('u2', incoming=True),                         # a station called the account call
            3: Conn('u3'),                                        # built by admin / the CLI
            4: Conn('u4', incoming=True, my_call='MD3OTH'),       # incoming to another own station
        }
        self.calls = ['MD2OPS', 'MD3OTH', 'MD2OPS-8']             # the stations of port 0
        self.core = SimpleNamespace(get_all_connections=lambda: self.conns, ui_clients=ClientRegistry(),
                                    api=SimpleNamespace(get_stat_calls_fm_port=lambda port_id: list(self.calls)),
                                    connection_manager=SimpleNamespace(disco_all_Conn=mock.Mock()), ui_events=None)
        reg = self.core.ui_clients
        self.rec = reg.register('net', 'operator', ACCOUNT)
        self.op = self.rec.id
        self.other = reg.register('net', 'operator', 'MD4OTH').id
        self.admin = reg.register('net', 'admin', 'MD4ADM').id
        self.local = reg.register('local', 'operator').id
        self.level = 'basic'
        p = mock.patch.object(N, '_peer_level', side_effect=lambda conn: self.level)
        p.start()
        self.addCleanup(p.stop)
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)
        N.reset_for_tests()
        self.addCleanup(N.reset_for_tests)
        C._WRITE_THROTTLE._last.clear()
        C._WRITE_THROTTLE_AUDIT._last.clear()

    def why(self, ch, rec=None):
        return N.net_chan_refusal(self.core, rec or self.rec, self.conns.get(ch), ch)


class TestCalls(unittest.TestCase):
    def test_one_normalizer(self):
        for raw, base, exact in (('md2ops', 'MD2OPS', 'MD2OPS'), (' MD2OPS-7 ', 'MD2OPS', 'MD2OPS-7'),
                                 ('MD2OPS-0', 'MD2OPS', 'MD2OPS'), ('MD2OPS-16', '', ''), ('MD2OPS-x', '', ''),
                                 ('', '', ''), (None, '', ''), ('MD2OPSXX', '', ''), ('MD 2', '', '')):
            with self.subTest(raw):
                self.assertEqual((N.base_call(raw), N.exact_call(raw)), (base, exact))

    def test_user_cli_types_against_the_constants(self):
        """ every station type of cfg.constant is sorted on purpose: only USER and NO-CLI carry a user's QSO """
        from cfg import constant
        types = {v for k, v in vars(constant).items() if k.startswith('CLI_TYP_') and isinstance(v, str)}
        self.assertEqual(N.USER_CLI_TYPES, {constant.CLI_TYP_SYSOP, constant.CLI_TYP_NO_CLI})
        self.assertEqual(types - N.USER_CLI_TYPES, {constant.CLI_TYP_NODE, constant.CLI_TYP_DIGI, constant.CLI_TYP_PIPE,
                                                    constant.CLI_TYP_BOX, constant.CLI_TYP_CONVERSE,
                                                    constant.CLI_TYP_MCAST, constant.CLI_TYP_TASK_FWD,
                                                    constant.CLI_TYP_TNC} | ({constant.CLI_TYP_CONV_LINK}
                                                                            if hasattr(constant, 'CLI_TYP_CONV_LINK')
                                                                            else set()))

    def test_limits_as_decided(self):
        self.assertEqual((N.NET_SEND_BYTES_S, N.NET_SEND_BURST, N.NET_ACTIONS_PER_MIN, N.NET_MAX_CONNS),
                         (256, 2048, 30, 3))


class TestRule(Base):
    def test_free(self):
        self.assertEqual(self.why(1), '')
        self.assertEqual(self.why(2), '')
        self.conns[2].my_call_str = 'MD2OPS-8'                    # another SSID of the account, a station too
        self.assertEqual(self.why(2), '')

    def test_closed(self):
        self.assertEqual(self.why(3), 'not your connection')
        self.assertEqual(self.why(4), 'incoming to another station')
        other = self.core.ui_clients.get(self.other)
        self.assertEqual((self.why(1, other), self.why(2, other)), ('not your connection',
                                                                    'incoming to another station'))
        self.assertEqual(self.why(9), 'no connection')

    def test_incoming_only_to_an_exact_station_of_the_port(self):
        """ SOLL 3 b: a my_call with the account's base that is no station of this port is not enough """
        self.conns[2].my_call_str = 'MD2OPS-3'
        self.assertEqual(self.why(2), 'incoming to another station')
        self.calls = ['MD3OTH']
        self.conns[2].my_call_str = 'MD2OPS'
        self.assertEqual(self.why(2), 'incoming to another station')

    def test_always_closed(self):
        from cfg.constant import SERVICE_CH_START
        cases = (('is_link', True, 'node link'), ('l3_link', object(), 'node link'),
                 ('LINK_Connection', object(), 'linked connection'), ('bbs_connection', object(), 'forward'),
                 ('cli_type', 'Task: FWD', 'forward'), ('pipe', object(), 'pipe'), ('app_bind', object(), 'pipe'),
                 ('ft_obj', object(), 'file transfer'), ('cli_type', 'NODE', 'station type'),
                 ('cli_type', 'BOX', 'station type'), ('cli_type', 'CONV', 'station type'),
                 ('cli_type', 'DIGI', 'station type'), ('cli_type', 'MCAST', 'station type'),
                 ('cli_type', 'TNC', 'station type'), ('cli_type', 'PIPE', 'station type'))
        for ch in (1, 2):
            for attr, value, why in cases:
                with self.subTest(ch=ch, attr=attr, value=value):
                    conn = self.conns[ch]
                    old = getattr(conn, attr)
                    setattr(conn, attr, value)
                    try:
                        self.assertEqual(self.why(ch), why)
                    finally:
                        setattr(conn, attr, old)
        self.conns[SERVICE_CH_START] = Conn('s', own=True)
        self.assertEqual(self.why(SERVICE_CH_START), 'service channel')
        self.assertEqual(N.net_chan_refusal(self.core, self.rec, self.conns[1], 0), 'service channel')
        self.assertEqual(N.net_chan_refusal(self.core, self.rec, self.conns[1], '1'), 'service channel')

    def test_sysop_locks(self):
        for attr, value, why in (('sysop_priv', True, 'sysop login'), ('_sys_login', object(), 'sysop login running'),
                                 ('_BaycomAuth_srv', SimpleNamespace(is_auth=True), 'remote sysop login')):
            with self.subTest(attr):
                old = getattr(self.conns[2].cli, attr)
                setattr(self.conns[2].cli, attr, value)
                try:
                    self.assertEqual(self.why(2), why)
                finally:
                    setattr(self.conns[2].cli, attr, old)

    def test_prp_session_closed(self):
        prp = SimpleNamespace(is_handshake=False, is_handshake_pending=False)
        with mock.patch('prp.prp_station_view.link_prp', return_value=prp):
            self.assertEqual(self.why(1), '')
            prp.is_handshake_pending = True
            self.assertEqual(self.why(1), 'prp')
            prp.is_handshake_pending, prp.is_handshake = False, True
            self.assertEqual(self.why(1), 'prp')

    def test_node_sessions_closed(self):
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        from ax25.ax25_netrom.local_link import LocalLinkSession
        for cls in (NetRomL4Session, LocalLinkSession):
            with self.subTest(cls.__name__):
                conn = cls.__new__(cls)
                conn.__dict__.update(vars(Conn('l', own=True)))
                self.assertEqual(N.net_chan_refusal(self.core, self.rec, conn, 1), 'node session')

    def test_peer_rights(self):
        """ SOLL 5: a peer with rights above a plain user (its CLI shows privileged output): closed """
        for level, why in (('basic', ''), ('guest', ''), ('minimal', ''), ('telnet_guest', ''),
                           ('extended', 'peer rights'), ('admin', 'peer rights'), ('custom', 'peer rights'),
                           ('my_own_level', 'peer rights'), ('', 'peer rights')):
            with self.subTest(level):
                self.level = level
                self.assertEqual(self.why(2), why)

    def test_dynamic_in_the_session(self):
        """ SOLL 4: checked at every access - the user goes into CONV (conn.cli changes, cli_type stays), logs in as
        sysop, a pipe comes; free again once it is over """
        self.assertEqual(self.why(2), '')
        self.conns[2].cli.cli_name = 'CONV'
        self.assertEqual(self.why(2), 'station type')
        self.conns[2].cli.cli_name = 'USER'
        self.conns[2].cli._sys_login = object()
        self.assertEqual(self.why(2), 'sysop login running')
        self.conns[2].cli._sys_login = None
        self.assertEqual(self.why(2), '')

    def test_no_account_fail_closed(self):
        for rec in (None, SimpleNamespace(account='', origin='net', role='operator'),
                    SimpleNamespace(account='not a call', origin='net', role='operator')):
            with self.subTest(rec):
                self.assertEqual(N.net_chan_refusal(self.core, rec, self.conns[1], 1), 'no account')

    def test_error_fail_closed(self):
        self.core.api = SimpleNamespace()                         # the station list cannot be read
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(self.why(2), 'check failed')
        self.assertEqual(self.why(1), '')                         # the own build needs no station list

    def test_readable(self):
        self.assertTrue(N.readable(self.core, self.op, 1))
        self.assertFalse(N.readable(self.core, self.op, 3))
        self.assertFalse(N.readable(self.core, 'net999', 1))     # unknown client
        self.assertTrue(N.readable(self.core, self.admin, 3))
        self.assertTrue(N.readable(self.core, self.local, 3))    # local: the window's own rule (write_refusal)


class TestPeerLevel(unittest.TestCase):
    def test_from_the_user_db(self):
        from UserDB import rights_manager as rm
        conn = SimpleNamespace(to_call_str='MD5ABC-2', cli=SimpleNamespace(conn_call_unproven=lambda: False))
        entries = {}
        db = SimpleNamespace(get_entry=lambda call, add_new=False: entries.get(call))
        with mock.patch.object(rm, '_default_db', return_value=db), \
                mock.patch.object(rm, 'inherited_rights', return_value=('basic', None)):
            self.assertEqual(N._peer_level(conn), 'basic')
            entries['MD5ABC-2'] = SimpleNamespace(rights='extended')
            self.assertEqual(N._peer_level(conn), 'extended')
            entries['MD5ABC-2'] = SimpleNamespace(rights={'no_login': ['all']})
            self.assertEqual(N._peer_level(conn), 'custom')
        conn.fixed_rights_level = 'telnet_guest'
        self.assertEqual(N._peer_level(conn), 'telnet_guest')
        conn = SimpleNamespace(to_call_str='', cli=None)
        self.assertEqual(N._peer_level(conn), '')


class TestCommands(Base):
    def send(self, client, ch, text='hi'):
        A._chan_send(self.core, client, ch_id=ch, text=text, encoding='', use_prp=False)

    def test_send_own_and_incoming(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.send(self.op, 1)
            self.send(self.op, 2)
        self.assertEqual((self.conns[1].sent, self.conns[2].sent), ([b'hi'], [b'hi']))
        for ch in (3, 4):
            with self.subTest(ch=ch), self.assertRaises(JobFailed) as ex, self.assertLogs('PoPT'):
                C._WRITE_THROTTLE._last.clear()
                self.send(self.op, ch)
            self.assertIn(C.WRITE_DENIED, str(ex.exception))
        self.send(self.admin, 3)                                  # admin: as before
        self.assertEqual(self.conns[3].sent, [b'hi'])

    def test_byte_limit(self):
        clock = [0.0]
        with mock.patch.object(N.SEND_BUCKET, '_clock', lambda: clock[0]):
            self.send(self.op, 1, 'x' * N.NET_SEND_BURST)        # the burst at once
            with self.assertRaises(JobFailed) as ex, self.assertLogs('PoPT', 'WARNING'):
                self.send(self.op, 1, 'y' * 10)
            self.assertIn(C.SEND_LIMIT_DENIED, str(ex.exception))
            self.assertEqual(C.refusal_key(str(ex.exception)), 'rcon_chan_send_limit')
            clock[0] = 1.0                                       # one second: NET_SEND_BYTES_S again
            self.send(self.op, 1, 'z' * N.NET_SEND_BYTES_S)
        self.assertEqual(len(self.conns[1].sent), 2)

    def test_byte_limit_per_account(self):
        other = Conn('o', own=False, incoming=True, my_call='MD4OTH')
        self.conns[5] = other
        self.calls.append('MD4OTH')
        with mock.patch.object(N.SEND_BUCKET, '_clock', lambda: 0.0):
            self.send(self.op, 1, 'x' * N.NET_SEND_BURST)
            self.send(self.other, 5, 'x' * N.NET_SEND_BURST)     # its own bucket
        self.assertEqual(len(other.sent), 1)

    def test_send_buffer_cap(self):
        """ SOLL 8: what waits to go out on the connection stays below NET_TX_PENDING_MAX """
        self.conns[1].tx_buf_rawData = SimpleNamespace(length=N.NET_TX_PENDING_MAX - 1)
        with self.assertRaises(JobFailed), self.assertLogs('PoPT', 'WARNING'):
            self.send(self.op, 1, 'ab')
        self.conns[1].tx_buf_rawData = SimpleNamespace(length=0)
        self.conns[1].tx_buf_2send = [SimpleNamespace(payload=b'x' * N.NET_TX_PENDING_MAX)]
        with self.assertRaises(JobFailed), self.assertLogs('PoPT', 'WARNING'):
            self.send(self.op, 1, 'a')
        self.conns[1].tx_buf_2send = []
        del self.conns[1].tx_buf_rawData                          # unknown: closed
        with self.assertRaises(JobFailed), self.assertLogs('PoPT', 'WARNING'):
            self.send(self.op, 1, 'a')

    def test_action_limit(self):
        clock = [0.0]
        with mock.patch.object(N.ACTION_BUCKET, '_clock', lambda: clock[0]):
            for _ in range(N.NET_ACTIONS_PER_MIN):
                A._chan_linkholder(self.core, self.op, ch_id=1, on=False, interval_min=0, text=None)
            with self.assertRaises(JobFailed), self.assertLogs('PoPT', 'WARNING'):
                A._chan_disconnect(self.core, self.op, ch_id=1)
            clock[0] = 60.0 / N.NET_ACTIONS_PER_MIN
            A._chan_disconnect(self.core, self.op, ch_id=1)
        self.assertEqual(self.conns[1].disco, 1)
        for _ in range(N.NET_ACTIONS_PER_MIN + 5):                # admin and local: no limit
            A._chan_linkholder(self.core, self.admin, ch_id=1, on=False, interval_min=0, text=None)

    def test_setters_stay_local(self):
        """ KOORDINATION 27.12.: the link setters and conn.comp_set stay closed from the net for operator """
        from core.ui_port.commands import COMMANDS
        import core.ui_port.comp_port  # noqa: F401  registers conn.comp_set
        for name in ('chan.set_t2', 'chan.set_paclen', 'chan.set_maxframe', 'chan.set_courtesy', 'conn.comp_set'):
            self.assertTrue(COMMANDS[name].local_only, name)

    def test_audit_length_never_the_text(self):
        self.send(self.op, 1, 'geheim-text')
        self.send(self.op, 1, 'mehr')                             # within AUDIT_SEND_EVERY_S: summed, no line
        lines = [c for c in self.sec.audit.call_args_list if c.args[:2] == ('gui', 'chan_send')]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].kwargs, {'call': ACCOUNT, 'ip': '', 'channel': 1, 'length': 11})
        self.assertNotIn('geheim', repr(self.sec.audit.call_args_list))
        N.audit_send(self.core, self.op, 1, 3, clock=lambda: float('inf'))     # a minute later
        self.assertEqual(self.sec.audit.call_args_list[-1].kwargs['length'], 4 + 3)
        self.sec.audit.reset_mock()
        self.send(self.admin, 1)                                  # admin: no extra line
        self.assertEqual(self.sec.audit.call_args_list, [])

    def test_no_qso_text_in_the_net_audit(self):
        """ SECURITY>CORE-106: the audit of a network chan.send (S5 hook, also the security audit line of R73)
        carries no text """
        self.assertEqual(C._audit_args('chan.send', {'ch_id': 1, 'text': 'geheim-text', 'encoding': ''}),
                         {'ch_id': 1, 'text': '***', 'encoding': ''})

    def test_disconnect_all_only_own(self):
        A._chan_disconnect_all(self.core, self.op)
        self.assertEqual({ch: c.disco for ch, c in self.conns.items()}, {1: 1, 2: 1, 3: 0, 4: 0})
        self.core.connection_manager.disco_all_Conn.assert_not_called()

    def test_cli_remote_only_off_from_the_net(self):
        """ SOLL 6: switching on opens our CLI to the other station - admin only from the net """
        A._chan_cli_remote(self.core, self.op, ch_id=1, on=False)
        with self.assertRaises(JobFailed) as ex:
            A._chan_cli_remote(self.core, self.op, ch_id=1, on=True)
        self.assertIn(C.WRITE_DENIED, str(ex.exception))
        self.assertFalse(self.conns[1].cli_remote)
        self.conns[1].cli_remote = True
        A._chan_cli_remote(self.core, self.op, ch_id=1, on=True)       # unchanged: fine
        A._chan_cli_remote(self.core, self.admin, ch_id=2, on=True, uid='u2')     # R78 F2: on from the net with uid
        self.assertTrue(self.conns[2].cli_remote)

    def test_linkholder_min_interval(self):
        A._chan_linkholder(self.core, self.op, ch_id=1, on=True, interval_min=1, text='MD2OPS')
        self.assertEqual(self.conns[1].link_holder_interval, N.NET_LINKHOLDER_MIN_MIN)
        A._chan_linkholder(self.core, self.op, ch_id=1, on=True, interval_min=30, text=None)
        self.assertEqual(self.conns[1].link_holder_interval, 30)
        A._chan_linkholder(self.core, self.admin, ch_id=2, on=True, interval_min=1, text=None)
        self.assertEqual(self.conns[2].link_holder_interval, 1)


class TestQsoQuery(unittest.TestCase):
    """ the real way: NetSession -> query qso; only the entries of the own connection there now """
    def setUp(self):
        from core.ui_port.client import LocalClient, NetSession
        from core.ui_port import streams as S
        from tests.test_ui_port_s2_facade import fake_core
        self.own, self.foreign = Conn('uid-own', own=True), Conn('uid-3')
        self.core = fake_core({1: self.own, 3: self.foreign})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.api = SimpleNamespace(get_stat_calls_fm_port=lambda port_id: [ACCOUNT])
        p = mock.patch.object(N, '_peer_level', return_value='basic')
        p.start()
        self.addCleanup(p.stop)
        self.op = NetSession(self.core, 'operator', ACCOUNT)
        self.local = LocalClient(self.core)
        st = S.streams(self.core)
        st.qso_on = True
        st.qso_ring(1).extend([{'dir': 'RX', 'uid': 'uid-before', 'time': 1.0, 'raw': '6f6c64'},
                               {'dir': 'RX', 'uid': 'uid-own', 'time': 2.0, 'raw': '6869'}])
        st.qso_ring(3).extend([{'dir': 'RX', 'uid': 'uid-3', 'time': 2.0, 'raw': '6869'}])

    def test_own_channel_own_entries(self):
        got = self.op.query('qso', ch_id=1)
        self.assertEqual([e['uid'] for e in got['entries']], ['uid-own'])
        self.assertEqual(got['dropped'], 0)
        self.assertEqual(len(self.local.query('qso', ch_id=1)['entries']), 2)     # the local window: all

    def test_foreign_and_missing_refused(self):
        from core.ui_port.jobs import JobFailed as JF
        for ch in (3, 7, 0):
            with self.subTest(ch=ch), self.assertRaisesRegex(JF, N.NOT_READABLE):
                self.op.query('qso', ch_id=ch)

    def test_after_the_connection_changed(self):
        """ a new connection on the same channel (another uid, not the account's): nothing, also nothing old """
        from core.ui_port.jobs import JobFailed as JF
        self.core.conns[1] = Conn('uid-next')
        with self.assertRaisesRegex(JF, N.NOT_READABLE):
            self.op.query('qso', ch_id=1)


class TestGuiNeeds(Base):
    """ GUI>CORE-27 G1-G3 (SECURITY>CORE-110) """

    def test_mine(self):
        """ G1: own and incoming-to-the-account only; a sysop login on the own channel takes it away; unknown: [] """
        self.assertEqual(N.mine(self.core, self.op), [1, 2])
        self.assertEqual(N.mine(self.core, self.other), [])
        self.assertEqual(N.mine(self.core, self.admin), [1, 2, 3, 4])
        self.assertEqual(N.mine(self.core, self.local), [1, 2, 3, 4])
        self.conns[1].cli.sysop_priv = True
        self.assertEqual(N.mine(self.core, self.op), [2])                 # at every call, never cached
        self.assertEqual(N.mine(self.core, 'net999'), [])
        self.core.get_all_connections = lambda: 1 / 0
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(N.mine(self.core, self.op), [])

    def test_mine_query(self):
        from core.ui_port.queries import QUERIES
        import core.ui_port.streams  # noqa: F401  registers chan.mine
        q = QUERIES['chan.mine']
        self.assertEqual((q.role, q.local_only, q.with_client, dict(q.args)), ('viewer', False, True, {}))
        self.assertEqual(q.fnc(self.core, client=self.op), [1, 2])       # channel numbers only

    def test_not_readable_has_a_key(self):
        self.assertEqual(C.refusal_key(f'JobFailed: {N.NOT_READABLE}'), 'rcon_chan_not_readable')
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            self.assertTrue(get_strTab('rcon_chan_not_readable', lang).strip())

    def test_retry_s(self):
        """ G3: the refusal names the wait; a text the burst can never carry: -1 (shorten it) """
        clock = [0.0]
        with mock.patch.object(N.SEND_BUCKET, '_clock', lambda: clock[0]), \
                mock.patch.object(N.ACTION_BUCKET, '_clock', lambda: clock[0]):
            A._chan_send(self.core, self.op, ch_id=1, text='x' * N.NET_SEND_BURST, encoding='', use_prp=False)
            with self.assertRaises(JobFailed) as ex, self.assertLogs('PoPT', 'WARNING'):
                A._chan_send(self.core, self.op, ch_id=1, text='y' * 512, encoding='', use_prp=False)
            self.assertEqual(C.retry_s_of(ex.exception), 2)              # 512 bytes at 256 B/s
            self.assertEqual(C.refusal_key(ex.exception), 'rcon_chan_send_limit')
            self.assertEqual(N.retry_s(f'account:{ACCOUNT}', None, N.NET_SEND_BURST + 1), -1)
            clock[0] = 2.0
            A._chan_send(self.core, self.op, ch_id=1, text='y' * 512, encoding='', use_prp=False)
        self.assertEqual(self.conns[1].sent[-1], b'y' * 512)              # whole, never a part
        self.assertIsNone(C.retry_s_of('chan.send: no such channel'))

    def test_qso_names_the_connection(self):
        """ G2: the answer carries the uid of the connection there now: another uid - the window starts again """
        from core.ui_port.streams import _qso, streams
        st = streams(self.core)
        st.qso_on = True
        st.pump_qso = lambda core: None
        self.assertEqual(_qso(self.core, self.op, 1, 0)['uid'], 'u1')
        self.assertEqual(_qso(self.core, self.admin, 3, 0)['uid'], 'u3')
        self.assertEqual(_qso(self.core, self.admin, 9, 0)['uid'], '')


class TestBus(Base):
    def subscribe(self, client, role, origin='net'):
        got = []
        sub = self.bus.subscribe(lambda k, f: got.append((k, dict(f))), client=client, role=role, origin=origin)
        return sub, got

    def setUp(self):
        super().setUp()
        self.bus = UiEvents()
        self.bus.channel_gate = lambda client, ch_id: N.readable(self.core, client, ch_id)

    def drain(self, sub):
        sub.drain()

    def test_sysmsg_and_qso_new_only_own_channels(self):
        """ SECURITY>CORE-106 MUSS 1/2 """
        sub, got = self.subscribe(self.op, 'operator')
        for ch in (1, 2, 3, 4):
            self.bus.publish('sysmsg', text=f'line {ch}', target='qso', ch_id=ch)
            self.bus.publish('qso_new', ch_id=ch, seq=ch)
        self.bus.publish('sysmsg', text='monitor line', target='monitor')
        self.bus.publish('sysmsg', text='no channel', target='qso')
        self.drain(sub)
        self.assertEqual(sorted((k, f['ch_id']) for k, f in got),
                         [('qso_new', 1), ('qso_new', 2), ('sysmsg', 1), ('sysmsg', 2)])

    def test_admin_and_local_get_all(self):
        for client, role, origin in ((self.admin, 'admin', 'net'), (self.local, 'operator', 'local')):
            with self.subTest(role=role, origin=origin):
                sub, got = self.subscribe(client, role, origin)
                for ch in (1, 3):
                    self.bus.publish('sysmsg', text='x', target='qso', ch_id=ch)
                self.drain(sub)
                self.assertEqual(len(got), 2)
                self.bus.unsubscribe(sub)

    def test_no_gate_fail_closed(self):
        self.bus.channel_gate = None
        sub, got = self.subscribe(self.op, 'operator')
        self.bus.publish('qso_new', ch_id=1, seq=1)
        self.bus.publish('alarm', name='dx', on=True)                     # no channel: as before
        self.drain(sub)
        self.assertEqual([k for k, _ in got], ['alarm'])

    def test_every_kind_with_a_channel_filtered(self):
        """ structure (MUSS 2): every kind a net operator may get, published with a foreign ch_id, never reaches it -
        a new kind with ch_id is filtered without a change here """
        sub, got = self.subscribe(self.op, 'operator')
        for kind, fields in KINDS.items():
            if KIND_ROLE.get(kind) not in ('viewer', 'operator') or kind in ('job_done', 'resync'):
                continue
            values = {f: 'x' for f in fields}
            values['ch_id'] = 3
            if kind == 'sysmsg':
                values['target'] = 'qso'
            self.bus.publish(kind, **values)
        self.drain(sub)
        self.assertEqual(got, [])



class TestConnect(Base):
    """ c) chan.connect from the net (sketch c, SECURITY>CORE-106 SOLL 7) """
    def setUp(self):
        super().setUp()
        self.remote = True
        p = mock.patch('core.ui_port.net_admin.remote_system_on', side_effect=lambda: self.remote)
        p.start()
        self.addCleanup(p.stop)
        self.types = {'MD2OPS': 'USER', 'MD2OPS-8': 'NO-CLI', 'MD3OTH': 'USER'}
        from cfg.popt_config import POPT_CFG
        p = mock.patch.object(POPT_CFG, 'get_stat_CFG_fm_call',
                              side_effect=lambda call: {'stat_parm_cli': self.types[call]} if call in self.types
                              else {})
        p.start()
        self.addCleanup(p.stop)
        self.built = []

        def new_outgoing_connection(**kw):
            conn = Conn(f'n{len(self.built)}', my_call=kw['own_call'])
            self.built.append((kw, conn))
            self.conns[kw['channel']] = conn
            return conn, ''
        self.core.connection_manager.new_outgoing_connection = new_outgoing_connection
        self.core.get_MH = SimpleNamespace(get_AXIP_fm_DB_MH=lambda call: ('10.0.0.7', 10093))
        for ch in (1, 2, 3, 4):            # free channels: only the account's own builds count
            self.conns.pop(ch)

    def connect(self, client=None, ch=5, own='MD2OPS-8', port=0, **kw):
        from core.ui_port.conn_port import _chan_connect
        args = dict(dest_call='MD5ABC', own_call=own, via=[], port_id=port, axip_host='', axip_port=0, local=False)
        args.update(kw)
        return _chan_connect(self.core, client or self.op, ch_id=ch, **args)

    def refused(self, why, **kw):
        with self.assertRaises(JobFailed) as ex:
            self.connect(**kw)
        self.assertIn(why, str(ex.exception))

    def test_own_call_with_its_ssid(self):
        self.connect()
        kw, conn = self.built[-1]
        self.assertEqual((kw['own_call'], kw['port_id']), ('MD2OPS-8', 0))
        self.assertEqual(conn.built_by_client, f'account:{ACCOUNT}')     # it belongs to the account
        self.assertEqual(self.why(5), '')                                  # and the QSO rule lets it in

    def test_refused(self):
        from core.ui_port.net_admin import REMOTE_SYSTEM_TEXT
        self.refused(N.CONNECT_OWN_CALL, own='MD3OTH')                   # another station of this PoPT
        self.refused(N.CONNECT_OWN_CALL, own='MD2OPSX')
        self.refused(N.CONNECT_PORT, own='MD2OPS-3')                     # the base fits, but no station
        self.calls.remove('MD2OPS-8')
        self.refused(N.CONNECT_PORT)                                     # not on this port
        self.calls.append('MD2OPS-8')
        self.types['MD2OPS-8'] = 'NODE'
        self.refused(N.CONNECT_TYPE)
        self.types['MD2OPS-8'] = 'NO-CLI'
        self.refused(N.CONNECT_LOCAL, local=True, port=-1)
        from cfg.constant import SERVICE_CH_START
        self.refused('service channel', ch=SERVICE_CH_START)
        self.refused(N.CONNECT_AXIP, axip_host='192.0.2.9', axip_port=10093)
        self.remote = False
        self.refused(REMOTE_SYSTEM_TEXT)
        self.assertEqual(self.built, [])
        self.remote = True
        self.connect(axip_host='10.0.0.7', axip_port=10093)              # the known address: fine
        self.assertEqual(len(self.built), 1)

    def test_at_most_max_connections(self):
        for n in range(N.NET_MAX_CONNS):
            self.connect(ch=5 + n)
        self.refused(N.CONNECT_MAX, ch=9)
        other = self.core.ui_clients.register('net', 'operator', 'MD2OPS')     # a second login of the account
        self.refused(N.CONNECT_MAX, client=other.id, ch=9)
        self.conns.pop(5)                                                   # one is gone
        self.connect(ch=9)

    def test_login_with_ssid_is_the_same_account(self):
        """ SECURITY>CORE-106 SOLL 1: a login MD2OPS-5 is the account MD2OPS - one owner key, the limit of
        NET_MAX_CONNS and the buckets over every SSID of the login """
        ssid = self.core.ui_clients.register('net', 'operator', 'MD2OPS-5')
        self.assertEqual(C.owner_key(self.core, ssid.id), f'account:{ACCOUNT}')
        for n in range(N.NET_MAX_CONNS - 1):
            self.connect(ch=5 + n)
        self.connect(client=ssid.id, ch=8)                                  # the third, under the SSID login
        self.assertEqual(self.built[-1][1].built_by_client, f'account:{ACCOUNT}')
        self.refused(N.CONNECT_MAX, client=ssid.id, ch=9)                   # no fourth one
        self.refused(N.CONNECT_MAX, ch=9)
        self.assertEqual(self.why(8), '')                                   # the plain login uses it too
        with mock.patch.object(N.SEND_BUCKET, '_clock', lambda: 0.0):
            A._chan_send(self.core, ssid.id, ch_id=8, text='x' * N.NET_SEND_BURST, encoding='', use_prp=False)
            with self.assertRaises(JobFailed), self.assertLogs('PoPT', 'WARNING'):
                A._chan_send(self.core, self.op, ch_id=8, text='y', encoding='', use_prp=False)     # one bucket

    def test_one_account_key(self):
        for raw, key in (('MD2OPS', 'account:MD2OPS'), ('md2ops-5', 'account:MD2OPS'),
                         (' MD2OPS-15 ', 'account:MD2OPS'), ('MD2OPS-16', ''), ('', ''), (None, ''), ('not a call', '')):
            with self.subTest(raw):
                self.assertEqual(N.account_key(raw), key)
        bad = self.core.ui_clients.register('net', 'operator', 'not a call')
        self.assertEqual(C.owner_key(self.core, bad.id), f'client:{bad.id}')     # owns only its own
        self.assertEqual(N.own_conns(self.core, 'not a call'), N.NET_MAX_CONNS)

    def test_admin_and_local_as_before(self):
        self.remote = False
        self.connect(client=self.admin, own='MD3OTH', ch=5)
        self.connect(client=self.local, own='MD3OTH', ch=6)
        self.assertEqual(len(self.built), 2)

    def test_unknown_client_fail_closed(self):
        self.refused('no account', client='net999')

    def test_check_error_fail_closed(self):
        self.core.api = SimpleNamespace()
        with self.assertLogs('PoPT', 'WARNING'):
            self.refused('check failed')


if __name__ == '__main__':
    unittest.main()
