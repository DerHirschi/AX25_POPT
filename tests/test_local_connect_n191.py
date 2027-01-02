"""
N191 (R71, user wish): from a GUI terminal of one own station straight to another station of the same PoPT
(terminal call -> node or BBS call), over the local interlink - no AXIP over localhost, no frame on air, no MH.
core/routing/local_link.connect_outgoing(dest=...) and the facade command chan.connect(local=True) plus the query
local_stations. Harness of tests/test_routing_local_link (invented calls MD<n>xxx).
"""
import cli  # noqa: F401  (import order)
import unittest

from ax25.ax25_netrom.local_link import LocalLinkSession
from core.routing import local_link
from core.ui_port import conn_port
from core.ui_port.jobs import JobFailed
from tests import test_routing_local_link as rl

TERM, BOX, NODE = 'MD3BBB', 'MD2BOX', 'MD1NOD'


class Base(unittest.TestCase):
    setUp = rl.TestLocalLink.setUp
    run_core = rl.TestLocalLink.run_core

    def local(self, own=TERM, dest=BOX, engine='eng', channel=4):
        eng = self.eng if engine == 'eng' else engine
        return local_link.connect_outgoing(eng, own, channel=channel, dest=dest, popt=self.popt)


class TestLocalConnect(Base):
    def test_terminal_to_box(self):
        with self.assertLogs('PoPT', 'INFO') as logs:
            uplink, err = self.local()
        self.assertEqual(err, '')
        self.assertIsInstance(uplink, LocalLinkSession)
        target = uplink._wire
        self.assertEqual((uplink.my_call_str, uplink.to_call_str), (TERM, BOX))
        self.assertEqual((target.my_call_str, target.to_call_str), (BOX, TERM))
        self.assertFalse(uplink.onward_detect)              # a plain connect, no connect script
        self.assertEqual(target.local_chain, (TERM, BOX))
        self.assertEqual(self.channels, [target, uplink])
        self.assertIn(f'Local connect {TERM} > {BOX}', ''.join(logs.output))
        self.run_core()
        self.assertEqual(target.cli.state, 0)               # the BBS CLI runs for the terminal call
        self.assertIn(b'CTEXT MD2BOX', bytes(uplink.rx_buf_rawData))
        uplink.send_data(b'L\r')
        self.run_core()
        self.assertEqual(target.cli.inp, b'L\r')
        self.assertEqual(self.popt.port_manager.mock_calls, [])     # no port, no frame

    def test_by_alias_and_to_the_node(self):
        uplink, err = self.local(dest='bbs')
        self.assertEqual((err, uplink.to_call_str), ('', BOX))
        uplink, err = self.local(own='MD3CCC', dest=NODE)
        self.assertEqual((err, uplink.to_call_str), ('', NODE))
        self.assertFalse(uplink.onward_detect)

    def test_without_node_and_without_engine(self):
        """ works without a configured node: the target is an own station """
        self.eng.node_call = ''
        uplink, err = self.local()
        self.assertEqual((err, uplink.to_call_str), ('', BOX))
        uplink, err = self.local(own='MD3CCC', engine=None)
        self.assertEqual((err, uplink.to_call_str), ('', BOX))

    def test_refused(self):
        cases = (('MD8XYZ', BOX, 'is no station'),         # caller no own station
                 (TERM, 'MD8XYZ', 'no station of this PoPT'),
                 (TERM, 'MD5OFF', 'switched off'),
                 (TERM, 'MD4NOC', 'no CLI'))
        for own, dest, why in cases:
            with self.subTest(own=own, dest=dest):
                with self.assertLogs('PoPT', 'INFO') as logs:
                    uplink, text = self.local(own=own, dest=dest)
                self.assertIsNone(uplink)
                self.assertTrue(text.startswith('***'), text)
                self.assertIn(why, ''.join(logs.output))
        self.assertEqual(self.cm.l4_sessions, {})

    def test_station_to_itself(self):
        """ R83-1 C6 (KOORDINATION>CORE-346): the GUI connects a station to itself (Local (internal), the same
            call as sender) - the sender takes the next free SSID of the call, the target is the station. Before:
            refused as 'caller and target are the same station' """
        uplink, err = self.local(own=TERM, dest=TERM)
        self.assertEqual(err, '')
        target = uplink._wire
        self.assertEqual((uplink.my_call_str, uplink.to_call_str), (f'{TERM}-1', TERM))
        self.assertEqual((target.my_call_str, target.to_call_str), (TERM, f'{TERM}-1'))
        self.run_core()
        self.assertIn(b'CTEXT MD3BBB', bytes(uplink.rx_buf_rawData))
        again, text = self.local(own=TERM, dest=TERM)           # one link per pair, as before
        self.assertIsNone(again)
        self.assertTrue(text.startswith('***'), text)

    def test_one_link_per_pair(self):
        first, _ = self.local()
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.assertIsNone(self.local()[0])
        self.assertIn('busy', ''.join(logs.output))
        first.conn_disco()
        self.run_core()
        self.assertIsNotNone(self.local()[0])              # free again after the end

    def test_terminal_disconnects(self):
        uplink, _ = self.local()
        target = uplink._wire
        self.run_core()
        uplink.conn_disco()
        self.run_core()
        self.assertTrue(uplink.is_disco() and target.is_disco())

    def test_target_disconnects(self):
        uplink, _ = self.local()
        target = uplink._wire
        self.run_core()
        target.send_data(b'73\r')
        target.conn_disco()
        self.run_core()
        self.assertTrue(uplink.is_disco() and target.is_disco())
        self.assertIn(b'73', bytes(uplink.rx_buf_rawData))

    def test_bbs_forward_way_unchanged(self):
        """ without dest: the R48 forward into the node, onward_detect on """
        uplink, err = local_link.connect_outgoing(self.eng, BOX, channel=11)
        self.assertEqual((err, uplink.to_call_str), ('', NODE))
        self.assertTrue(uplink.onward_detect)


class TestNoSysopByCall(Base):
    """ SECURITY>CORE-83 SOLL 1: a local connect from an own station gives the target no sysop right by the call
    alone - not even when the caller is the BBS sysop call: SYS only after the login (is_auth), rights only as
    is_cli_right gives them without login (the same rule as on every other connect) """

    def station_cli(self, session, rights):
        from cli.cli_main.cliMain import DefaultCLI
        probe = object.__new__(DefaultCLI)
        probe._connection = session
        probe._logTag = 'test: '
        probe._BaycomAuth_srv = None            # no SYS login yet
        probe.rights_manager = rights
        return probe

    def test_target_needs_the_login(self):
        from unittest import mock
        from cfg.popt_config import POPT_CFG
        asked = []

        class Rights:
            def is_blocked(self, call):
                return False

            def is_cli_right(self, call, right, is_auth, level=''):
                asked.append((call, right, is_auth))
                return False
        with mock.patch.object(POPT_CFG, 'get_BBS_cfg', return_value=dict(user=BOX, sysop=TERM)):
            uplink, err = self.local(own=TERM, dest=BOX)      # the terminal call is the BBS sysop call
            self.assertEqual(err, '')
            target = uplink._wire
            cli_ = self.station_cli(target, Rights())
            self.assertFalse(cli_.conn_call_unproven())        # an own station: its call is proven
            self.assertFalse(cli_.sysop_right())                # SYS: only after the login
            self.assertFalse(cli_.is_sysop_login)
            self.assertFalse(cli_.is_sysop_auth)
        self.assertTrue(asked)
        self.assertEqual({a[2] for a in asked}, {False})        # every right asked without login
        self.assertEqual({a[0] for a in asked}, {TERM})


class TestFacade(Base):
    def setUp(self):
        Base.setUp(self)
        self.popt.get_routing_engine = lambda: self.eng
        from core.ui_port.clients import ClientRegistry
        self.popt.ui_clients = ClientRegistry()
        self.operator = self.popt.ui_clients.register('local', 'operator').id
        self.admin = self.popt.ui_clients.register('local', 'admin').id

    def connect(self, client=None, **kw):
        args = dict(ch_id=4, dest_call=BOX, own_call=TERM, via=[], port_id=-1, axip_host='', axip_port=0, local=True)
        args.update(kw)
        return conn_port._chan_connect(self.popt, client or self.operator, **args)

    def uplink(self):
        return [s for s in self.channels if not s.is_incoming_conn][-1]

    def auto_login_allowed(self, session):
        """ what the CLI of our side decides about sending a stored SYS password (cliMain._auto_login_allowed) """
        from cli.cli_main.cliMain import DefaultCLI
        probe = object.__new__(DefaultCLI)
        probe._connection = session
        probe._logTag = 'test: '
        probe._to_call_str = session.to_call_str
        return probe._auto_login_allowed()

    def test_operator_no_auto_login_admin_with(self):
        """ KOORDINATION decision (SECURITY>CORE-83): only the GUI role admin lets the stored SYS password go out
        (UserDB sys_pw_autologin); an operator arrives as a normal user and logs in by hand """
        self.connect(client=self.operator)
        op = self.uplink()
        self.assertTrue(op.auto_login_off)
        from core.ui_port.commands import owner_key
        key = owner_key(self.popt, self.operator)
        self.assertEqual((op.built_by_client, op._wire.built_by_client), (key, key))
        self.assertFalse(self.auto_login_allowed(op))
        op.conn_disco()
        self.run_core()
        self.connect(client=self.admin)
        adm = self.uplink()
        self.assertIsNot(adm, op)
        self.assertFalse(adm.auto_login_off)
        self.assertFalse(hasattr(adm, 'built_by_client'))
        self.assertTrue(self.auto_login_allowed(adm))

    def test_unknown_client_no_auto_login(self):
        """ PRIO 108 c: an unknown client counts as from the net below admin - no local connect at all """
        from core.ui_port.jobs import JobFailed
        with self.assertRaisesRegex(JobFailed, 'no account'):
            self.connect(client='local999')
        self.assertEqual([s for s in self.channels if not s.is_incoming_conn], [])

    def test_other_ways_keep_auto_login(self):
        """ the BBS forward over the node and a node CLI local link are not touched """
        uplink, _err = local_link.connect_outgoing(self.eng, BOX, channel=11)
        self.assertFalse(uplink.auto_login_off)

    def test_chan_connect_local(self):
        self.connect()
        self.assertEqual([(s.my_call_str, s.to_call_str) for s in self.channels], [(BOX, TERM), (TERM, BOX)])
        self.assertEqual(self.popt.connection_manager.l4_sessions.keys().__len__(), 2)

    def test_chan_connect_local_refused_with_text(self):
        with self.assertLogs('PoPT', 'INFO'):
            with self.assertRaises(JobFailed) as cm:
                self.connect(dest_call='MD5OFF')
        self.assertIn('Failure with', str(cm.exception))

    def test_chan_connect_local_no_path(self):
        for kw in (dict(via=['MD5DIG']), dict(axip_host='10.0.0.2', axip_port=10093), dict(port_id=0)):
            with self.subTest(kw=kw):
                with self.assertRaises(ValueError):
                    self.connect(**kw)
        self.assertEqual(self.channels, [])

    def test_same_rights_as_connect(self):
        from core.ui_port.commands import COMMANDS
        cmd = COMMANDS['chan.connect']
        self.assertEqual(cmd.role, 'operator')
        self.assertIn('local', cmd.args)

    def test_local_stations_query(self):
        rows = {r['call']: r for r in conn_port._local_stations(self.popt)}
        self.assertEqual(rows[BOX]['alias'], 'BBS')
        self.assertTrue(rows[BOX]['target'])
        self.assertFalse(rows['MD5OFF']['target'])
        self.assertFalse(rows['MD4NOC']['target'])
        self.assertTrue(rows['MD3AAA']['hidden'])
        self.assertEqual(rows[NODE]['alias'], 'POPTNO')


if __name__ == '__main__':
    unittest.main()


OWNER = 'account:MD2OPS'


class TestChannelGuardOnLocalLinks(Base):
    """ SECURITY>CORE-89 MUSS 1: both ends of a local link are ours - the target end ('incoming') is free for a
    client below admin only if its uplink end was built by one (commands.write_refusal) """
    def refusals(self, uplink):
        from core.ui_port.commands import write_refusal
        return write_refusal(uplink, 4, OWNER), write_refusal(uplink._wire, 5, OWNER)

    def test_admin_link_closed_on_both_ends(self):
        uplink, err = self.local()
        self.assertEqual(err, '')
        up, target = self.refusals(uplink)
        self.assertTrue(up)
        self.assertEqual(target, 'local link not built by this client')

    def test_operator_link_free_on_both_ends(self):
        from core import auto_login_gate
        with auto_login_gate.blocked(OWNER):
            uplink, err = self.local()
        self.assertEqual(err, '')
        self.assertEqual(self.refusals(uplink), ('', ''))
        from core.ui_port.commands import write_refusal
        self.assertTrue(write_refusal(uplink._wire, 5, 'account:MD4OTH'))      # another operator: closed

    def test_target_without_other_end_closed(self):
        from core import auto_login_gate
        with auto_login_gate.blocked(OWNER):
            uplink, _err = self.local()
        target = uplink._wire
        self.assertEqual(target.built_by_client, OWNER)     # built inside the gate too
        target.built_by_client = ''                         # only the other end could free it now
        target._wire = None
        from core.ui_port.commands import write_refusal
        self.assertTrue(write_refusal(target, 5, OWNER))
