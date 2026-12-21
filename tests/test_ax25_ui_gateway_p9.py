"""
PRIO 9 L3 (2) (DEV-AX25): UI gateway ALIAS-n like TNN gateway_ui (l2misc.c), port switch parm_ui_gateway (off).

Real AX25Port objects of node D (tests/node_e2e_sim.py, mode 'route', ports 0 and 1): the frame goes through the
real AX25Port.rx_handler of the receiving port, the copy through the real digi buffer and _tx_handler of the
sending port onto the simulated channel; what goes out is decoded again.
"""
import unittest
from unittest import mock

from node_e2e_sim import NodeSim
from portgroup_sim import decode

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports import ax25Port as port_mod
from cfg.default_config import getNew_port_cfg
from cfg.popt_config import POPT_CFG

ALIAS = 'MDNODE'
BBS = 'MD5BBS'


def _ui(vias, to_call='MAIL', text=b'MD5BBS has mail for MD1AAA', pid=0xF0, from_call=BBS):
    frame = AX25Frame(dict(from_call_str=from_call, to_call_str=to_call, via_calls=list(vias)))
    frame.ctl_byte.UIcByte()
    frame.pid_byte.decode(pid)
    frame.ctl_byte.cmd, frame.ctl_byte.pf = True, False
    frame.payload = text
    frame.encode_ax25frame()
    return decode(bytes(frame.data_bytes))


class _Base(unittest.TestCase):
    def setUp(self):
        port_mod._ui_gateway_seen.clear()
        self.sim = NodeSim(mode='route', ports=(0, 1, 2))
        self.addCleanup(self.sim.close)
        self.sim.engine.alias = ALIAS
        self.sim.engine.ui_axip_targets = lambda port_id: [('192.0.2.1', 10093), ('192.0.2.2', 10094)]
        self.out = {pid: [] for pid in self.sim.ports}
        for pid, port in self.sim.ports.items():
            port._port_cfg['parm_ui_gateway'] = True
            port.tx_out = lambda frame, ch=0, pid=pid: self.out[pid].append(
                (decode(bytes(frame.data_bytes)), tuple(getattr(frame, 'axip_add', ('', 0)))))

    def rx(self, frame, port_id=0):
        taken = self.sim.ports[port_id].rx_handler(frame)
        self.flush()
        return taken

    def flush(self):
        """ the sending ports' real TX path (wait after RX passed) """
        self.sim.clock.now += 10
        for port in self.sim.ports.values():
            port._digi_TXD = port._TXD = 0.0
            while port._tx_handler():
                pass

    def sent(self, port_id):
        return [frame for frame, _addr in self.out[port_id]]


class TestGateway(_Base):
    def test_mail_beacon_to_port_n(self):
        self.assertTrue(self.rx(_ui([f'{ALIAS}-1'])))
        frames = self.sent(1)
        self.assertEqual(len(frames), 1)
        frame = frames[0]
        self.assertEqual((frame.from_call.call_str, frame.to_call.call_str, bytes(frame.payload)),
                         (BBS, 'MAIL', b'MD5BBS has mail for MD1AAA'))
        self.assertEqual(frame.ctl_byte.flag, 'UI')
        self.assertEqual(int(frame.pid_byte.hex), 0xF0)
        # the alias carries the receiving port (0) as SSID and the H bit: an F6FBB box answers via ALIAS-0
        self.assertEqual([(ca.call_str, ca.c_bit) for ca in frame.via_calls], [(ALIAS, True)])
        self.assertEqual((self.sent(0), self.sent(2)), ([], []))
        # repeated for others: digi traffic of port 1 (GUI>AX25-11: own DM answers are not)
        frames = self.sim.ports[1].digi_snapshot()['frames']
        self.assertEqual((frames['rx'], frames['tx'], frames['ui'], frames.get('answer', 0)), (1, 1, 1, 0))

    def test_ssid_of_the_receiving_port_and_further_digis(self):
        self.assertTrue(self.rx(_ui([f'{ALIAS}-2', 'MD7DGI']), port_id=1))
        frame, = self.sent(2)
        self.assertEqual([(ca.call_str, ca.c_bit) for ca in frame.via_calls], [(f'{ALIAS}-1', True), ('MD7DGI', False)])

    def test_answer_finds_the_way_back(self):
        self.rx(_ui([f'{ALIAS}-1']))
        answer = _ui([f'{ALIAS}-0'], to_call=BBS, from_call='MD1AAA', text=b'answer')
        self.assertTrue(self.rx(answer, port_id=1))
        frame, = self.sent(0)
        self.assertEqual((frame.to_call.call_str, frame.via_calls[0].call_str), (BBS, f'{ALIAS}-1'))

    def test_never_on_the_receiving_port(self):
        self.assertTrue(self.rx(_ui([f'{ALIAS}-0'])))
        self.assertEqual(sum(len(v) for v in self.out.values()), 0)

    def test_only_pid_f0(self):
        self.assertTrue(self.rx(_ui([f'{ALIAS}-1'], pid=0xCF)))
        self.assertEqual(self.sent(1), [])

    def test_no_such_port(self):
        self.assertTrue(self.rx(_ui([f'{ALIAS}-9'])))
        self.assertEqual(sum(len(v) for v in self.out.values()), 0)
        self.assertEqual(self.sim.ports[0]._ui_gateway_refused(_ui([f'{ALIAS}-9']), 9), 'no such port')

    def test_our_own_frame_is_not_taken_again(self):
        self.rx(_ui([f'{ALIAS}-1']))
        frame, = self.sent(1)
        port_mod._ui_gateway_seen.clear()
        self.assertFalse(self.sim.ports[1]._rx_ui_gateway(frame))        # H bit set: not for the gateway

    def test_same_beacon_once_in_30_s(self):
        self.rx(_ui([f'{ALIAS}-1']))
        self.rx(_ui([f'{ALIAS}-1']), port_id=2)                         # heard on another port as well
        self.assertEqual(len(self.sent(1)), 1)
        self.sim.clock.now += port_mod.UI_GATEWAY_DUPE_S
        self.rx(_ui([f'{ALIAS}-1']))
        self.assertEqual(len(self.sent(1)), 2)

    def test_axip_port_n_goes_to_its_routing_links(self):
        target = self.sim.ports[1]
        target.port_typ = 'AXIP'
        self.rx(_ui([f'{ALIAS}-1']))
        self.assertEqual(sorted(addr for _f, addr in self.out[1]), [('192.0.2.1', 10093), ('192.0.2.2', 10094)])


class TestOff(_Base):
    def test_factory_default_off(self):
        self.assertFalse(getNew_port_cfg()['parm_ui_gateway'])

    def test_receiving_port_off(self):
        self.sim.ports[0]._port_cfg['parm_ui_gateway'] = False
        self.assertFalse(self.rx(_ui([f'{ALIAS}-1'])))
        self.assertEqual(self.sent(1), [])

    def test_sending_port_off(self):
        self.sim.ports[1]._port_cfg['parm_ui_gateway'] = False
        self.assertTrue(self.rx(_ui([f'{ALIAS}-1'])))
        self.assertEqual(self.sent(1), [])
        self.assertEqual(self.sim.ports[0]._ui_gateway_refused(_ui([f'{ALIAS}-1']), 1), 'UI gateway off on that port')

    def test_routing_off(self):
        self.sim.engine.enabled = False
        self.assertFalse(self.rx(_ui([f'{ALIAS}-1'])))
        self.assertEqual(self.sent(1), [])

    def test_alias_that_is_a_popt_digi_stays_with_the_digi(self):
        with mock.patch.object(POPT_CFG, 'get_digi_is_enabled', side_effect=lambda call: call == ALIAS):
            self.assertFalse(self.sim.ports[0]._rx_ui_gateway(_ui([f'{ALIAS}-1'])))

    def test_alias_that_is_an_own_station_stays_with_it(self):
        real = POPT_CFG.get_stat_CFG_fm_call
        with mock.patch.object(POPT_CFG, 'get_stat_CFG_fm_call',
                               side_effect=lambda call: {'stat_parm_Call': call} if call == ALIAS else real(call)):
            self.assertFalse(self.sim.ports[0]._rx_ui_gateway(_ui([f'{ALIAS}-1'])))

    def test_other_call(self):
        self.assertFalse(self.rx(_ui(['MD7DGI-1'])))
        self.assertEqual(self.sent(1), [])


class TestPortWindow(unittest.TestCase):
    def test_field(self):
        from gui.settings.port_settings import protocol_model
        cfg = getNew_port_cfg()
        form = protocol_model.form_of(cfg)
        self.assertFalse(form['ui_gateway'])
        new, errors = {}, []
        form['ui_gateway'] = True
        protocol_model.apply_to_cfg(new, cfg, form, errors)
        self.assertEqual((new, errors), (dict(parm_ui_gateway=True), []))

    def test_schema_and_texts(self):
        from cfg import cfg_schema
        from cfg.string_tab_tnc2emu import STR_TABLE_TNC2EMU
        entry = cfg_schema.find('port_cfgs.0.parm_ui_gateway')
        self.assertEqual((entry['type'], entry['restart'], entry['remote']), ('bool', True, False))
        for key in ('t2e_grp_gateway', 't2e_ui_gateway', 't2e_ui_gateway_tip'):
            self.assertEqual(len(STR_TABLE_TNC2EMU[key]), 11)
            self.assertTrue(all(STR_TABLE_TNC2EMU[key]), key)


if __name__ == '__main__':
    unittest.main()
