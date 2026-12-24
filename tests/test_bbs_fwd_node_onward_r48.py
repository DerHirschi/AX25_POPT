"""H48-BBS-6 (Testwache, real two-instance run e2e f2): the forward over the own node. For 'C <partner>' the node
CLI on the local link builds the onward L2 link under the box's call. The box is a station of this PoPT, so that
outgoing link got the BOX CLI, which read the partner's SID as an INCOMING forward (and with N148 accepted it).
A: the onward link of the own box forward gets no CLI (object references: target of a local link whose wire is
   the box uplink waiting for the onward connect). Every other link keeps its station CLI.
B: why_not_partner: a direct way counts only for an incoming connection.
C: a session without PRP (local link) starts no PRP handshake and logs no ERROR; O2 (TestBBS): a BBS SID at the
   box is a forward, never a PRP handshake.
Plus (user, coordinator): outgoing, the entered SSID is called exactly - direct, via a digi, over the own node.
Invented calls (MD<n>xxx), RFC 5737 addresses."""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn
from bbs import bbs_fwd_partner as fp
from cfg.constant import CLI_TYP_NO_CLI
from schedule.tasks import AutoConnTask as act
from tests import test_bbs_fwd_via_node as vn
from tests.log_assert import assert_no_logs


class _Cli:
    def __init__(self, conn):
        self.conn = conn


class _BoxCli(_Cli):
    pass


class _NoCli(_Cli):
    pass


def onward_conn():
    """ an outgoing AX25Conn built under the box's call (its station CLI is BOX) """
    conn = AX25Conn.__new__(AX25Conn)
    conn.__dict__.update(cli=_BoxCli(None), cli_type='BOX', _stat_cfg={'stat_parm_cli': 'BOX'},
                         _stat_cfg_borrowed=False, is_link_remote=False, uid='MD6BOX:MD2BOX',
                         my_call_str=vn.BOX, LINK_Connection=None, is_link=False,
                         _popt_handler=NS(connection_manager=NS(link_connections={})))
    return conn


class TestA_NoCliOnTheOnwardLink(vn.Base):
    def setUp(self):
        vn.Base.setUp(self)
        for target, new in ((ax25Connection, 'CLI_OPT'), (ax25Connection, 'NoneCLI')):
            value = {'BOX': _BoxCli, CLI_TYP_NO_CLI: _NoCli} if new == 'CLI_OPT' else _NoCli
            patcher = mock.patch.object(target, new, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(AX25Conn, '_comp_end_for_link', lambda _s: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_onward_link_of_the_box_forward(self):
        uplink = self.connect_out()[0]
        conn = onward_conn()
        with self.assertLogs('PoPT', 'INFO'):
            self.assertTrue(conn.new_link_connection(uplink._wire))
        self.assertTrue(conn.box_fwd_onward())
        self.assertEqual(conn.cli_type, CLI_TYP_NO_CLI)
        self.assertIsInstance(conn.cli, _NoCli)
        conn._init_cli()                                  # a later re-init (pipe removed) stays without CLI
        self.assertIsInstance(conn.cli, _NoCli)

    def test_user_local_link_keeps_the_cli(self):
        # a user's local link node <- box (no onward_detect): its onward link keeps the station CLI
        uplink = self.connect_out()[0]
        uplink.onward_detect = False
        conn = onward_conn()
        with assert_no_logs(self, 'PoPT', 'INFO'):
            conn.new_link_connection(uplink._wire)
        self.assertFalse(conn.box_fwd_onward())
        self.assertIsInstance(conn.cli, _BoxCli)

    def test_own_station_links_keep_their_cli(self):
        # SECURITY>BBS-50 SOLL A (3): an own station's connection, alone or linked as a digi / to another AX.25
        # link, keeps its station CLI (no overreach of A)
        conn = onward_conn()
        self.assertFalse(conn.box_fwd_onward())
        other = NS(uid='MD5ABC:MD2BOX', my_call_str='MD2BOX', port_id=0, is_local_link=lambda: False)
        with assert_no_logs(self, 'PoPT', 'INFO'):
            conn.new_link_connection(other)
        self.assertFalse(conn.box_fwd_onward())
        self.assertIsInstance(conn.cli, _BoxCli)

    def test_sid_on_the_onward_link_takes_nothing(self):
        # SOLL A (1): no CLI there, and the BBS refuses it as an incoming forward (B)
        uplink = self.connect_out()[0]
        conn = onward_conn()
        with self.assertLogs('PoPT', 'INFO'):
            conn.new_link_connection(uplink._wire)
        self.assertIsInstance(conn.cli, _NoCli)
        conn.__dict__.update(to_call_str='MD6BOX', port_id=3, axip_add=('192.0.2.7', 10093),
                             own_port=NS(port_kind='', port_typ='AXIP'), _incoming_conn=False)
        self.assertEqual(fp.why_not_partner(dict(dest_call='MD6BOX', port_id=3, axip_add=('', 0)), conn),
                         'outgoing connection')

    def test_not_a_local_link_or_not_paired(self):
        uplink = self.connect_out()[0]
        target = uplink._wire
        conn = onward_conn()
        conn.__dict__.update(is_link=True, LINK_Connection=NS(is_local_link=lambda: False, _wire=uplink))
        self.assertFalse(conn.box_fwd_onward())
        conn.LINK_Connection = NS(is_local_link=lambda: True, _wire=uplink)      # uplink is wired to another
        self.assertFalse(conn.box_fwd_onward())
        conn.LINK_Connection = target
        self.assertTrue(conn.box_fwd_onward())
        conn.is_link = False
        self.assertFalse(conn.box_fwd_onward())

    def test_mock_flags_are_no_flag(self):
        conn = onward_conn()
        conn.__dict__.update(is_link=True, LINK_Connection=NS(is_local_link=lambda: True,
                                                               _wire=mock.Mock(onward_detect=1)))
        self.assertFalse(conn.box_fwd_onward())

    def test_error_keeps_the_cli(self):
        conn = onward_conn()

        def boom():
            raise RuntimeError('half built')
        conn.__dict__.update(is_link=True, LINK_Connection=NS(is_local_link=boom))
        self.assertFalse(conn.box_fwd_onward())


def axip(call='MD5BOX', incoming=True):
    return NS(to_call_str=call, port_id=3, axip_add=('192.0.2.7', 10093), own_port=NS(port_kind='', port_typ='AXIP'),
              is_local_link=lambda: False, is_incoming_conn=incoming)


class TestB_OnlyIncoming(unittest.TestCase):
    CFG = dict(dest_call='MD5BOX', port_id=3, axip_add=('', 0))

    def test_outgoing_never_an_incoming_forward(self):
        self.assertEqual(fp.why_not_partner(self.CFG, axip(incoming=False)), 'outgoing connection')
        self.assertEqual(fp.why_not_partner(dict(self.CFG, axip_add=('192.0.2.7', 10093)), axip(incoming=False)),
                         'outgoing connection')
        self.assertFalse(fp.axip_without_address(self.CFG, axip(incoming=False)) and
                         not fp.why_not_partner(self.CFG, axip(incoming=False)))

    def test_incoming_as_before(self):
        self.assertEqual(fp.why_not_partner(self.CFG, axip()), '')

    def test_l4_and_unknown(self):
        from tests import test_bbs_fwd_partner_local_link as ll
        cfg = dict(self.CFG, port_id=4, fwd_in_l4=True)
        session = ll.NetRomL4Session('MD5BOX')
        self.assertEqual(fp.why_not_partner(cfg, session), '')
        session.is_incoming_conn = False
        self.assertEqual(fp.why_not_partner(cfg, session), 'outgoing connection')
        no_attr = NS(to_call_str='MD5BOX', port_id=3, axip_add=('192.0.2.7', 10093),
                     own_port=NS(port_kind='', port_typ='AXIP'), is_local_link=lambda: False)
        self.assertEqual(fp.why_not_partner(self.CFG, no_attr), 'outgoing connection')   # missing: fail closed
        self.assertEqual(fp.why_not_partner(self.CFG, NS(**dict(vars(no_attr), is_incoming_conn=mock.Mock()))),
                         'outgoing connection')                          # not True: fail closed

    def test_error_reading_counts_as_outgoing(self):
        class Half:
            to_call_str, port_id, axip_add = 'MD5BOX', 3, ('192.0.2.7', 10093)
            own_port = NS(port_kind='', port_typ='AXIP')

            @staticmethod
            def is_local_link():
                return False

            @property
            def is_incoming_conn(self):
                raise RuntimeError('half built')
        self.assertEqual(fp.why_not_partner(self.CFG, Half()), 'outgoing connection')

    def test_real_classes_give_a_bool(self):
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        for cls in (AX25Conn, NetRomL4Session):
            self.assertIsInstance(cls.__dict__.get('is_incoming_conn'), property, cls)

    def test_bbs_main_refuses_the_onward_link(self):
        from bbs import bbs_main
        b = object.__new__(bbs_main.BBS)
        b._logTag = 'T: '
        b._fwd_cfg = {'MD5BOX': dict(self.CFG)}
        b.is_fwd_stopping = lambda _p=None: False
        with mock.patch.object(bbs_main, 'BBSConnection') as bc, self.assertLogs('BBS', 'WARNING') as logs:
            self.assertIsNone(b.init_fwd_conn(axip(incoming=False)))
        bc.assert_not_called()
        self.assertIn('outgoing connection', ''.join(logs.output))


class TestC_Prp(unittest.TestCase):
    def box(self, connection):
        from cli_fake import make_cli
        c, _sent = make_cli('BOX', call='MD5BOX')
        c._connection = connection
        return c

    def test_session_without_prp(self):
        c = self.box(NS(to_call_str='MD5BOX'))           # a local link session has no prp
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            c._init_popt_remote()

    def test_local_link_dummy_prp(self):
        # e2e f2: L4 and local link sessions give _DummyPRP; a station ID from the partner raises no ERROR
        from ax25.ax25_netrom.l4_session import _DummyPRP
        c = self.box(NS(to_call_str='MD5BOX', prp=_DummyPRP()))
        c.stat_identifier = NS(typ='PoPT')
        c._raw_input = b'hello\r'
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            c._init_popt_remote()
        self.assertIsNone(_DummyPRP().init_prp_handshake(NS(typ='PoPT')))

    def test_bbs_sid_at_the_box_no_handshake(self):
        prp = mock.Mock()
        c = self.box(NS(to_call_str='MD5BOX', prp=prp))
        c.stat_identifier = NS(typ='BBS')
        c._raw_input = b'[PoPTBOX-2.127.65-FHM$]\r'
        c._init_popt_remote()
        prp.init_prp_handshake.assert_not_called()

    def test_station_without_bbs_sid_as_before(self):
        prp = mock.Mock()
        c = self.box(NS(to_call_str='MD5BOX', prp=prp))
        c.stat_identifier = NS(typ='PoPT')
        c._raw_input = b'hello\r'
        c._init_popt_remote()
        prp.init_prp_handshake.assert_called_once()


class TestOutgoingExactSsid(vn.TestAutoConnTask):
    """ user: 'SSID egal' is incoming only - outgoing the entered SSID is called unchanged """
    def test_direct(self):
        self.ph.connection_manager.new_outgoing_connection.return_value = (False, 'x')
        with self.assertLogs('PoPT', 'ERROR'):
            self.task(via_node=False, dest_call='MD6BOX-3', axip_add=('192.0.2.7', 10093))
        kw = self.ph.connection_manager.new_outgoing_connection.call_args.kwargs
        self.assertEqual((kw['dest_call'], kw['via_calls']), ('MD6BOX-3', []))

    def test_via_a_digi(self):
        self.ph.connection_manager.new_outgoing_connection.return_value = (False, 'x')
        with self.assertLogs('PoPT', 'ERROR'):
            self.task(via_node=False, dest_call='MD6BOX-3', via_calls=['MD5DIG-2'])
        kw = self.ph.connection_manager.new_outgoing_connection.call_args.kwargs
        self.assertEqual((kw['dest_call'], kw['via_calls']), ('MD6BOX-3', ['MD5DIG-2']))

    def test_over_the_own_node(self):
        task = self.task(dest_call='MD6BOX-3')
        self.run_core()
        self.assertEqual(task._connection._wire.cli.inp, b'C MD6BOX-3 3\r')     # partner port (BBS-84)

    def test_bbs_conf_keeps_the_ssid(self):
        from bbs import bbs_main
        b = object.__new__(bbs_main.BBS)
        b._pms_cfg = {'user': 'MD2BOX'}
        conf = b._autoconn_cfg(dict(dest_call='MD6BOX-3', port_id=3, via_calls=['MD5DIG-2']))
        self.assertEqual((conf['dest_call'], conf['via_calls']), ('MD6BOX-3', ['MD5DIG-2']))


# the inherited tests of TestAutoConnTask run in test_bbs_fwd_via_node
for _name in [n for n in dir(vn.TestAutoConnTask) if n.startswith('test_')]:
    setattr(TestOutgoingExactSsid, _name, None)


if __name__ == '__main__':
    unittest.main()
