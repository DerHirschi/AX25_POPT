"""
K3 (Pi node audit, KOORDINATION 22.12.; agreed with DEV-Telnet TELNET>PLAN-HEADLESS-1): a Telnet port without GUI:
'--add-port TELNET[,HOST[,PORT[,NAME[,STATION]]]]'. NODE station required, bind 127.0.0.1 by default, no TCP port
twice. Example values only (RFC 5737, ports from 10093, calls MD<n>xxx).
"""
import json
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
import core.console_port as cp
from ax25.ax25_ports.telnet.config import FIXED_PORT_PARAMS, DEFAULT_TCP_PORT, getNew_telnet_cfg
from cfg.constant import CLI_TYP_NODE, CLI_TYP_SYSOP, CLI_TYP_BOX
from tests.test_core_console_access import BLOCKER, MAIN, _run


class FakeCfg:
    def __init__(self, stations=None, ports=None, web=None, aprs_port=14580):
        self.stations = stations if stations is not None else {'MD1ABC': CLI_TYP_SYSOP, 'MD1NOD': CLI_TYP_NODE}
        self.ports = ports or {}
        self.web = web or {'sys': {'port': 10082}, 'bbs': {'port': 10081}}
        self.aprs = {'port': aprs_port}

    def get_stat_CFG_keys(self):
        return list(self.stations)

    def get_stat_CFGs(self):
        return {call: {'stat_parm_cli': cli} for call, cli in self.stations.items()}

    def get_port_CFGs(self):
        return dict(self.ports)

    def get_web_cfg(self):
        return json.loads(json.dumps(self.web))

    def get_CFG_aprs_srv(self):
        return dict(self.aprs)

    def set_port_CFG_fm_id(self, port_id, cfg):
        self.ports[port_id] = cfg
        return True

    def save_PORT_CFG_to_file(self):
        pass

    def del_port_CFG_fm_id(self, port_id):
        self.ports.pop(port_id, None)


class Base(unittest.TestCase):
    def setUp(self):
        watch = mock.Mock()
        watch.return_value.not_written.return_value = []
        self.audit = []

        def spy(*a, **kw):
            self.audit.append((a, kw))
            return True
        for p in (mock.patch.object(cp, 'FileWatch', watch), mock.patch.object(cp, 'check_writable', return_value=''),
                  mock.patch.object(cp, '_audit_fnc', return_value=spy),
                  mock.patch.object(cp, 'tcp_port_notes', return_value=[])):
            p.start()
            self.addCleanup(p.stop)
        self.out = []

    def add(self, cfg, spec):
        return cp.add_port(cfg, spec, out=self.out.append)

    def text(self):
        return '\n'.join(self.out)


class TestParse(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(cp.parse_telnet(['TELNET']), ('TELNET', '127.0.0.1', DEFAULT_TCP_PORT, 'Telnet', ''))
        self.assertEqual(cp.parse_spec('telnet'), ('TELNET', '127.0.0.1', DEFAULT_TCP_PORT, 'Telnet'))
        self.assertEqual(cp.parse_telnet('TELNET,0.0.0.0,10093,Zugang,md1nod'.split(',')),
                         ('TELNET', '0.0.0.0', 10093, 'Zugang', 'MD1NOD'))
        self.assertEqual(cp.parse_telnet('TELNET,,10094'.split(','))[1:3], ('127.0.0.1', 10094))

    def test_bad(self):
        for spec in ('TELNET,a b', 'TELNET,127.0.0.1,x', 'TELNET,127.0.0.1,0', 'TELNET,127.0.0.1,70000',
                     'TELNET,1.2.3', 'TELNET,127.0.0.1,10093,N,MD1NOD,extra'):
            with self.subTest(spec=spec):
                with self.assertRaises(cp.PortSpecError):
                    cp.parse_spec(spec)

    def test_known_type(self):
        self.assertIn('TELNET', cp.PORT_TYPES)
        self.assertEqual(cp.PORT_TYPES['TELNET'][1], '127.0.0.1')


class TestAdd(Base):
    def test_like_the_wizard(self):
        cfg = FakeCfg()
        self.assertEqual(self.add(cfg, 'TELNET'), 0, self.out)
        port = cfg.ports[0]
        self.assertEqual((port['parm_PortTyp'], tuple(port['parm_PortParm']), port['parm_PortName']),
                         ('TELNET', ('127.0.0.1', DEFAULT_TCP_PORT), 'Telnet'))
        self.assertEqual(port['parm_StationCalls'], ['MD1NOD'])           # only the NODE station
        for key, value in FIXED_PORT_PARAMS.items():
            self.assertEqual(port[key], value, key)
        telnet = dict(getNew_telnet_cfg(), station='MD1NOD')
        self.assertEqual(port['parm_telnet'], telnet)
        self.assertFalse(port['parm_telnet']['guest_login'])
        self.assertIn('--set-password CALL --for telnet', self.text())
        self.assertNotIn('reachable from the network', self.text())
        # SECURITY-13: audit without the address
        self.assertEqual(self.audit, [(('port', 'port_add'), dict(call='MD1NOD', by='console', port=0, typ='TELNET',
                                                                  transport='tcp', tcp_port=DEFAULT_TCP_PORT))])

    def test_audit_failure_is_only_a_note(self):
        with mock.patch.object(cp, '_audit_fnc', return_value=lambda *a, **kw: False):
            self.assertEqual(self.add(FakeCfg(), 'TELNET'), 0, self.out)
        self.assertIn(cp.AUDIT_NOT_WRITTEN, self.out)

    def test_open_bind_gives_a_note(self):
        cfg = FakeCfg()
        self.assertEqual(self.add(cfg, 'TELNET,0.0.0.0,10093'), 0, self.out)
        self.assertIn('reachable from the network', self.text())

    def test_no_node_station_no_port(self):
        cfg = FakeCfg(stations={'MD1ABC': CLI_TYP_SYSOP, 'MD1BOX': CLI_TYP_BOX})
        self.assertEqual(self.add(cfg, 'TELNET'), 2)
        self.assertIn('--add-station CALL --cli NODE', self.text())
        self.assertEqual(cfg.ports, {})

    def test_several_node_stations(self):
        cfg = FakeCfg(stations={'MD1NOD': CLI_TYP_NODE, 'MD2NOD': CLI_TYP_NODE})
        self.assertEqual(self.add(cfg, 'TELNET,127.0.0.1,10093'), 2)
        self.assertIn('MD1NOD, MD2NOD', self.text())
        self.assertEqual(self.add(cfg, 'TELNET,127.0.0.1,10093,Telnet,MD1ABC'), 2)       # no NODE
        self.assertEqual(cfg.ports, {})
        self.assertEqual(self.add(cfg, 'TELNET,127.0.0.1,10093,Telnet,md2nod'), 0, self.out)
        self.assertEqual(cfg.ports[0]['parm_StationCalls'], ['MD2NOD'])

    def test_tcp_port_clashes(self):
        telnet = {'parm_PortTyp': 'TELNET', 'parm_PortParm': ('0.0.0.0', 10093)}
        cfg = FakeCfg(ports={0: telnet}, web={'sys': {'port': 10094}, 'bbs': {'port': 10095}}, aprs_port=10096)
        for spec, why in (('TELNET,127.0.0.1,10093', 'port 0 (Telnet)'), ('TELNET,127.0.0.1,10094', 'System-Web'),
                          ('TELNET,127.0.0.1,10095', 'BBS-Web'), ('TELNET,127.0.0.1,10096', 'APRS server')):
            with self.subTest(spec=spec):
                self.out.clear()
                self.assertEqual(self.add(cfg, spec), 2)
                self.assertIn(why, self.text())
        self.assertEqual(list(cfg.ports), [0])
        self.assertEqual(self.add(cfg, 'TELNET,127.0.0.1,10097'), 0, self.out)

    def test_other_types_unchanged(self):
        cfg = FakeCfg()
        self.assertEqual(self.add(cfg, 'AXIP,0.0.0.0,10093'), 0, self.out)
        self.assertEqual(cfg.ports[0]['parm_StationCalls'], ['MD1ABC', 'MD1NOD'])


SHOW = BLOCKER + r'''
import json
from cfg.popt_config import POPT_CFG
print('PORTS', json.dumps({str(k): [v.get('parm_PortTyp'), list(v.get('parm_PortParm')), v.get('parm_StationCalls'),
                                    (v.get('parm_telnet') or {}).get('station')]
                           for k, v in POPT_CFG.get_port_CFGs().items()}))
'''


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def ports(self):
        res = _run(SHOW, self.dir)
        line = [ln for ln in res.stdout.splitlines() if ln.startswith('PORTS ')][0]
        return json.loads(line[6:])

    def test_setup_node_then_telnet(self):
        res = _run(MAIN, self.dir, ['--setup', '--call', 'MD1NOD', '--cli', 'NODE', '--name', 'Test', '--locator',
                                    'JO40AA', '--qth', 'Testort', '--lang', 'de', '--add-port', 'AXIP,0.0.0.0,10094'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        res = _run(MAIN, self.dir, ['--add-port', 'TELNET,127.0.0.1,10093'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn('--for telnet', res.stdout)
        self.assertEqual(self.ports()['1'], ['TELNET', ['127.0.0.1', 10093], ['MD1NOD'], 'MD1NOD'])
        res = _run(MAIN, self.dir, ['--add-port', 'TELNET,0.0.0.0,10093'])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)       # same TCP port, other address
        self.assertEqual(len(self.ports()), 2)


if __name__ == '__main__':
    unittest.main()
