"""
PRIO 108 (N196, DEV-Core/berichte/SKIZZE_PRIO108_OPERATOR_QSO.md, SECURITY>CORE-106): a remote operator works QSOs
on its own connections only - core/ui_port/net_chan.py. The rule (allow-list, fail closed, checked at every access)
and, first (KOORDINATION>CORE-151, MUSS 1/2), the bus events with a channel (sysmsg, qso_new, ...).
Calls MD<n>xxx, port 0.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from core.ui_port import net_chan as N
from core.ui_port.clients import ClientRegistry
from core.ui_port.events import KINDS, UiEvents
from core.ui_port.roles import KIND_ROLE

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


if __name__ == '__main__':
    unittest.main()
