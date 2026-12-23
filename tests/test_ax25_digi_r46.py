"""
R46 digi steps (DEV-NetRom DEV-NetRom/berichte/BEFUND_DIGI_L2_R46.md, decisions KOORDINATION), DEV-AX25.

S1 (B1): a digi station without SSID matched only by its base call: a via SSID that is neither in digi_ssids nor a
port is another device of that call - no DM, no digipeat (TNN 1.79 T5: silence), counted as foreign_ssid. Before:
DM (rule 'ssid', no port) or a second digipeat next to the real device. Simulation tests/digi_sim.py (A -> C via
PoPT's digi D), calls invented (MD<n>xxx).
S2 (B2, option off): station_ports_only - the digi works only on ports where its station is entered.
S3 (B3): UI_short_via default off - a UI through the managed digi keeps its path (AX.25, TNN T8).
S4 (B4): short_via_calls gone from defaults, schema, GUI and digi code (never had an effect; TNN T3).
S5 (B5): port key parm_digi_max_links (0 = no limit): one more SABM gets a DM, counted as busy.
"""
import unittest
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3.ax25Digi import digi_ssids
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.port_limits import PORT_LIMITS
from cfg.cfg_schema import find, validate
from cfg.default_config import getNew_digi_cfg, getNew_port_cfg
from digi_sim import DigiSim, CALL_A, CALL_C
from portgroup_sim import decode


def _foreign(sim):
    return sum(p.digi_snapshot()['frames'].get('foreign_ssid', 0) for p in sim.ports.values())


class TestS1ForeignSsid(unittest.TestCase):
    def test_ssid_without_port_is_silence_not_dm(self):
        """ BEFUND P1: SABM via MD2DIG-7, only port 1 - before a DM from PoPT """
        with DigiSim(digi_ssid=7) as sim:
            sim.run_for(30)
            self.assertEqual(sim.mon('D1'), [])
            self.assertEqual(sim.d_conns(), [])
            self.assertEqual(sim.digi_entries(), 0)
            self.assertGreaterEqual(_foreign(sim), 1)
            self.assertEqual(sim.ports[1].digi_snapshot()['frames'].get('no_port', 0), 0)

    def test_ssid_with_port_still_works(self):
        """ BEFUND P2: port 7 exists - the rule 'SSID = port' as before """
        with DigiSim(ports=(1, 7), digi_ssid=7) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.mon('D7'), [f'{CALL_A}>{CALL_C},MD2DIG-7* SABM'])
            self.assertEqual(_foreign(sim), 0)

    def test_station_call_itself_unchanged(self):
        """ SSID 0 is the station call exactly: still ours (DM when the rule finds no port, S11/D5) """
        with DigiSim(digi_ssid=0) as sim:
            sim.run_for(30)
            self.assertEqual(sim.mon('D1')[0], f'{CALL_C}>{CALL_A},MD2DIG* DM')
            self.assertEqual(_foreign(sim), 0)

    def test_listed_ssid_is_ours(self):
        """ digi_ssids [7]: ours even without port 7 (the rule finds no port: DM as for the station call) """
        with DigiSim(digi_ssid=7, digi_cfg=dict(digi_ssids=[7])) as sim:
            sim.run_for(30)
            self.assertEqual(sim.mon('D1')[0], f'{CALL_C}>{CALL_A},MD2DIG-7* DM')
            self.assertEqual(_foreign(sim), 0)

    def test_list_excludes_a_port_ssid(self):
        """ digi_ssids [1]: SSID 7 belongs to another device even though port 7 exists """
        with DigiSim(ports=(1, 7), digi_ssid=7, digi_cfg=dict(digi_ssids=[1])) as sim:
            sim.run_for(30)
            self.assertEqual(sim.mon('D1') + sim.mon('D7'), [])
            self.assertGreaterEqual(_foreign(sim), 1)

    def test_rule_rx_foreign_ssid_not_repeated(self):
        """ not only the rule 'ssid': with 'rx' PoPT used to digipeat next to the other device """
        with DigiSim(digi_ssid=5, digi_cfg=dict(tx_port_rule='rx')) as sim:
            sim.run_for(30)
            self.assertEqual(sim.mon('D1'), [])
        with DigiSim(digi_ssid=5, digi_cfg=dict(tx_port_rule='rx', digi_ssids=[5])) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.mon('D1')[0], f'{CALL_A}>{CALL_C},MD2DIG-5* SABM')

    def test_simple_digi_and_ui(self):
        for managed in (False, True):
            with DigiSim(digi_ssid=7, a_connects=False, digi_cfg=dict(managed_digi=managed)) as sim:
                sim.send_from_a('UI')
                sim.run_for(10)
                self.assertEqual(sim.mon('D1'), [], managed)
                self.assertEqual(_foreign(sim), 1, managed)
            with DigiSim(digi_ssid=7, a_connects=False, digi_cfg=dict(managed_digi=managed)) as sim:
                sim.send_from_a('SABM')
                sim.run_for(10)
                self.assertEqual(sim.mon('D1'), [], managed)
            with DigiSim(ports=(1, 7), digi_ssid=7, a_connects=False, digi_cfg=dict(managed_digi=managed)) as sim:
                sim.send_from_a('UI')
                sim.run_for(10)
                self.assertTrue(sim.mon('D1') or sim.mon('D7'), managed)


class TestAliasOfOwnBaseCall(unittest.TestCase):
    """ NETROM>AX25-37 NIT: digi_alias MD2DIG-5 of the station MD2DIG (no port 5) is the alias, not a foreign SSID """

    def test_alias_with_own_base_call(self):
        with DigiSim(digi_ssid=5, digi_cfg=dict(digi_alias='MD2DIG-5')) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.mon('D1')[0], f'{CALL_A}>{CALL_C},MD2DIG-5* SABM')     # alias: receiving port
            self.assertEqual(_foreign(sim), 0)


class TestDigiSsidsValue(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(digi_ssids({}), ())
        self.assertEqual(digi_ssids(None), ())
        self.assertEqual(digi_ssids(dict(digi_ssids=[7, 1, 7])), (1, 7))
        self.assertEqual(digi_ssids(dict(digi_ssids='2, 3 kaputt')), (2, 3))
        self.assertEqual(digi_ssids(dict(digi_ssids=[0, 16, -1, True, None, 'x', '4'])), (4,))
        self.assertEqual(digi_ssids(dict(digi_ssids=5)), ())

    def test_default_and_schema(self):
        self.assertEqual(getNew_digi_cfg()['digi_ssids'], [])
        ok, value, _err = validate('digi_cfg.MD2DIG.digi_ssids', [1, 7])
        self.assertTrue(ok)
        self.assertEqual(value, [1, 7])
        self.assertFalse(validate('digi_cfg.MD2DIG.digi_ssids', [16])[0])
        self.assertFalse(validate('digi_cfg.MD2DIG.digi_ssids', 7)[0])


def _ports_of_station(calls):
    return mock.patch.object(port_mod.POPT_CFG, 'get_stationCalls_fm_port', lambda pid: list(calls))


class TestS2StationPortsOnly(unittest.TestCase):
    def test_off_by_default_every_port(self):
        self.assertIs(getNew_digi_cfg()['station_ports_only'], False)
        with DigiSim() as sim:                                  # sim: no station on any port
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))

    def test_on_and_station_not_on_this_port(self):
        with DigiSim(digi_cfg=dict(station_ports_only=True)) as sim, _ports_of_station(['MD9XXX']):
            sim.run_for(30)
            self.assertEqual(sim.mon('D1'), [])
            self.assertGreaterEqual(sim.ports[1].digi_snapshot()['frames']['other_port'], 1)

    def test_on_and_station_on_this_port(self):
        for calls in (['MD2DIG'], ['MD2DIG-3'], ['md2dig']):
            with DigiSim(digi_cfg=dict(station_ports_only=True)) as sim, _ports_of_station(calls):
                self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60), calls)

    def test_alias_counts_for_its_station(self):
        cfg = dict(station_ports_only=True, digi_alias='MD7ALI')
        with DigiSim(digi_cfg=cfg, a_via=['MD7ALI']) as sim, _ports_of_station(['MD2DIG']):
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        with DigiSim(digi_cfg=cfg, a_via=['MD7ALI']) as sim, _ports_of_station(['MD7ALI']):
            sim.run_for(30)
            self.assertEqual(sim.mon('D1'), [])                 # the alias itself is no station

    def test_lookup_error_fails_closed(self):
        def broken(pid):
            raise RuntimeError('cfg')
        with DigiSim(digi_cfg=dict(station_ports_only=True)) as sim, \
                mock.patch.object(port_mod.POPT_CFG, 'get_stationCalls_fm_port', broken):
            sim.run_for(20)
            self.assertEqual(sim.mon('D1'), [])


def _repeated_by(sim, digi):
    """ every frame of A goes out as if the foreign digi had repeated it already (H bit of its entry): the
        encoder of A's link sets no H bit of its own """
    radio = sim.medium.radios['A']
    send = radio.send

    def send_repeated(raw):
        frame = decode(raw)
        if any(c.call_str == digi for c in frame.via_calls):
            frame.digi_check_and_encode(call=digi, h_bit_enc=True)
            raw = bytes(frame.data_bytes)
        send(raw)
    radio.send = send_repeated


def _ui_through(sim, vias):
    frame = AX25Frame(dict(from_call_str=CALL_A, to_call_str=CALL_C, via_calls=list(vias)))
    frame.ctl_byte.UIcByte()
    frame.pid_byte.text()
    frame.payload = b'hello'
    frame.encode_ax25frame()
    _repeated_by(sim, 'MD9XXX')
    sim.medium.radios['A'].send(bytes(frame.data_bytes))
    sim.run_for(10)
    return sim.mon('D1')


class TestS3UiKeepsItsPath(unittest.TestCase):
    """ BEFUND P4 / TNN T8: UI 'MD9XXX*,MD2DIG-1,MD8YYY' through the managed digi """

    def test_default_keeps_the_path(self):
        self.assertIs(getNew_digi_cfg()['UI_short_via'], False)
        with DigiSim(a_connects=False) as sim:
            self.assertEqual(_ui_through(sim, ['MD9XXX', 'MD2DIG-1', 'MD8YYY']),
                             [f'{CALL_A}>{CALL_C},MD9XXX*,MD2DIG-1*,MD8YYY UI'])

    def test_switch_on_still_shortens(self):
        """ stored configs keep their value: True shortens as before """
        with DigiSim(a_connects=False, digi_cfg=dict(UI_short_via=True)) as sim:
            self.assertEqual(_ui_through(sim, ['MD9XXX', 'MD2DIG-1', 'MD8YYY']),
                             [f'{CALL_A}>{CALL_C},MD2DIG-1*,MD8YYY UI'])

    def test_key_missing_keeps_the_path(self):
        cfg = getNew_digi_cfg()
        del cfg['UI_short_via']
        with DigiSim(a_connects=False) as sim:
            sim.cfg['MD2DIG'] = dict(cfg, digi_enabled=True)
            self.assertEqual(_ui_through(sim, ['MD9XXX', 'MD2DIG-1']), [f'{CALL_A}>{CALL_C},MD9XXX*,MD2DIG-1* UI'])


class TestS4ShortViaCallsGone(unittest.TestCase):
    def test_key_gone(self):
        from gui.settings import digi_model
        self.assertNotIn('short_via_calls', getNew_digi_cfg())
        self.assertNotIn('short_via_calls', digi_model.BOOL_KEYS)
        self.assertIsNone(find('digi_cfg.MD2DIG.short_via_calls'))

    def test_old_config_with_the_key_keeps_the_full_path(self):
        """ BEFUND P5 / TNN T3: the onward link keeps the path, also with a stored True """
        with DigiSim(a_via=['MD9XXX', 'MD2DIG-1'], digi_cfg=dict(short_via_calls=True)) as sim:
            _repeated_by(sim, 'MD9XXX')
            # only the onward SABM: the answer back to A would need MD9XXX itself (not in the simulation)
            self.assertTrue(sim.run_until(lambda: sim.mon('D1'), max_s=60))
            self.assertEqual(sim.mon('D1')[0], f'{CALL_A}>{CALL_C},MD9XXX*,MD2DIG-1* SABM')


class _Busy:
    def is_done(self):
        return False

    def digi_crone(self):
        pass

    def digi_rx_handle(self, frame):
        pass


class TestS5MaxDigiLinks(unittest.TestCase):
    def test_default_no_limit(self):
        self.assertEqual(getNew_port_cfg()['parm_digi_max_links'], 0)
        self.assertEqual(PORT_LIMITS['parm_digi_max_links'], (0, 100))
        with DigiSim() as sim:
            for n in range(5):
                sim.ports[1]._digi_connections[f'other{n}'] = _Busy()
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))

    def test_limit_reached_dm_to_caller(self):
        with DigiSim() as sim:
            port = sim.ports[1]
            port._port_cfg['parm_digi_max_links'] = 2
            port._digi_connections['other1'] = _Busy()
            port._digi_connections['other2'] = _Busy()
            sim.run_for(30)
            mon = sim.mon('D1')
            self.assertEqual(mon[0], f'{CALL_C}>{CALL_A},MD2DIG-1* DM')
            self.assertFalse([m for m in mon if m.endswith('SABM')])          # nothing to C
            self.assertGreaterEqual(port.digi_snapshot()['frames']['busy'], 1)
            self.assertFalse(sim.a_up())
            self.assertEqual(set(port._digi_connections), {'other1', 'other2'})

    def test_limit_reached_no_dm_when_switched_off(self):
        """ NETROM>AX25-39 NIT: digi_dm_on_fail off - silent like S10 and L3, still counted """
        with DigiSim(digi_cfg=dict(digi_dm_on_fail=False)) as sim:
            port = sim.ports[1]
            port._port_cfg['parm_digi_max_links'] = 1
            port._digi_connections['other1'] = _Busy()
            sim.run_for(30)
            self.assertEqual(sim.mon('D1'), [])
            self.assertGreaterEqual(port.digi_snapshot()['frames']['busy'], 1)

    def test_below_the_limit_works(self):
        with DigiSim() as sim:
            sim.ports[1]._port_cfg['parm_digi_max_links'] = 2
            sim.ports[1]._digi_connections['other1'] = _Busy()
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))

    def test_broken_value_no_limit(self):
        with DigiSim() as sim:
            sim.ports[1]._port_cfg['parm_digi_max_links'] = 'kaputt'
            sim.ports[1]._digi_connections['other1'] = _Busy()
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))

    def test_schema(self):
        self.assertTrue(validate('port_cfgs.1.parm_digi_max_links', 10)[0])
        self.assertFalse(validate('port_cfgs.1.parm_digi_max_links', 101)[0])


if __name__ == '__main__':
    unittest.main()
