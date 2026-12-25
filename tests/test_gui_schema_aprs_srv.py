"""R63 (KOORDINATION>GUI-2): the built-in APRS server (ax25aprs/aprs_server.py, security service aprs_srv) in the
system schema: a line in the APRS-IS box (state, clients, reach local / private / Internet) and a line
aprsis -> security (TCP) with its level while it runs; nothing while it is off. Data: aprs.srv_status (operator)
with the new field exposure - over a real LocalClient, the station's status frozen (Mapping). No address, port or
passcode in the answer. Calls MD<n>xxx, RFC 5737 addresses, ports 10093+n."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

import ax25aprs.aprs_ui_port  # noqa: F401  (registers aprs.*)
from core.ui_port import LocalClient
from core.ui_port.plain import freeze, plain
from gui.schema import model as m
from gui.schema import sources as src
from test_ui_port_s2_facade import fake_core, tasker_round

APRS = {'igate': 'up', 'rx_per_min': 3, 'tx_per_min': 1}
SEC = [{'service': 'aprs_srv', 'port_id': None, 'level': 'half', 'alarm': 'calm', 'sentence': 's'}]


def srv(running=True, clients=0, exposure='local'):
    return {'running': running, 'clients': clients, 'exposure': exposure if running else ''}


def view(server=None, aprs=APRS, security=None):
    return m.build_view({'ts': 1.0, 'aprs': aprs, 'aprs_srv': server, 'security': security, 'ports': []})


class TestAprsServerLine(unittest.TestCase):
    def test_nothing_while_off(self):
        for server in (None, srv(running=False)):
            v = view(server)
            self.assertEqual(len(v.nodes['aprsis'].lines), 3)
            self.assertFalse([e for e in v.edges if e.a == 'aprsis' and e.b == 'security'])

    def test_line_per_reach(self):
        for exposure, line in (('local', 'Server ● · sy_web_local'), ('private', 'Server ● · sy_d_mc_private'),
                               ('public', '⚠ Server ● · Internet')):
            with self.subTest(exposure=exposure):
                self.assertEqual(view(srv(exposure=exposure)).nodes['aprsis'].lines[-1], line)
        self.assertEqual(view(srv(clients=2)).nodes['aprsis'].lines[-1], f'Server ●{m.NBSP}2 · sy_web_local')

    def test_public_turns_the_box_yellow(self):
        self.assertEqual(view(srv(exposure='public')).nodes['aprsis'].state, m.WARN)
        self.assertEqual(view(srv()).nodes['aprsis'].state, m.ACTIVE)            # I-Gate up stays active
        off = dict(APRS, igate='off')
        self.assertEqual(view(srv(), aprs=off).nodes['aprsis'].state, m.OK)      # I-Gate off, server runs
        self.assertEqual(view(srv(clients=1), aprs=off).nodes['aprsis'].state, m.ACTIVE)
        self.assertEqual(view(None, aprs=off).nodes['aprsis'].state, m.OFF)

    def test_line_to_security_with_its_level(self):
        edges = [e for e in view(srv(), security=SEC).edges if e.a == 'aprsis']
        self.assertEqual([(e.b, e.proto) for e in edges], [('aprs', 'TCP'), ('security', 'TCP')])
        self.assertEqual((edges[1].sec_level, edges[1].sec_service), ('half', 'aprs_srv'))
        e = [e for e in view(srv(), security=[]).edges if e.b == 'security' and e.a == 'aprsis'][0]
        self.assertEqual(e.sec_level, 'empty')                                   # not watched: open circle

    def test_no_aprs_data_but_server(self):
        node = view(srv(), aprs=None).nodes['aprsis']
        self.assertEqual((node.state, node.lines[0]), (m.NODATA, 'Server ● · sy_web_local'))


class Station:
    """ the station's srv_status as aprs_server.status(): with counters, frozen """
    def __init__(self, public=False, loopback=False):
        self.public, self.loopback = public, loopback

    def __getattr__(self, name):        # what the other aprs.* snapshots read: empty
        if name.startswith('_'):
            raise AttributeError(name)
        return lambda *_a, **_k: {}

    def srv_status(self):
        return freeze(plain({'running': True, 'problem': '', 'public': self.public, 'clients': 2, 'rx': 7,
                             'loopback': self.loopback,
                             'host': 'aprs.example.org', 'passcode': '12345', 'bind': '192.0.2.10', 'port': 10093}))


class TestAprsSrvStatusRealClient(unittest.TestCase):
    def client(self, station, role='operator'):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = __import__('threading').current_thread()
        core.get_aprs_ais = lambda: station
        client = LocalClient(core, role=role)
        self.addCleanup(client.close)
        tasker_round(core)
        return client

    def test_exposure_and_no_address(self):
        for public, loopback, exposure in ((False, True, 'local'), (False, False, 'private'),
                                           (True, False, 'public'), (False, None, 'private')):
            with self.subTest(exposure=exposure, loopback=loopback):
                station = Station(public, loopback)
                if loopback is None:                # an older server without the field: not 'local'
                    station.srv_status = lambda: freeze(plain({'running': True, 'clients': 2}))
                state = self.client(station).query('aprs.srv_status')
                self.assertEqual(dict(state), {'running': True, 'problem': '', 'clients': 2, 'exposure': exposure})
                self.assertFalse({'host', 'passcode', 'bind', 'port'} & set(state))

    def test_schema_line_over_the_client(self):
        client = self.client(Station(public=True))
        ui = SimpleNamespace(query=lambda name: {'schema.state': {'ts': 1.0, 'aprs': APRS}}[name]
                             if name == 'schema.state' else client.query(name))
        inp = src.FacadeSource(ui)()
        self.assertEqual(inp['aprs_srv'], {'running': True, 'clients': 2, 'exposure': 'public'})
        node = m.build_view(inp).nodes['aprsis']
        self.assertEqual((node.state, node.lines[-1]), (m.WARN, f'⚠ Server ●{m.NBSP}2 · Internet'))

    def test_config_change_without_restart(self):
        """ Security SOLL: the real server listens on the LAN (0.0.0.0, allow a private net); the config is
            changed to loopback without a restart - the answer stays 'private', not 'local' """
        from ax25aprs.aprs_server import APRSServer, getNew_APRS_srv_cfg
        from ax25aprs.aprs_srv_sec import APRSServerSecurity
        sec = mock.MagicMock()
        server = None
        for n in range(340, 380):
            cfg = dict(getNew_APRS_srv_cfg(), bind='0.0.0.0', port=10093 + n, allow=['192.168.0.0/16'],
                       secret='x' * 16, public=False)
            server = APRSServer(cfg, 'MD9SRV-10', security=APRSServerSecurity(get_security=lambda: sec))
            if server.start()[0]:
                break
            server = None
        if server is None:
            self.skipTest('no free port 10433-10472')
        self.addCleanup(server.stop)
        station = SimpleNamespace(srv_status=server.status)
        loopback_cfg = dict(cfg, bind='127.0.0.1')
        with mock.patch('cfg.popt_config.POPT_CFG.get_CFG_aprs_srv', lambda: loopback_cfg):
            core_station = Station()
            core_station.srv_status = station.srv_status
            state = self.client(core_station).query('aprs.srv_status')
        self.assertEqual((state['running'], state['exposure']), (True, 'private'))
        self.assertIs(server.status()['loopback'], False)

    def test_refused_no_line(self):
        ui = SimpleNamespace(query=mock.Mock(side_effect=RuntimeError('refused')))
        self.assertIsNone(src.facade_aprs_srv(ui))


if __name__ == '__main__':
    unittest.main()
