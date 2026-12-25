"""DEV-TNC T11: port type INTERN - a port pair in memory (no radio). Calls are free inventions (MD<n>xxx)."""
import threading
import time
import unittest
from unittest import mock
from unittest.mock import MagicMock

import cli  # noqa: F401  import order (circular imports in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from cfg.default_config import getNew_port_cfg, getNew_station_cfg
from cfg.popt_config import POPT_CFG

A, B = 7, 8
POPT_CALL, TNC_CALL = 'MD1POP', 'MD2TNC'


def port_cfg(port_id, peer, calls):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=port_id, parm_PortName=f'intern {port_id}', parm_PortTyp='INTERN',
               parm_PortParm=('', 0), parm_StationCalls=list(calls), parm_intern_peer=peer)
    return cfg


def frame(frm, to, via=(), ui=False):
    f = AX25Frame(dict(from_call_str=frm, to_call_str=to, via_calls=list(via)))
    if ui:
        f.ctl_byte.UIcByte()
        f.pid_byte.text()
        f.payload = b'beacon'
    else:
        f.ctl_byte.SABMcByte()
    f.encode_ax25frame()
    return f


class InternBase(unittest.TestCase):
    def setUp(self):
        stats = dict(POPT_CFG._config.get('stat_cfgs', {}))
        ports = dict(POPT_CFG._config.get('port_cfgs', {}))
        self.addCleanup(lambda: POPT_CFG._config.__setitem__('stat_cfgs', stats))
        self.addCleanup(lambda: POPT_CFG._config.__setitem__('port_cfgs', ports))
        for call in (POPT_CALL, TNC_CALL):
            st = getNew_station_cfg()
            st.update(stat_parm_Call=call, stat_parm_Name=call)
            POPT_CFG._config['stat_cfgs'][call] = st
        POPT_CFG._config['port_cfgs'][A] = port_cfg(A, B, [POPT_CALL])
        POPT_CFG._config['port_cfgs'][B] = port_cfg(B, A, [TNC_CALL])
        self.ports = {}
        handler = MagicMock()
        handler.is_running = True
        handler.get_routing_engine = lambda: None
        handler.get_port_by_index = lambda i: self.ports.get(i)
        handler.get_all_ports = lambda: dict(self.ports)
        from UserDB.UserDBmain import UserDB
        handler.userDB = UserDB()
        self.handler = handler

    def make(self, port_id):
        from ax25.ax25_ports.ax25Port_Intern import InternPort
        port = InternPort(port_id, self.handler)
        self.ports[port_id] = port
        self.addCleanup(port.close_device)
        return port


class TestWire(InternBase):
    def test_registered_and_virtual(self):
        from ax25.ax25_ports import AX25DeviceTAB
        from ax25.ax25_ports.ax25Port_Intern import InternPort
        self.assertIs(AX25DeviceTAB['INTERN'], InternPort)
        self.assertTrue(InternPort.is_virtual_port)

    def test_peer_key_is_a_port_default(self):
        """ the config loader keeps only known keys: without a default the pair was lost after a restart """
        self.assertEqual(getNew_port_cfg()['parm_intern_peer'], -1)

    def test_no_peer_does_not_start(self):
        POPT_CFG._config['port_cfgs'][A] = port_cfg(A, -1, [POPT_CALL])
        self.assertFalse(self.make(A).device_is_running)
        POPT_CFG._config['port_cfgs'][A] = port_cfg(A, 3, [POPT_CALL])     # port 3 is no INTERN port
        POPT_CFG._config['port_cfgs'][3] = dict(getNew_port_cfg(), parm_PortNr=3, parm_PortTyp='AXIP')
        self.assertFalse(self.make(A).device_is_running)

    def test_frame_crosses_and_ui_stays(self):
        a, b = self.make(A), self.make(B)
        self.assertTrue(a.device_is_running and b.device_is_running)
        sabm = frame(POPT_CALL, TNC_CALL)
        a._tx_device(sabm)
        got = b._rx()
        self.assertEqual(got.raw_data, bytes(sabm.data_bytes))
        a._tx_device(frame(POPT_CALL, 'ID', ui=True))
        self.assertIsNone(b._rx())
        self.assertEqual(a.ui_dropped, 1)

    def test_peer_down_frame_lost(self):
        a = self.make(A)
        a._tx_device(frame(POPT_CALL, TNC_CALL))
        self.assertEqual(a.tx_lost, 1)

    def test_queue_bounded(self):
        from ax25.ax25_ports import ax25Port_Intern as mod
        b = self.make(B)
        with mock.patch.object(mod, 'RX_QUEUE_MAX', 3):
            for i in range(5):
                b.intern_deliver(bytes([i]))
        self.assertEqual(b.rx_dropped, 2)
        self.assertEqual(b._rx().raw_data, b'\x02')


class TestRules(InternBase):
    def test_foreign_call_and_digi_path_get_dm(self):
        b = self.make(B)
        b.send_DM_frame = mock.Mock()
        with mock.patch('ax25.ax25_ports.ax25Port.AX25Port._rx_new_conn_handler', return_value=True) as base:
            self.assertTrue(b._rx_new_conn_handler(frame('MD9XYZ', TNC_CALL)))
            self.assertTrue(b._rx_new_conn_handler(frame(POPT_CALL, TNC_CALL, via=['MD3DIG'])))
            base.assert_not_called()
            self.assertTrue(b._rx_new_conn_handler(frame(POPT_CALL, TNC_CALL)))
            base.assert_called_once()
        self.assertEqual(b.send_DM_frame.call_count, 2)

    def test_emulator_client_call_is_accepted_on_the_popt_side(self):
        """ R23d: the client calls of the emulator are stations (CLI TNC) -> accepted on A ('-0' = no SSID);
        R24a: another SSID of an own call, or a call the program sets freely (hostmode I), gets DM """
        POPT_CFG._config['stat_cfgs'][TNC_CALL]['stat_parm_cli'] = 'TNC'
        a = self.make(A)
        a.send_DM_frame = mock.Mock()
        with mock.patch('ax25.ax25_ports.ax25Port.AX25Port._rx_new_conn_handler', return_value=True) as base:
            a._rx_new_conn_handler(frame(TNC_CALL, POPT_CALL))
            a._rx_new_conn_handler(frame(TNC_CALL + '-0', POPT_CALL))
            self.assertEqual(base.call_count, 2)
            a._rx_new_conn_handler(frame(TNC_CALL + '-3', POPT_CALL))
            a._rx_new_conn_handler(frame(POPT_CALL + '-7', TNC_CALL))
            a._rx_new_conn_handler(frame('MD7FRE', POPT_CALL))
            self.assertEqual(base.call_count, 2)
        self.assertEqual(a.send_DM_frame.call_count, 3)

    def test_no_digi(self):
        b = self.make(B)
        f = frame(POPT_CALL, 'MD5ZZZ', via=[TNC_CALL])
        self.assertFalse(b._rx_digi_handler(f))
        self.assertFalse(b._rx_routing_digi(f))


class TestLink(InternBase):
    def test_popt_station_connects_through_the_pair(self):
        """ A PoPT station on A connects the station on B: L2 comes up on both sides, no frame on air """
        a, b = self.make(A), self.make(B)
        for p in (a, b):
            p.set_block_incoming_conn(0)      # the core releases the ports after start
        threads = [threading.Thread(target=p.port_tasker, daemon=True) for p in (a, b)]
        for th in threads:
            th.start()
        try:
            conn = a.build_new_connection(own_call=POPT_CALL, dest_call=TNC_CALL, via_calls=[])
            self.assertTrue(conn)
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and not (b.connections and conn.l3_state_id == 5):
                time.sleep(0.05)
            self.assertEqual(conn.l3_state_id, 5)           # connected
            self.assertEqual(len(b.connections), 1)
            remote = list(b.connections.values())[0]
            self.assertEqual(remote.to_call_str, POPT_CALL)
        finally:
            for p in (a, b):
                p._loop_is_running = False
            for th in threads:
                th.join(5)


class TestSettingsModel(unittest.TestCase):
    def test_collect_and_show(self):
        from gui.settings.port_settings import model
        self.assertEqual(model.kind_of('INTERN'), 'intern')
        cfg = dict(getNew_port_cfg(), parm_PortNr=A)
        form = model.form_from_cfg(cfg) if hasattr(model, 'form_from_cfg') else {}
        form = dict(form, choice='INTERN', param1=str(B), stations=[])
        new, errors = model.collect(cfg, form)
        self.assertEqual([e for e in errors if e[0] == 'param1'], [])
        self.assertEqual((new['parm_intern_peer'], new['parm_PortParm'], new['parm_kiss_is_on']), (B, ('', 0), False))
        self.assertEqual(model.connection_values('intern', new), (str(B), ''))
        for bad in ('', 'x', str(A)):
            _new, errors = model.collect(cfg, dict(form, param1=bad))
            self.assertIn(('param1', 't2e_intern_err_peer', ()), errors, bad)

    def test_texts(self):
        from cfg.string_tab_tnc2emu import STR_TABLE_TNC2EMU
        from gui.settings.port_settings import model
        for key in model.PARAM_LABELS['intern'] + ('t2e_intern_err_peer',):
            if key:
                self.assertIn(key, STR_TABLE_TNC2EMU)

    def test_virtual_type_lists(self):
        from core.routing import port_model
        from gui.settings.port_settings import radio_ports
        from ax25.ax25_ports.tnc_emu.config import NOT_RADIO_TYPES
        self.assertIn('INTERN', port_model.VIRTUAL_PORT_TYPES)
        self.assertIn('INTERN', radio_ports.VIRTUAL_PORT_TYPES)
        from core.routing import config as routing_config
        from core.wizard import netrom_wizard
        self.assertIn('INTERN', routing_config.VIRTUAL_PORT_TYPES)
        self.assertIn('INTERN', netrom_wizard.VIRTUAL_PORT_TYPES)
        self.assertNotIn('INTERN', NOT_RADIO_TYPES)          # the emulator may use B as its radio port



class TestEmulatorChoice(unittest.TestCase):
    """ T11b: 'internal (no radio)' in the radio port list of the TNC2-EMU dialog """
    def setUp(self):
        from gui.settings.port_settings import tnc2emu_model as tm
        self.tm = tm

    def test_choice_parse_and_hints(self):
        tm = self.tm
        choices = tm.radio_port_choices({1: dict(parm_PortTyp='KISSTCP', parm_PortName='HF')}, 5, 'intern (ohne Funk)')
        self.assertEqual(choices, ['1: HF', 'INTERN: intern (ohne Funk)'])
        self.assertEqual(tm.parse_radio_choice(choices[-1]), tm.INTERN_RADIO)
        self.assertEqual(tm.match_choice(choices[-1], choices), choices[-1])
        only_intern = tm.radio_port_choices({}, 5, 'intern')
        self.assertEqual(tm.radio_hint(only_intern)[1], 't2e_hint_no_radio')
        self.assertEqual(tm.radio_hint(choices)[1], 't2e_hint_radio')
        self.assertEqual(tm.radio_hint(only_intern, only_intern[-1]), ('up', 't2e_hint_intern'))

    def test_collect_intern_gives_default_call(self):
        tm = self.tm
        form = dict(transport='tcp', tcp_bind='127.0.0.1', tcp_port='10096', channels='4', mycalls='',
                    radio_port='INTERN: intern', resync_timeout='0')
        cfg, errors = tm.collect(form, port_ids=(1,), own_id=5, whitelist_active=False)
        self.assertEqual(errors, [])
        self.assertEqual((cfg['radio_port'], cfg['mycalls']), (tm.INTERN_RADIO, ['TNC2']))

    def test_create_pair(self):
        tm = self.tm
        store = FakeStore({0: dict(parm_PortTyp='KISSTCP'), 5: dict(parm_PortTyp='TNC2-EMU')},
                          {'MD1POP': dict(stat_parm_cli='NODE'), 'TNC2': dict(stat_parm_cli='TNC')})
        parm = dict(radio_port=tm.INTERN_RADIO, mycalls=['TNC2'])
        self.assertEqual(tm.apply_mycalls(store, parm, getNew_station_cfg, dry_run=True), [])
        ids = tm.create_intern_pair(store, parm, 5, getNew_port_cfg, ('A', 'B'))
        self.assertEqual(ids, (1, 2))
        a, b = store.ports[1], store.ports[2]
        self.assertEqual((a['parm_PortTyp'], a['parm_intern_peer'], a['parm_StationCalls'], a['parm_PortName']),
                         ('INTERN', 2, ['MD1POP'], 'A'))
        self.assertEqual((b['parm_intern_peer'], b['parm_StationCalls']), (1, []))
        self.assertEqual((a['parm_baud'], b['parm_baud']), (tm.INTERN_BAUD, tm.INTERN_BAUD))
        self.assertEqual(parm['radio_port'], 2)
        self.assertEqual(tm.apply_mycalls(store, parm, getNew_station_cfg), [])
        self.assertEqual(store.ports[2]['parm_StationCalls'], ['TNC2'])

    def test_no_free_ports(self):
        tm = self.tm
        store = FakeStore({i: dict(parm_PortTyp='AXIP') for i in range(9)}, {})
        parm = dict(radio_port=tm.INTERN_RADIO, mycalls=['TNC2'])
        self.assertEqual(tm.apply_mycalls(store, parm, getNew_station_cfg, dry_run=True),
                         [('radio_port', 't2e_err_no_free_port', ())])
        self.assertIsNone(tm.create_intern_pair(store, parm, 5, getNew_port_cfg))


class FakeStore:
    def __init__(self, ports, stats):
        self.ports, self.stats = dict(ports), dict(stats)

    def get_port_CFGs(self):
        return dict(self.ports)

    def get_port_CFG_fm_id(self, port_id):
        return dict(self.ports.get(port_id, {}))

    def set_port_CFG_fm_id(self, port_id, cfg):
        self.ports[port_id] = dict(cfg)
        return True

    def get_stat_CFGs(self):
        return dict(self.stats)

    def set_stat_CFG_fm_conf(self, cfg):
        self.stats[cfg['stat_parm_Call']] = dict(cfg)
        return True

if __name__ == '__main__':
    unittest.main()
