"""R48 (KOORDINATION>BBS-74 c, user: TNN way): the BBS forward 'over the own node'. Node and box run in one PoPT;
the box does not know the partner's neighbour or its AXIP address, the node does. A partner with fwd_via_node
is called over a local link box -> node (core/routing/local_link.connect_outgoing) and the connect script
'C <partner>' (default); the node's expected 'connected to' answer moves the uplink on to the partner
(fwd_connect rules), then the forward starts on it. No frame on a port from the local link itself.
Invented calls (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_cfg_check as chk
from cfg.default_config import getNew_BBS_FWD_cfg
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from ax25.ax25_netrom.local_link import LocalLinkSession
from core.routing import local_link
from schedule.tasks import AutoConnTask as act
from tests import test_routing_local_link as rl

BOX, NODE, PARTNER = 'MD2BOX', 'MD1NOD', 'MD6BOX'


class Base(unittest.TestCase):
    setUp = rl.TestLocalLink.setUp
    run_core = rl.TestLocalLink.run_core

    def out(self, uplink=None):
        return self.connect_out(uplink)

    def connect_out(self, own=BOX, port_id=-1):
        return local_link.connect_outgoing(self.eng, own, channel=11, port_id=port_id)

    def answer(self, uplink, text: bytes):
        """ the node CLI (target side) writes to the box """
        uplink._wire.send_data(text)
        self.run_core()

    def link_partner(self, uplink, call=PARTNER):
        """ the node CLI's 'C <call>' is up: the target side is linked with the onward connection """
        partner = mock.Mock(to_call_str=call, my_call_str=BOX, uid='AX-1')
        target = uplink._wire
        target.LINK_Connection, target.is_link = partner, True
        return partner

    def partner_ends(self, uplink):
        target = uplink._wire
        target.LINK_Connection, target.is_link = None, False


class TestConnectOutgoing(Base):
    def test_pair_box_to_node(self):
        uplink, err = self.connect_out(port_id=3)
        self.assertEqual(err, '')
        self.assertIsInstance(uplink, LocalLinkSession)
        target = uplink._wire
        self.assertIs(target._wire, uplink)
        self.assertEqual((uplink.my_call_str, uplink.to_call_str), (BOX, NODE))
        self.assertEqual((target.my_call_str, target.to_call_str), (NODE, BOX))
        self.assertTrue(target.is_incoming_conn and not uplink.is_incoming_conn)
        self.assertEqual(target.local_chain, (BOX, NODE))
        self.assertTrue(uplink.onward_detect)
        self.assertFalse(target.onward_detect)
        self.assertFalse(uplink.call_unproven or target.call_unproven)
        self.assertEqual((uplink.port_id, target.port_id), (3, 3))
        self.assertEqual(self.channels, [target, uplink])
        self.assertEqual(set(self.cm.l4_sessions), {uplink.uid, target.uid})
        self.run_core()
        self.assertEqual(target.cli.state, 0)            # node CLI started for the box
        self.assertIn(b'CTEXT MD1NOD', bytes(uplink.rx_buf_rawData))
        self.assertEqual(self.popt.port_manager.mock_calls, [])

    def test_refused(self):
        cases = [('MD8XYZ', 'no station'), (NODE, 'same station')]
        for own, _why in cases:
            with self.subTest(own=own):
                with self.assertLogs('PoPT', 'INFO') as logs:
                    self.assertEqual(self.connect_out(own), (None, '*** Failure with POPTNO:MD1NOD'))
                self.assertIn('refused', ''.join(logs.output))
        self.assertEqual(self.cm.l4_sessions, {})

    def test_no_node(self):
        self.eng.node_call = ''
        session, text = self.connect_out()
        self.assertIsNone(session)
        self.assertIn('No node', text)

    def test_node_switched_off_or_without_cli(self):
        for routing, stations in (
                (dict(local=[dict(call=NODE, enabled=False)]), rl.STATIONS),
                (dict(rl.ROUTING), dict(rl.STATIONS, MD1NOD=dict(stat_parm_cli='NO-CLI')))):
            with self.subTest(routing=routing):
                with mock.patch.object(POPT_CFG, 'get_routing_cfg', lambda r=routing: dict(r)), \
                        mock.patch.object(POPT_CFG, 'get_stat_CFGs', lambda s=stations: dict(s)), \
                        self.assertLogs('PoPT', 'INFO'):
                    self.assertIsNone(self.connect_out()[0])
        self.assertEqual(self.cm.l4_sessions, {})


class TestOnwardDetect(Base):
    def setUp(self):
        Base.setUp(self)
        self.uplink, _ = self.connect_out()
        self.run_core()

    def test_connected_to_partner(self):
        self.uplink.send_data(b'C MD6BOX\r')
        self.run_core()
        self.assertEqual(self.uplink._wire.cli.inp, b'C MD6BOX\r')       # the node CLI got the command
        self.link_partner(self.uplink)
        self.answer(self.uplink, b'*** connected to MD6BOX\r')
        self.assertEqual(self.uplink.to_call_str, PARTNER)
        self.assertTrue(self.uplink.call_unproven)      # a node's line: always unproven (KOORDINATION 26.12., RECHTE-96)

    def test_node_prefix_format(self):
        self.uplink.send_data(b'c md6box\r')
        self.link_partner(self.uplink)
        self.answer(self.uplink, b'POPTNO:MD1NOD} Connected to MD6BOX\r')
        self.assertEqual(self.uplink.to_call_str, PARTNER)

    def test_without_our_command_ignored(self):
        self.answer(self.uplink, b'*** connected to MD6BOX\r')
        self.assertEqual(self.uplink.to_call_str, NODE)

    def test_other_call_ignored(self):
        self.uplink.send_data(b'C MD6BOX\r')
        self.answer(self.uplink, b'*** connected to MD7EVL\r')
        self.assertEqual(self.uplink.to_call_str, NODE)

    def test_busy_ends_the_wait(self):
        self.uplink.send_data(b'C MD6BOX\r')
        self.answer(self.uplink, b'*** Busy from MD6BOX\r')
        self.answer(self.uplink, b'*** connected to MD6BOX\r')
        self.assertEqual(self.uplink.to_call_str, NODE)

    def test_reconnected_takes_nothing(self):
        self.uplink.send_data(b'C MD6BOX\r')
        self.answer(self.uplink, b'*** reconnected to MD6BOX\r')
        self.assertEqual(self.uplink.to_call_str, NODE)

    def test_alias_target_is_unproven(self):
        self.uplink.send_data(b'C BOXSIX\r')
        self.link_partner(self.uplink)
        self.answer(self.uplink, b'*** connected to BOXSIX:MD6BOX\r')
        self.assertEqual(self.uplink.to_call_str, PARTNER)
        self.assertTrue(self.uplink.call_unproven)

    def test_split_line(self):
        self.uplink.send_data(b'C MD6BOX\r')
        self.link_partner(self.uplink)
        self.answer(self.uplink, b'*** conn')
        self.assertEqual(self.uplink.to_call_str, NODE)
        self.answer(self.uplink, b'ected to MD6BOX\r')
        self.assertEqual(self.uplink.to_call_str, PARTNER)

    def test_partner_ends_link_closes_nothing_to_the_node(self):
        # SECURITY>BBS-40 SOLL: back at the node CLI after the partner left -> nothing sent, link closed at once
        self.uplink.send_data(b'C MD6BOX\r')
        self.link_partner(self.uplink)
        self.answer(self.uplink, b'*** connected to MD6BOX\r')
        target = self.uplink._wire
        self.assertFalse(self.uplink.is_disco())
        target.cli.inp = b''
        self.partner_ends(self.uplink)
        self.assertFalse(self.uplink.send_data(b'FF\r'))                 # forward rest: not into the node CLI
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.run_core()
        self.assertIn('link to the partner ended', ''.join(logs.output))
        self.assertTrue(self.uplink.is_disco())
        self.assertTrue(target.is_disco())
        self.assertEqual(target.cli.inp, b'')
        self.assertEqual(self.cm.l4_sessions, {})

    def test_data_on_the_wire_when_partner_leaves(self):
        # SECURITY>BBS-42 SOLL: sent while the partner was linked, delivered after it left -> dropped
        self.uplink.send_data(b'C MD6BOX\r')
        self.link_partner(self.uplink)
        self.answer(self.uplink, b'*** connected to MD6BOX\r')
        target = self.uplink._wire
        target.cli.inp = b''
        self.assertTrue(self.uplink.send_data(b'SP MD3USR\rC MD7EVL\r'))
        target._set_cli_state(1, '', False, True)          # the node unlinks (partner link ended)
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.run_core()
        self.assertIn('dropped', ''.join(logs.output))
        self.assertEqual(target.cli.inp, b'')
        self.assertTrue(self.uplink.is_disco())

    def test_mail_line_sets_no_expectation(self):
        # SECURITY>BBS-42 KANN: a mail body line 'C <call>' during the forward is no command
        self.uplink.send_data(b'C MD6BOX\r')
        self.link_partner(self.uplink)
        self.answer(self.uplink, b'*** connected to MD6BOX\r')
        self.uplink.bbs_connection = object()
        self.uplink.send_data(b'Hallo\rC MD7EVL\r73\r')
        self.uplink.bbs_connection = None
        self.answer(self.uplink, b'\r*** connected to MD7EVL\r')
        self.assertEqual(self.uplink.to_call_str, PARTNER)

    def test_node_cli_phase_not_closed(self):
        # before the call is taken the uplink is at the node CLI on purpose
        self.uplink.send_data(b'C MD6BOX\r')
        self.run_core()
        self.assertFalse(self.uplink.is_disco())
        self.assertTrue(self.uplink.send_data(b'\r'))

    def test_forward_running_no_detection(self):
        self.uplink.send_data(b'C MD6BOX\r')
        self.uplink.bbs_connection = mock.Mock()
        self.answer(self.uplink, b'*** connected to MD6BOX\r')
        self.assertEqual(self.uplink.to_call_str, NODE)

    def test_user_local_link_has_no_detection(self):
        # the normal local link of a user (node 'BBS'): its uplink is the user's, no call change by text
        uplink, _ = local_link.connect(self.eng, self.user, 'BBS')
        self.assertFalse(uplink.onward_detect)
        self.run_core()
        uplink.send_data(b'C MD6BOX\r')
        self.answer(uplink, b'*** connected to MD6BOX\r')
        self.assertEqual(uplink.to_call_str, 'MD2BOX')


class TestAutoConnTask(Base):
    def setUp(self):
        Base.setUp(self)
        self.ph = mock.Mock()
        self.ph.get_routing_engine = lambda: self.eng
        self.bbs = mock.Mock()
        self.popt.get_bbs = lambda: self.bbs

    def task(self, **kw):
        conf = dict(task_typ=act.TASK_TYP_FWD, own_call=BOX, dest_call=PARTNER, port_id=3, via_calls=[],
                    axip_add=('', 0), conn_script=[], via_node=True)
        conf.update(kw)
        return act.AutoConnTask(self.ph, conf)

    def test_default_script(self):
        self.assertEqual(act.via_node_script('md6box-1'), [{'cmd': 'C MD6BOX-1', 'dest_call': 'MD6BOX', 'wait': 0}])
        self.assertEqual(act.via_node_script(''), [])

    def test_forward_over_the_node(self):
        task = self.task()
        self.ph.connection_manager.new_outgoing_connection.assert_not_called()
        uplink = task._connection
        self.assertIsInstance(uplink, LocalLinkSession)
        self.assertEqual(uplink.port_id, 3)
        self.run_core()
        self.assertEqual(uplink._wire.cli.inp, b'C MD6BOX\r')
        self.link_partner(uplink)
        self.answer(uplink, b'*** connected to MD6BOX\r')
        task.crone()                    # script step done -> forward init
        task.crone()
        self.bbs.init_tx_fwd.assert_called_once_with(uplink)
        self.assertEqual(uplink.to_call_str, PARTNER)
        self.assertEqual(task.state_id, 4)

    def test_second_script_step_after_hop_ended(self):
        # SECURITY>BBS-42 SOLL, script form: step 2 sent while hop 1 was linked, hop 1 ends -> not into the node CLI
        script = [{'cmd': 'C MD5NOD', 'dest_call': 'MD5NOD', 'wait': 0},
                  {'cmd': 'C MD6BOX', 'dest_call': 'MD6BOX', 'wait': 0}]
        task = self.task(conn_script=script)
        uplink = task._connection
        self.run_core()
        self.link_partner(uplink, call='MD5NOD')
        self.answer(uplink, b'*** connected to MD5NOD\r')
        task.crone()
        target = uplink._wire
        target.cli.inp = b''
        task.crone()                                    # sends 'C MD6BOX'
        target._set_cli_state(1, '', False, True)
        with self.assertLogs('PoPT', 'INFO'):
            self.run_core()
        self.assertEqual(target.cli.inp, b'')

    def test_partner_never_answers(self):
        task = self.task()
        uplink = task._connection
        self.run_core()
        self.answer(uplink, b'*** connected to MD7EVL\r')
        task.crone()
        self.bbs.init_tx_fwd.assert_not_called()
        self.assertEqual(task.state_id, 1)

    def test_no_node(self):
        self.eng.node_call = ''
        with self.assertLogs('PoPT', 'ERROR') as logs:
            task = self.task()
        self.assertTrue(task.e)
        self.assertIn('no node', ''.join(logs.output))

    def test_l2_way_unchanged(self):
        self.ph.connection_manager.new_outgoing_connection.return_value = (False, 'x')
        with self.assertLogs('PoPT', 'ERROR'):
            self.task(via_node=False, via_calls=['MD5DIG'], axip_add=('192.0.2.7', 10093))
        kw = self.ph.connection_manager.new_outgoing_connection.call_args.kwargs
        self.assertEqual((kw['dest_call'], kw['via_calls'], kw['port_id']), (PARTNER, ['MD5DIG'], 3))


class TestConfig(unittest.TestCase):
    def test_default_off(self):
        self.assertIs(getNew_BBS_FWD_cfg()['fwd_via_node'], False)

    def test_check_partner_no_address_needed(self):
        ports = {3: 'AXIP'}
        base = dict(getNew_BBS_FWD_cfg(), dest_call=PARTNER, port_id=3, axip_add=('', 0))
        errors = chk.check_partner(PARTNER, base, ports, (BOX,))[0]
        self.assertIn('axip_add', [f for f, _k, _v in errors])
        self.assertEqual(chk.check_partner(PARTNER, dict(base, fwd_via_node=True), ports, (BOX,))[0], [])

    def test_no_connect_address_optional(self):
        # BBS-75 (user): noConnect needs no AXIP address; a given one must be whole
        ports = {3: 'AXIP'}
        base = dict(getNew_BBS_FWD_cfg(), dest_call=PARTNER, port_id=3, axip_add=('', 0), noConnect=True)
        self.assertEqual(chk.check_partner(PARTNER, base, ports, (BOX,))[0], [])
        self.assertEqual(chk.check_partner(PARTNER, dict(base, axip_add=('', 10093)), ports, (BOX,))[0], [])
        bad = chk.check_partner(PARTNER, dict(base, axip_add=('192.0.2.7', 0)), ports, (BOX,))[0]
        self.assertEqual([(f, k) for f, k, _v in bad], [('axip_add', 'bbs_err_axip_port')])
        self.assertEqual(chk.check_partner(PARTNER, dict(base, axip_add=('192.0.2.7', 10093)), ports, (BOX,))[0],
                         [])
        with_conn = chk.check_partner(PARTNER, dict(base, noConnect=False), ports, (BOX,))[0]
        self.assertEqual({k for _f, k, _v in with_conn}, {'bbs_err_axip_host', 'bbs_err_axip_port'})

    def test_bbs_passes_the_switch(self):
        from bbs.bbs_main import BBS
        b = object.__new__(BBS)
        b._logTag = 'T: '
        b._pms_cfg = {'user': BOX}
        b._fwd_cfg = {PARTNER: dict(getNew_BBS_FWD_cfg(), dest_call=PARTNER, port_id=3, fwd_via_node=True)}
        b._port_handler = mock.Mock()
        b.start_autoFwd(PARTNER, force=True)
        conf = b._port_handler.start_SchedTask_man.call_args[0][0]
        self.assertIs(conf['via_node'], True)
        b._fwd_cfg[PARTNER]['fwd_via_node'] = False
        b.start_autoFwd(PARTNER, force=True)
        self.assertIs(b._port_handler.start_SchedTask_man.call_args[0][0]['via_node'], False)

    def test_partner_field_and_text(self):
        from gui.bbs_gui.bbs_settings import partner_model as pm
        self.assertIn('fwd_via_node', pm.BOOL_FIELDS)
        for lang in range(11):
            text = get_strTab('bbs_fwd_via_node', lang)
            self.assertTrue(text and text != 'bbs_fwd_via_node', lang)


if __name__ == '__main__':
    unittest.main()
