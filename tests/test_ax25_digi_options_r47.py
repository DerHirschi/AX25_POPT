"""
R47 digi (NETROM-104, DEV-NetRom/berichte/BEFUND_DIGI_L2_R46.md sections 6.4 and 7): TNN behaviour as options,
all as before by default, and the hunt findings F2/F3.
- L2 downlink_path 'entry': onward path = caller's first via + our entry + rest (no doubling); two callers whose
  shortened paths are equal: the second gets DM (L3)
- collision_ssid: onward address in use -> our entry with the next free SSID (not a port, not listed, not ours)
- S1b ssid_port_ui_only: connects only via the station call itself / the alias (port from MH), UI keeps SSID = port
- L5 ui_port_ssid: UI through the SSID port switch goes out with the receiving port as SSID of our entry
- L6 alias_any_ssid: the alias matches with every SSID
- F2: rule 'mh' checks the address on the MH port only; F3: routing digis do not count for parm_digi_max_links
Every option with a counter-check of the default. Calls are free inventions (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from digi_sim import DigiSim, CALL_A, CALL_C, decode
from gui.settings import digi_model
from cfg.default_config import getNew_digi_cfg

DIGI_2 = 'MD2DIG-2'
CALL_X, CALL_Y, CALL_W, CALL_Z = 'MD7XXX', 'MD7YYY', 'MD7WWW', 'MD7ZZZ'


class PathSim(DigiSim):
    """ A's path has digis before D: on air they repeat the answers of D back to A. Here A takes every frame
    D has repeated (our entry with H). A's frames go out as the digis before D have repeated them """

    def _frames(self, conn):
        out = DigiSim._frames(conn)
        if conn is self.a:
            for frame in out:
                for call in frame.via_calls:
                    if call.call_str == self.digi_call:
                        break
                    call.c_bit = True
                frame.encode_ax25frame(digi=True)       # digi=True: the H bits set here stay
        return out

    def _a_rx(self, raw):
        frame = decode(raw)
        self.a_rx_frames.append(frame)
        if self.a is None or self.a.closed or frame.to_call.call_str != CALL_A:
            return
        if [ca.call_str for ca in frame.via_calls] != list(reversed(self.a.via_calls)):
            return              # another path of A's call (the second caller in the collision test)
        if any(ca.c_bit and ca.call_str == self.digi_call for ca in frame.via_calls):
            self.a.handle_rx(frame)


def _sim(test, cls=DigiSim, **kw):
    sim = cls(**kw)
    test.addCleanup(sim.close)
    return sim


def _frame(from_call, vias, repeated_up_to='', flag='SABM'):
    frame = AX25Frame(dict(from_call_str=from_call, to_call_str=CALL_C, via_calls=list(vias),
                           digi_call=repeated_up_to))
    getattr(frame.ctl_byte, f'{flag}cByte')()
    frame.ctl_byte.pf = flag != 'UI'
    if flag == 'UI':
        frame.payload = b'hello'
    frame.encode_ax25frame()
    if repeated_up_to:
        frame.encode_ax25frame(digi=True)       # the first encode sets H up to that digi, this one keeps it
    return frame


def _send(sim, frame):
    sim.medium.radios['A'].send(bytes(frame.data_bytes))


def _outgoing(sim):
    return [ev[2] for ev in sim.events if ev[0] == 'outgoing']


def _first(sim, port, flag):
    return next((m for m in sim.mon(port) if m.endswith(' ' + flag)), '')


def _dms_to_a(sim):
    return [m for m in sim.mon('D1') if m.startswith(f'{CALL_C}>{CALL_A},') and m.endswith(' DM')]


def _path_a(sim, vias):
    sim.a.via_calls = list(vias)


class TestDownlinkPath(unittest.TestCase):

    def test_default_full_path(self):
        sim = _sim(self, PathSim, ports=(1, 2), digi_ssid=2)
        _path_a(sim, [CALL_X, CALL_Y, DIGI_2])
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        self.assertEqual(_first(sim, 'D2', 'SABM'), f'{CALL_A}>{CALL_C},{CALL_X}*,{CALL_Y}*,{DIGI_2}* SABM')

    def test_entry_first_via_and_own_entry(self):
        sim = _sim(self, PathSim, ports=(1, 2), digi_ssid=2, digi_cfg=dict(downlink_path='entry'))
        _path_a(sim, [CALL_X, CALL_Y, DIGI_2])
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        self.assertEqual(_first(sim, 'D2', 'SABM'), f'{CALL_A}>{CALL_C},{CALL_X}*,{DIGI_2}* SABM')
        # the caller's side keeps the caller's path (return path mirrored)
        self.assertTrue(any(m.startswith(f'{CALL_C}>{CALL_A},{DIGI_2}*,{CALL_Y},{CALL_X} ') for m in sim.mon('D1')))

    def test_entry_own_entry_first_rest_open_no_doubling(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, digi_cfg=dict(downlink_path='entry'), a_connects=False)
        _send(sim, _frame(CALL_A, [DIGI_2, CALL_Z]))
        sim.run_for(3)
        self.assertEqual(_outgoing(sim), [f'{CALL_C}:{CALL_A}:{CALL_Z}:{DIGI_2}'])
        self.assertEqual(_first(sim, 'D2', 'SABM'), f'{CALL_A}>{CALL_C},{DIGI_2}*,{CALL_Z} SABM')

    def test_entry_two_callers_same_short_path_dm(self):
        sim = _sim(self, PathSim, ports=(1, 2), digi_ssid=2, digi_cfg=dict(downlink_path='entry'))
        _path_a(sim, [CALL_X, CALL_Y, DIGI_2])
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        sim.events.clear()
        _send(sim, _frame(CALL_A, [CALL_X, CALL_W, DIGI_2], repeated_up_to=CALL_W))
        sim.run_for(5)
        self.assertEqual(_outgoing(sim), [])
        self.assertIn(f'{CALL_C}>{CALL_A},{DIGI_2}*,{CALL_W},{CALL_X} DM', sim.mon('D1'))
        self.assertTrue(sim.a_up() and sim.c_up())         # the first link stays

    def test_counter_check_full_two_callers_both_go_on(self):
        sim = _sim(self, PathSim, ports=(1, 2), digi_ssid=2)
        _path_a(sim, [CALL_X, CALL_Y, DIGI_2])
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        sim.events.clear()
        _send(sim, _frame(CALL_A, [CALL_X, CALL_W, DIGI_2], repeated_up_to=CALL_W))
        sim.run_for(5)
        self.assertEqual(_outgoing(sim), [f'{CALL_C}:{CALL_A}:{DIGI_2}:{CALL_W}:{CALL_X}'])


class TestCollisionSsid(unittest.TestCase):
    TAKEN = f'{CALL_C}:{CALL_A}:{DIGI_2}'

    def _taken(self, sim):
        first, _msg = sim.handler.connection_manager.new_outgoing_connection(
            dest_call=CALL_C, own_call=CALL_A, via_calls=[DIGI_2], port_id=2)
        self.assertEqual(first.uid, self.TAKEN)
        sim.events.clear()
        return first

    def test_next_free_ssid_link_up(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, digi_cfg=dict(collision_ssid=True))
        first = self._taken(sim)
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        # 1 and 2 are ports, 2 is the caller's entry: 3
        self.assertEqual(_outgoing(sim), [f'{CALL_C}:{CALL_A}:MD2DIG-3'])
        self.assertIn(f'{CALL_A}>{CALL_C},MD2DIG-3* SABM', sim.mon('D2'))
        self.assertIs(sim.ports[2].connections[self.TAKEN], first)
        self.assertEqual(sim.ports[1]._digi_frames.get('collision_ssid'), 1)
        self.assertFalse(sim.ports[1]._digi_frames.get('busy'))
        self.assertEqual(_dms_to_a(sim), [])
        digi = next(iter(sim.ports[1]._digi_connections.values()))
        self.assertEqual(digi.get_tx_conn().digi_call, 'MD2DIG-3')
        self.assertEqual(digi.get_rx_conn().digi_call, DIGI_2)
        # the caller's side still answers under the entry he used
        self.assertTrue(any(m.startswith(f'{CALL_C}>{CALL_A},{DIGI_2}* ') for m in sim.mon('D1')))

    def test_alias_ssid_of_same_base_skipped(self):
        # digi_alias MD2DIG-3 of the station MD2DIG: 3 is not free, the next one is 4 (AX25>NETROM-35)
        sim = _sim(self, ports=(1, 2), digi_ssid=2, digi_cfg=dict(collision_ssid=True, digi_alias='MD2DIG-3'))
        self._taken(sim)
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        self.assertEqual(_outgoing(sim), [f'{CALL_C}:{CALL_A}:MD2DIG-4'])

    def test_listed_ssids_skipped_none_free_dm(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2,
                   digi_cfg=dict(collision_ssid=True, digi_ssids=list(range(1, 16))))
        self._taken(sim)
        sim.run_for(15)
        self.assertEqual(_outgoing(sim), [])
        self.assertEqual(len(_dms_to_a(sim)), 1)
        self.assertGreaterEqual(sim.ports[1]._digi_frames.get('busy'), 1)

    def test_counter_check_default_dm(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2)
        self._taken(sim)
        sim.run_for(15)
        self.assertEqual(_outgoing(sim), [])
        self.assertEqual(len(_dms_to_a(sim)), 1)


class TestSsidPortUiOnly(unittest.TestCase):

    def test_connect_via_other_ssid_silent(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, digi_cfg=dict(ssid_port_ui_only=True))
        sim.run_for(10)
        self.assertEqual(_outgoing(sim), [])
        self.assertEqual(sim.mon('D1'), [])
        self.assertGreaterEqual(sim.ports[1]._digi_frames.get('foreign_ssid'), 1)

    def test_ui_keeps_ssid_port(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, digi_cfg=dict(ssid_port_ui_only=True), a_connects=False)
        sim.send_from_a('UI')
        sim.run_for(5)
        self.assertEqual(sim.mon('D2'), [f'{CALL_A}>{CALL_C},{DIGI_2}* UI'])

    def test_connect_via_station_call_port_from_mh(self):
        # MD2DIG itself (SSID 0): rule 'ssid' would take port 0; with the option the MH port (sim: port 1)
        sim = _sim(self, ports=(1, 2), digi_ssid=0, digi_cfg=dict(ssid_port_ui_only=True))
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        self.assertEqual(_outgoing(sim), [f'{CALL_C}:{CALL_A}:MD2DIG'])
        self.assertEqual(sim.events[[e[0] for e in sim.events].index('outgoing')][1], 1)

    def test_counter_check_default_ssid_is_port(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2)
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        self.assertEqual([e[1] for e in sim.events if e[0] == 'outgoing'], [2])


class TestUiPortSsid(unittest.TestCase):

    def test_ui_gets_receiving_port_as_ssid(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, digi_cfg=dict(ui_port_ssid=True), a_connects=False)
        sim.send_from_a('UI')
        sim.run_for(5)
        self.assertEqual(sim.mon('D2'), [f'{CALL_A}>{CALL_C},MD2DIG-1* UI'])

    def test_alias_unchanged(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, a_connects=False,
                   digi_cfg=dict(ui_port_ssid=True, digi_alias='MD9ALI-3'))
        sim.send_from_a('UI', vias=['MD9ALI-3'])
        sim.run_for(5)
        self.assertEqual(sim.mon('D1')[-1:], [f'{CALL_A}>{CALL_C},MD9ALI-3* UI'])

    def test_counter_check_default_ssid_stays(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, a_connects=False)
        sim.send_from_a('UI')
        sim.run_for(5)
        self.assertEqual(sim.mon('D2'), [f'{CALL_A}>{CALL_C},{DIGI_2}* UI'])


class TestAliasAnySsid(unittest.TestCase):

    def test_alias_other_ssid_connects(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, a_via=['MD9ALI-3'],
                   digi_cfg=dict(digi_alias='MD9ALI', alias_any_ssid=True))
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        self.assertEqual(_outgoing(sim), [f'{CALL_C}:{CALL_A}:MD9ALI-3'])

    def test_alias_with_station_base_left_to_s1(self):
        # alias MD2DIG-5 of the station MD2DIG: 'any SSID' would make every SSID ours - S1 decides (no port 7)
        sim = _sim(self, ports=(1, 2), digi_ssid=7, digi_cfg=dict(digi_alias='MD2DIG-5', alias_any_ssid=True))
        sim.run_for(10)
        self.assertEqual(_outgoing(sim), [])
        self.assertEqual(sim.ports[1]._digi_frames.get('foreign_ssid'), 1)

    def test_counter_check_default_exact(self):
        sim = _sim(self, ports=(1, 2), digi_ssid=2, a_via=['MD9ALI-3'], digi_cfg=dict(digi_alias='MD9ALI'))
        sim.run_for(20)
        self.assertEqual(_outgoing(sim), [])


class _MH:
    def __init__(self, port_id):
        self.port_id = port_id

    def mh_get_data_fm_call(self, call, port_id=-1):
        return SimpleNamespace(port_id=self.port_id) if self.port_id is not None else False


class TestMhRulePort(unittest.TestCase):
    """ F2: rule 'mh' - the address is checked on the MH port of the target (sim: the onward link takes port 1) """

    def _sim(self, taken_on, mh_port=1):
        sim = _sim(self, ports=(1, 2, 3), digi_ssid=2, digi_cfg=dict(tx_port_rule='mh'))
        if mh_port != 'none':
            sim.handler.get_MH = _MH(mh_port)
        sim.handler.connection_manager.new_outgoing_connection(
            dest_call=CALL_C, own_call=CALL_A, via_calls=[DIGI_2], port_id=taken_on)
        sim.events.clear()
        return sim

    def test_taken_on_other_port_goes_on(self):
        sim = self._sim(taken_on=3)
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
        self.assertEqual(len(_outgoing(sim)), 1)

    def test_counter_check_taken_on_mh_port_dm(self):
        sim = self._sim(taken_on=1)
        sim.run_for(15)
        self.assertEqual(_outgoing(sim), [])
        self.assertEqual(len(_dms_to_a(sim)), 1)

    def test_without_mh_list_every_port(self):
        sim = self._sim(taken_on=3, mh_port='none')
        sim.run_for(15)
        self.assertEqual(_outgoing(sim), [])
        self.assertEqual(len(_dms_to_a(sim)), 1)


class TestMaxLinksRoutingDigi(unittest.TestCase):
    """ F3: parm_digi_max_links counts the managed digis only """

    def _sim(self, route):
        sim = _sim(self, ports=(1, 2), digi_ssid=2)
        sim.ports[1]._port_cfg['parm_digi_max_links'] = 1
        sim.ports[1]._digi_connections['other'] = SimpleNamespace(
            _route=route, is_done=lambda: False, digi_crone=lambda: None, on_cleanup=lambda: None)
        return sim

    def test_routing_digi_not_counted(self):
        sim = self._sim(route={'port_id': 2})
        self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))

    def test_counter_check_managed_digi_counted(self):
        sim = self._sim(route={})
        sim.run_for(10)
        self.assertEqual(_outgoing(sim), [])
        self.assertEqual(len(_dms_to_a(sim)), 1)


class TestSettingsModel(unittest.TestCase):

    def test_defaults_as_before(self):
        cfg = getNew_digi_cfg()
        self.assertEqual(cfg['downlink_path'], 'full')
        for key in ('collision_ssid', 'ssid_port_ui_only', 'ui_port_ssid', 'alias_any_ssid'):
            self.assertIs(cfg[key], False)
        form = digi_model.form_from_cfg({})
        out, errors = digi_model.collect(form, {})
        self.assertEqual(errors, [])
        self.assertFalse(digi_model.is_changed(out, {}))

    def test_round_trip(self):
        form = digi_model.form_from_cfg({})
        form.update(downlink_path='entry', collision_ssid=True, alias_any_ssid=True)
        out, errors = digi_model.collect(form, {})
        self.assertEqual(errors, [])
        self.assertEqual(out['downlink_path'], 'entry')
        self.assertTrue(out['collision_ssid'] and out['alias_any_ssid'])
        self.assertTrue(digi_model.is_changed(out, {}))
        self.assertEqual(digi_model.form_from_cfg(out)['downlink_path'], 'entry')

    def test_odd_stored_path_is_full(self):
        self.assertEqual(digi_model.form_from_cfg({'downlink_path': 'x'})['downlink_path'], 'full')


if __name__ == '__main__':
    unittest.main()
