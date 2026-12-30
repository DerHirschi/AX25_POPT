"""
PRIO 116 (user 28.12., after PRIO 115): no side stop for a station the user DB knows as BBS (TYP), a partner of the
BBS forward config, or one of our own stations (base call, any SSID) - whatever its cli_sidestop says (the value
stays stored). Other stations (a person) keep the stop. One log line per session with the reason.

Harness of tests/test_local_link_sidestop_p115 (real NodeCLI over the real local link, 40 lines of output, user DB
entry with cli_sidestop 20). Invented calls (MD<n>xxx).
"""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.popt_config import POPT_CFG
from cli.cli_main import cliMain
from tests import test_local_link_sidestop_p115 as p115

BOX, NODE, STOP_MARK = p115.BOX, p115.NODE, p115.STOP_MARK
LONG_OUTPUT = '\r'.join(f'output line {i:02d}' for i in range(1, 41)) + '\r'


class TestKnownStations(p115.Base):
    def connect_as_foreign(self):
        """ the box's local connect to the node; afterwards the box counts as a foreign station (no station
            config of its call), so only the user DB and the forward config decide """
        uplink = p115.TestSysopLocalConnect.connect(self)
        for p in (mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', lambda: [NODE]),):
            p.start()
            self.addCleanup(p.stop)
        return uplink

    def output(self, uplink) -> bytes:
        before = len(uplink.rx_buf_rawData)
        uplink._wire.cli.send_output(LONG_OUTPUT, env_vars=False)
        self.run_core()
        return bytes(uplink.rx_buf_rawData[before:])

    def assert_unpaged(self, out: bytes):
        self.assertIn(b'output line 40', out)
        self.assertNotIn(STOP_MARK, out)

    def test_foreign_station_keeps_the_stop(self):
        uplink = self.connect_as_foreign()
        out = self.output(uplink)
        self.assertIn(STOP_MARK, out)
        self.assertNotIn(b'output line 40', out)
        self.assertEqual(uplink._wire.cli._known_station_off(), '')

    def test_other_input_at_the_stop_runs(self):
        """ NB12.01: at the stop, input other than Return/O/A (here VER) was swallowed - it ends the stop (the
            rest dropped) and runs; Return still shows the next page """
        uplink = self.connect_as_foreign()
        before = len(uplink.rx_buf_rawData)
        uplink._wire.cli.send_output('\r'.join(f'output line {i:02d}' for i in range(1, 71)) + '\r', env_vars=False)
        self.run_core()
        self.assertIn(STOP_MARK, bytes(uplink.rx_buf_rawData[before:]))
        before = len(uplink.rx_buf_rawData)
        uplink.send_data(b'\r')
        self.run_core()
        page2 = bytes(uplink.rx_buf_rawData[before:])
        self.assertIn(b'output line 21', page2)                 # Return: the next page, as before
        self.assertIn(STOP_MARK, page2)
        before = len(uplink.rx_buf_rawData)
        uplink.send_data(b'VER\r')
        self.run_core()
        out = bytes(uplink.rx_buf_rawData[before:])
        self.assertIn(b'Version:', out)                         # the command ran
        self.assertNotIn(b'output line 70', out)                # the rest of the output dropped
        self.assertNotIn(STOP_MARK, out)
        self.assertEqual(uplink._wire.cli.state_index, 1)

    def test_bbs_typ(self):
        uplink = self.connect_as_foreign()
        self.user.TYP = 'BBS'
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.assert_unpaged(self.output(uplink))
            self.output(uplink)                     # a second long output: no second log line
        lines = [line for line in logs.output if 'side stop off' in line]
        self.assertEqual(len(lines), 1)
        self.assertIn('BBS in the user DB', lines[0])
        self.assertEqual(self.user.cli_sidestop, 20)    # the stored value stays

    def test_forward_partner_without_typ(self):
        uplink = self.connect_as_foreign()
        self.assertEqual(self.user.TYP, '')
        cfgs = {BOX: {'dest_call': BOX}}
        with mock.patch.object(POPT_CFG, 'get_BBS_FWD_cfg', lambda call: cfgs.get(call, {})):
            self.assert_unpaged(self.output(uplink))
        self.assertEqual(uplink._wire.cli._known_station_off(), 'forward partner')

    def test_own_station(self):
        uplink = p115.TestSysopLocalConnect.connect(self)
        keys = mock.patch.object(POPT_CFG, 'get_stat_CFG_keys', lambda: [NODE, BOX])     # MD2BOX: an own station
        keys.start()
        self.addCleanup(keys.stop)
        self.assert_unpaged(self.output(uplink))
        self.assertEqual(uplink._wire.cli._known_station_off(), 'own station')


class TestKnownStationWhy(unittest.TestCase):
    def cfg(self, stations=(), fwd=None):
        fwd = fwd or {}
        return SimpleNamespace(get_stat_CFG_keys=lambda: list(stations), get_BBS_FWD_cfg=lambda c: fwd.get(c, {}))

    def test_rules(self):
        why = cliMain.known_station_why
        bbs = SimpleNamespace(TYP='BBS')
        user = SimpleNamespace(TYP='')
        self.assertEqual(why('MD2BOX-3', (), self.cfg(['MD2BOX'])), 'own station')          # any SSID
        self.assertEqual(why('MD2BOX', (), self.cfg(['MD2BOX-1'])), 'own station')
        self.assertEqual(why('MD1NOD-2', (), self.cfg(), node_call='MD1NOD'), 'own station')
        self.assertEqual(why('MD6BBS-1', (), self.cfg(fwd={'MD6BBS': {'x': 1}})), 'forward partner')
        self.assertEqual(why('MD6BBS', (bbs,), self.cfg()), 'BBS in the user DB')
        self.assertEqual(why('MD7USR', (user, None), self.cfg(['MD2BOX'])), '')
        self.assertEqual(why('', (bbs,), self.cfg()), '')

    def test_error_keeps_the_stop(self):
        broken = SimpleNamespace(get_stat_CFG_keys=lambda: 1 / 0, get_BBS_FWD_cfg=lambda c: {})
        self.assertEqual(cliMain.known_station_why('MD6BBS', (SimpleNamespace(TYP='BBS'),), broken), '')


if __name__ == '__main__':
    unittest.main()
