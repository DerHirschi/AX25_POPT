""" Converse as an own station (PRIO 55, CONVERSE>KOORDINATION-58), with PoPT's real code on D
(tests/node_e2e_sim.py: real port receive/send path, AX25Conn with its station config and CLI, real
ConnectionManager and POPT_CFG; only the radio channel and the stations A and C are simulated).
D's station MD2DIG has the station type CONV; A connects to it. Calls are invented (MD<n>xxx). """
import unittest
from unittest import mock

import cli
from cfg.constant import CLI_TYP_CONVERSE
from cfg.converse_cfg import getNew_converse_cfg, normalize_converse_cfg
from cfg.popt_config import POPT_CFG
from cli.LocalConverse import LocalConverse
from cli.cli_frontends.cliConv import ConverseStationCLI
from node_e2e_sim import CALL_A, CALL_C, NodeSim, STATION

HOST_A = b'/\xff\x80HOST md1aaa 3.14t Admpun\r'


class _Sim:
    """ NodeSim whose station is a converse station; D's converse is a real LocalConverse """

    def __init__(self, converse=None, cli_opt=True, mode='node', **kw):
        self.sim = NodeSim(mode=mode, **kw)
        self.sim.cfg['stat_cfgs'][STATION]['stat_parm_cli'] = CLI_TYP_CONVERSE
        self.sim.cfg['converse'] = normalize_converse_cfg(dict(getNew_converse_cfg(), **(converse or {})))
        # Never write the config file: a learned partner name is stored (LocalConverse._store ->
        # request_save) and would land in data/popt_cfg.popt of the current directory, where later
        # test runs read it (U2 review: test_converse_local red after this test ran in the worktree).
        self.patches = [mock.patch.object(POPT_CFG, 'request_save', return_value=True),
                        mock.patch.object(POPT_CFG, 'save_MAIN_CFG_to_file', return_value=None)]
        # cli_opt False: an older PoPT without the CONV entry (patch.dict restores it afterwards)
        if not cli_opt:
            self.patches.append(mock.patch.dict(cli.CLI_OPT))
        for p in self.patches:
            p.start()
        if not cli_opt:
            del cli.CLI_OPT[CLI_TYP_CONVERSE]
        self.lc = LocalConverse(self.sim.handler, clock=self.sim.clock)
        self.sim.handler.get_loConverse.return_value = self.lc
        self._next_tick = 0.0

    def close(self):
        for p in self.patches:
            p.stop()
        self.sim.close()

    def step(self):
        self.sim.step()
        if self.sim.clock.now >= self._next_tick:
            self._next_tick = self.sim.clock.now + 1.0
            self.lc.tick()

    def run_until(self, cond, max_s=120.0):
        end = self.sim.clock.now + max_s
        while not cond():
            if self.sim.clock.now >= end:
                return False
            self.step()
        return True

    def run_for(self, seconds):
        end = self.sim.clock.now + seconds
        while self.sim.clock.now < end:
            self.step()

    def send_a(self, data: bytes):
        self.sim.a.tx_raw += data

    def a_text(self) -> str:
        return self.sim.a_text()


class TestConverseStation(unittest.TestCase):

    def setUp(self):
        self.s = None

    def tearDown(self):
        if self.s is not None:
            self.s.close()

    def open(self, **kw):
        self.s = _Sim(**kw)
        return self.s

    def _clean_end(self, s):
        self.assertTrue(s.run_until(lambda: s.sim.a.closed and not s.sim.d_conns(), max_s=300),
                        f'left on D: {[(c.uid, c.l3_state_id) for c in s.sim.d_conns()]}')
        self.assertEqual(s.sim.manager.get_all_connections(), {})
        self.assertEqual(s.sim.errors.lines, [])

    def test_station_type_is_offered(self):
        """ CLI_OPT (station types of the station tab and the connection) has CONV """
        self.assertIs(cli.CLI_OPT[CLI_TYP_CONVERSE], ConverseStationCLI)

    def test_user_lands_in_the_converse(self):
        s = self.open()
        self.assertTrue(s.run_until(s.sim.a_up, max_s=60))
        self.assertTrue(s.run_until(lambda: 'Converse' in s.a_text() or 'conversd' in s.a_text(), max_s=30))
        conn = s.sim.d_conns()[0]
        self.assertIsInstance(conn.cli, ConverseStationCLI)
        self.assertTrue(s.lc.is_participant(conn))
        self.assertEqual([u['call'] for u in s.lc.engine.snapshot()['users']], [CALL_A])
        self.assertNotIn('>', s.a_text().rstrip()[-1:])                # no node prompt
        s.send_a(b'/who\r')
        self.assertTrue(s.run_until(lambda: CALL_A.lower() in s.a_text().lower().split('who', 1)[-1], max_s=30))
        s.send_a(b'/quit\r')
        self.assertTrue(s.run_until(lambda: 'Converse session terminated' in s.a_text(), max_s=30))
        self._clean_end(s)
        self.assertEqual(s.lc.engine.user_count(), 0)

    def test_kicked_user_is_disconnected(self):
        """ Converse hunt R42 round 2 (TNN on TEST03): after kick_user (converse window) the user of a
        converse station hung - every line swallowed, no /quit answer, no disconnect. Now its CLI ends
        the session like /quit: 'terminated', then the station disconnects """
        s = self.open()
        self.assertTrue(s.run_until(lambda: s.sim.a_up() and s.lc.engine.user_count() == 1, max_s=60))
        self.assertEqual(s.lc.kick_user(CALL_A, 'test', who='MD9OPR'), (True, 'kicked'))
        self.assertTrue(s.run_until(lambda: 'You were removed' in s.a_text(), max_s=30))
        self.assertTrue(s.run_until(lambda: 'Converse session terminated' in s.a_text(), max_s=30))
        self._clean_end(s)
        self.assertEqual(s.lc.engine.user_count(), 0)

    def test_user_disconnects_in_the_converse(self):
        """ A clean DISC from A. A must have our UA first: the user is in as soon as D took the SABM,
        and a disconnect while A still waits for the UA ends A without a DISC (then D only learns it
        from the link failure, see test_user_vanishes_without_a_word) """
        s = self.open()
        self.assertTrue(s.run_until(lambda: s.sim.a_up() and s.lc.engine.user_count() == 1, max_s=60))
        s.sim.a.conn_disco()
        self._clean_end(s)
        self.assertEqual(s.lc.engine.user_count(), 0)

    def test_user_vanishes_without_a_word(self):
        """ A is gone without a DISC (switched off): D polls N2 times, then resets the link with
        SABM N2 times (R41b, keeps the data), then ends; the converse user is logged out with it """
        s = self.open()
        self.assertTrue(s.run_until(lambda: s.sim.a_up() and s.lc.engine.user_count() == 1, max_s=60))
        s.sim.a.closed = True                           # no frame from A any more, none taken
        self.assertTrue(s.run_until(lambda: not s.sim.d_conns(), max_s=1800),
                        f'left on D: {[(c.uid, c.l3_state_id) for c in s.sim.d_conns()]}')
        self.assertEqual(s.sim.manager.get_all_connections(), {})
        self.assertEqual(s.sim.errors.lines, [])
        self.assertEqual(s.lc.engine.user_count(), 0)

    def test_host_partner_gets_a_host_link(self):
        """ A is a partner ('accept' on port 0) and talks like TNN: 'convers', then /..HOST at once """
        s = self.open(converse=dict(host_enabled=True, hostname='md2dig', host_links=[
            dict(name='md1aaa', call=CALL_A, mode='accept', port_id=0)]))
        self.assertTrue(s.run_until(s.sim.a_up, max_s=60))
        s.send_a(b'convers\r' + HOST_A)
        self.assertTrue(s.run_until(lambda: [r['state'] for r in s.lc.link_rows()] == ['up'], max_s=60))
        self.assertEqual(s.lc.engine.user_count(), 0)                   # never a user
        self.assertTrue(s.run_until(lambda: b'/\xff\x80HOST md2dig ' in bytes(s.sim.a.rx_data), max_s=30))
        self.assertNotIn('Converse', s.a_text())                        # no C-text for a host
        s.sim.a.conn_disco()
        self._clean_end(s)
        self.assertEqual([r['state'] for r in s.lc.link_rows()], ['idle'])

    def test_without_cli_opt_entry_it_stays_silent(self):
        """ An older PoPT (no CONV in CLI_OPT): the station has no CLI, nothing breaks """
        s = self.open(cli_opt=False)
        self.assertTrue(s.run_until(s.sim.a_up, max_s=60))
        s.run_for(5)
        self.assertEqual(s.lc.engine.user_count(), 0)
        s.sim.a.conn_disco()
        self._clean_end(s)


class TestDialFromTheStation(unittest.TestCase):
    """ station_call set: the host link to C is dialed from the converse station (real outgoing path) """

    def test_dials_from_the_station_call(self):
        s = _Sim(converse=dict(host_enabled=True, station_call=STATION, host_links=[
            dict(name='md3ccc', call=CALL_C, mode='l2', port_id=0)]), mode='node')
        try:
            self.assertEqual(s.lc._own_call(), STATION)
            self.assertTrue(s.run_until(s.sim.c_up, max_s=120))
            self.assertEqual(s.sim.c_seen_path, (STATION, []))
            self.assertTrue(s.run_until(lambda: b'convers\r' in bytes(s.sim.c.rx_data), max_s=60))
            self.assertEqual(s.lc.conditions(), [])
            self.assertEqual(s.sim.errors.lines, [])
        finally:
            s.close()



    def test_station_not_usable_is_never_silent(self):
        links = [dict(name='md3ccc', call=CALL_C, mode='l2', port_id=0)]
        # mode 'node': A only connects to the station, so C hears nothing unless D dials it
        s = _Sim(converse=dict(host_enabled=True, station_call='MD9XXX', host_links=links), mode='node')
        try:
            self.assertEqual(s.lc._own_call(), '')                      # never quietly the node call
            self.assertEqual([c['key'] for c in s.lc.conditions()], ['station_missing'])
            s.run_for(30)
            self.assertIsNone(s.sim.c)                                  # nothing dialed
            self.assertEqual(s.lc.link_rows()[0]['reason'], 'no converse station')
            s.sim.cfg['converse']['station_call'] = STATION
            s.sim.cfg['port_cfgs'][0]['parm_StationCalls'] = []
            s.lc.reload_cfg()
            self.assertEqual([c['key'] for c in s.lc.conditions()], ['station_no_port'])
            self.assertEqual(s.lc.host_status()['own_call'], '')
        finally:
            s.close()


class TestOverNetRom(unittest.TestCase):
    """ A NET/ROM L4 session to the converse station: real NetRomL4Session with its own _init_cli and
    start_cli (l4_session unchanged); circuit and routing engine are the stand-ins of
    tests/test_routing_l4_converse.py """

    def setUp(self):
        from tests import test_routing_l4_converse as t4
        self.t4 = t4
        self.eng, self.popt, self.lc = t4.setup()
        stat = {'stat_parm_Call': 'MD1CNV', 'stat_parm_cli': CLI_TYP_CONVERSE}
        p = mock.patch.object(t4.l4mod.POPT_CFG, 'get_stat_CFG_fm_call', return_value=stat)
        p.start()
        self.addCleanup(p.stop)

    def test_user_over_l4(self):
        s = self.t4.session(self.popt, 'MD7USR', real_cli=True)
        self.assertIsInstance(s.cli, ConverseStationCLI)
        self.assertFalse(self.lc.is_participant(s))         # nothing before the CLI starts
        s.start_cli()
        self.assertTrue(self.lc.is_participant(s))
        self.assertEqual(s.cli_type, CLI_TYP_CONVERSE)

    def test_partner_over_l4_is_a_host_link(self):
        from cli.cli_frontends.cliConvLink import ConverseLinkCLI
        s = self.t4.session(self.popt, 'MD2NOD-2', real_cli=True)       # partner md2nod, from its node
        s.start_cli()
        self.assertIsInstance(s.cli, ConverseLinkCLI)
        self.assertFalse(self.lc.is_participant(s))
        self.assertEqual([r['state'] for r in self.lc.link_rows()], ['connecting'])


if __name__ == '__main__':
    unittest.main()
