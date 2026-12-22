"""
K1 (Pi node audit, KOORDINATION 22.12.; fields agreed with DEV-NetRom NETROM>PLAN-HEADLESS-1): NET/ROM node and
links without GUI: '--node on|off [--node-call CALL] [--node-alias ALIAS]' and
'--node-link add|del CALL,PORT[,TYPE[,HOST,UDP_PORT]] [--node-qual Q]', each with --dry-run.
Example values only (RFC 5737, ports from 10093, calls MD<n>xxx).
"""
import json
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
import core.console_node as cn
from cfg.constant import CLI_TYP_NODE, CLI_TYP_SYSOP
from core.routing import config as rc
from tests.test_core_console_access import BLOCKER, MAIN, _run


class FakeCfg:
    def __init__(self, nodes=('MD1NOD',), ports=None, routing=None):
        self.stations = {c: {'stat_parm_cli': CLI_TYP_NODE} for c in nodes}
        self.stations['MD1ABC'] = {'stat_parm_cli': CLI_TYP_SYSOP}
        self.ports = ports if ports is not None else {
            0: {'parm_PortTyp': 'KISSTCP', 'parm_StationCalls': list(nodes)},
            1: {'parm_PortTyp': 'AXIP', 'parm_StationCalls': list(nodes)}}
        self.routing = rc.normalize_routing_cfg(dict(routing or {}, version=rc.CFG_VERSION))
        self.stored = []
        self.saved = 0

    def get_stat_CFGs(self):
        return dict(self.stations)

    def get_port_CFGs(self):
        return dict(self.ports)

    def get_routing_cfg(self):
        return json.loads(json.dumps(self.routing))

    def set_routing_cfg(self, routing):
        self.routing = rc.normalize_routing_cfg(json.loads(json.dumps(routing)))
        self.stored.append(self.routing)

    def save_MAIN_CFG_to_file(self):
        self.saved += 1

    def flush_saves(self, timeout):
        return True


class Base(unittest.TestCase):
    def setUp(self):
        watch = mock.Mock()
        watch.return_value.not_written.return_value = []
        self.audit = []

        def spy(*a, **kw):
            self.audit.append((a, kw))
            return True
        for p in (mock.patch.object(cn, 'FileWatch', watch), mock.patch.object(cn, 'check_writable', return_value=''),
                  mock.patch.object(cn, '_audit_fnc', return_value=spy)):
            p.start()
            self.addCleanup(p.stop)
        self.out = []

    def node(self, cfg, *args, **kw):
        return cn.run_node(cfg, *args, out=self.out.append, **kw)

    def link(self, cfg, *args, **kw):
        return cn.run_node_link(cfg, *args, out=self.out.append, **kw)

    def text(self):
        return '\n'.join(self.out)


class TestNode(Base):
    def test_on_takes_the_only_node_station(self):
        cfg = FakeCfg()
        self.assertEqual(self.node(cfg, 'on', alias='PINODE'), 0, self.out)
        self.assertEqual((cfg.routing['enabled'], cfg.routing['node_call'], cfg.routing['alias']),
                         (True, 'MD1NOD', 'PINODE'))
        self.assertEqual(cfg.saved, 1)
        self.assertEqual(self.audit, [(('routing', 'node_on'), dict(call='MD1NOD', by='console', alias='PINODE'))])
        self.assertIn('no links yet', self.text())

    def test_on_without_node_station_refused(self):
        cfg = FakeCfg(nodes=())
        self.assertEqual(self.node(cfg, 'on'), 2)
        self.assertIn('--add-station CALL --cli NODE', self.text())
        self.assertEqual((cfg.stored, self.audit), ([], []))

    def test_on_with_two_node_stations_needs_the_call(self):
        cfg = FakeCfg(nodes=('MD1NOD', 'MD2NOD'))
        self.assertEqual(self.node(cfg, 'on'), 2)
        self.assertIn('--node-call (MD1NOD, MD2NOD)', self.text())
        self.assertEqual(self.node(cfg, 'on', call='md2nod'), 0, self.out)
        self.assertEqual(cfg.routing['node_call'], 'MD2NOD')

    def test_node_call_must_be_a_node_station(self):
        cfg = FakeCfg()
        self.assertEqual(self.node(cfg, 'on', call='MD1ABC'), 2)
        self.assertIn('no station with CLI NODE', self.text())
        self.assertEqual(cfg.stored, [])

    def test_bad_alias_refused(self):
        for alias in ('TOOLONG7', 'A B', 'X.Y', ''):
            with self.subTest(alias=alias):
                cfg = FakeCfg()
                self.assertEqual(self.node(cfg, 'on', alias=alias), 2)
                self.assertEqual(cfg.stored, [])

    def test_off_and_unchanged(self):
        cfg = FakeCfg(routing=dict(enabled=True, node_call='MD1NOD'))
        self.assertEqual(self.node(cfg, 'off'), 0, self.out)
        self.assertFalse(cfg.routing['enabled'])
        self.assertEqual(cfg.routing['node_call'], 'MD1NOD')       # the call stays
        self.assertEqual(self.audit[0][0], ('routing', 'node_off'))
        self.out.clear()
        self.assertEqual(self.node(cfg, 'off'), 0)
        self.assertIn('already off', self.text())
        self.assertEqual(len(cfg.stored), 1)

    def test_dry_run_stores_nothing(self):
        cfg = FakeCfg()
        self.assertEqual(self.node(cfg, 'on', dry_run=True), 0, self.out)
        self.assertEqual((cfg.stored, cfg.saved, self.audit), ([], 0, []))
        self.assertIn('Dry run: NET/ROM node would be on: MD1NOD', self.text())
        self.assertIn('routing.enabled', self.text())

    def test_unknown_switch(self):
        self.assertEqual(self.node(FakeCfg(), 'maybe'), 2)


class TestParse(unittest.TestCase):
    def test_link_specs(self):
        self.assertEqual(cn.parse_link('md2nod,0'),
                         dict(call='MD2NOD', port_id=0, typ='N', axip_ip='', axip_port=0))
        self.assertEqual(cn.parse_link('MD2NOD-0,1,i,192.0.2.10,10093'),
                         dict(call='MD2NOD', port_id=1, typ='I', axip_ip='192.0.2.10', axip_port=10093))
        self.assertEqual(cn.parse_link('MD2NOD,0,N-')['typ'], 'N-')

    def test_bad_specs(self):
        for spec in ('MD2NOD', 'MD2NOD,x', 'MD2NOD,-1', 'MD2NOD,0,L', 'MD2NOD,0,L+', 'MD2NOD,0,Q',
                     'MD2NOD,1,N,192.0.2.10', 'MD2NOD,1,N,0.0.0.0,10093', 'MD2NOD,1,N,224.0.0.1,10093',
                     'MD2NOD,1,N,255.255.255.255,10093', 'MD2NOD,1,N,192.0.2.10,0', 'MD2NOD,1,N,a b,10093',
                     'MD2NOD,1,N,http://x,10093', '!!,0'):
            with self.subTest(spec=spec):
                with self.assertRaises(cn.NodeSpecError):
                    cn.parse_link(spec)

    def test_del_takes_call_and_port_only(self):
        self.assertEqual(cn.parse_link('MD2NOD,0', 'del')['port_id'], 0)
        with self.assertRaises(cn.NodeSpecError):
            cn.parse_link('MD2NOD,0,N', 'del')

    def test_types_are_the_netrom_ones(self):
        self.assertEqual(set(cn._link_types()), set(rc.LINK_TYPES) - set(rc.LOCAL_LINK_TYPES))
        self.assertEqual(cn.DEFAULT_LINK_TYPE, rc.getNew_link_cfg()['typ'])

    def test_qual(self):
        low, high = rc.ROUTE_QUALITY_RANGE
        self.assertEqual(cn.parse_qual(str(low)), low)
        for bad in (low - 1, high + 1, 'x'):
            with self.assertRaises(cn.NodeSpecError):
                cn.parse_qual(bad)


class TestLink(Base):
    def test_add_radio_link(self):
        cfg = FakeCfg(routing=dict(enabled=True, node_call='MD1NOD'))
        self.assertEqual(self.link(cfg, 'add', 'MD2NOD,0'), 0, self.out)
        link = cfg.routing['links'][0]
        self.assertEqual((link['call'], link['port_id'], link['typ'], link['enabled'], link['axip_ip']),
                         ('MD2NOD', 0, 'N', True, ''))
        self.assertEqual(self.audit, [(('routing', 'link_add'), dict(call='MD2NOD', by='console', port=0, typ='N'))])
        self.assertNotIn('node is off', self.text())

    def test_add_axip_link_no_address_in_audit(self):
        cfg = FakeCfg()
        self.assertEqual(self.link(cfg, 'add', 'MD2NOD,1,I,192.0.2.10,10093'), 0, self.out)
        link = cfg.routing['links'][0]
        self.assertEqual((link['typ'], link['axip_ip'], link['axip_port']), ('I', '192.0.2.10', 10093))
        self.assertNotIn('192.0.2.10', json.dumps(self.audit))
        self.assertIn('node is off', self.text())

    def test_axip_address_only_on_axip_port(self):
        cfg = FakeCfg()
        self.assertEqual(self.link(cfg, 'add', 'MD2NOD,0,N,192.0.2.10,10093'), 2)
        self.assertIn('only for an AXIP port', self.text())
        self.assertEqual(cfg.stored, [])

    def test_axip_port_without_address_gives_a_note(self):
        cfg = FakeCfg()
        self.assertEqual(self.link(cfg, 'add', 'MD2NOD,1'), 0, self.out)
        self.assertIn('is an AXIP port', self.text())
        self.assertIn('MH/UserDB', self.text())

    def test_missing_and_virtual_port_refused(self):
        cfg = FakeCfg(ports={0: {'parm_PortTyp': 'KISSTCP'}, 2: {'parm_PortTyp': 'TELNET'}})
        self.assertEqual(self.link(cfg, 'add', 'MD2NOD,5'), 2)
        self.assertIn('port 5 does not exist', self.text())
        self.assertEqual(self.link(cfg, 'add', 'MD2NOD,2'), 2)        # Telnet: config_check error
        self.assertEqual(cfg.stored, [])

    def test_update_keeps_other_settings(self):
        old = dict(call='MD2NOD', typ='N', port_id=0, enabled=False, hidden=True, info='bei Nachbar',
                   no_export_via=['MD3NOD'])
        cfg = FakeCfg(routing=dict(links=[old, dict(call='MD3NOD', port_id=0)]))
        self.assertEqual(self.link(cfg, 'add', 'MD2NOD,0,N+'), 0, self.out)
        link = [lk for lk in cfg.routing['links'] if lk['call'] == 'MD2NOD'][0]
        self.assertEqual((link['typ'], link['enabled'], link['hidden'], link['info'], link['no_export_via']),
                         ('N+', True, True, 'bei Nachbar', ['MD3NOD']))
        self.assertEqual(self.audit[0][0], ('routing', 'link_update'))
        self.out.clear()
        self.assertEqual(self.link(cfg, 'add', 'MD2NOD,0,N+'), 0)
        self.assertIn('already set up', self.text())
        self.assertEqual(len(cfg.stored), 1)

    def test_quality_only_with_n_minus(self):
        cfg = FakeCfg()
        self.assertEqual(self.link(cfg, 'add', 'MD2NOD,0', qual='192'), 2)
        self.assertIn('--node-qual only goes with', self.text())
        self.assertEqual(self.link(cfg, 'add', 'MD2NOD,0,N-', qual='300'), 2)
        self.assertEqual(cfg.stored, [])
        self.assertEqual(self.link(cfg, 'add', 'MD2NOD,0,N-', qual='192'), 0, self.out)
        self.assertEqual(cfg.routing['route_quality'], {'MD2NOD': 192})
        self.assertEqual(self.audit[-1][1]['qual'], 192)

    def test_del(self):
        cfg = FakeCfg(routing=dict(links=[dict(call='MD2NOD', typ='N-', port_id=0),
                                          dict(call='MD2NOD', typ='N', port_id=1)],
                                   route_quality={'MD2NOD': 150}))
        self.assertEqual(self.link(cfg, 'del', 'MD2NOD,0'), 0, self.out)
        self.assertEqual([(lk['call'], lk['port_id']) for lk in cfg.routing['links']], [('MD2NOD', 1)])
        self.assertEqual(cfg.routing['route_quality'], {})              # no N- link of the call left
        self.assertEqual(self.audit, [(('routing', 'link_del'), dict(call='MD2NOD', by='console', port=0, typ='N-'))])
        self.assertEqual(self.link(cfg, 'del', 'MD2NOD,0'), 2)
        self.assertIn('no link MD2NOD on port 0', self.text())

    def test_dry_run(self):
        cfg = FakeCfg()
        self.assertEqual(self.link(cfg, 'add', 'MD2NOD,0', dry_run=True), 0, self.out)
        self.assertEqual((cfg.stored, self.audit), ([], []))
        self.assertIn('would be added', self.text())
        self.assertIn('routing.links', self.text())

    def test_existing_errors_do_not_block(self):
        # a broken link already stored (bad port) is not this change's fault (like the node CLI)
        cfg = FakeCfg(routing=dict(links=[dict(call='MD3NOD', port_id=7)]))
        self.assertEqual(self.link(cfg, 'add', 'MD2NOD,0'), 0, self.out)

    def test_unknown_action(self):
        self.assertEqual(self.link(FakeCfg(), 'set', 'MD2NOD,0'), 2)

    def test_own_calls_never_a_link(self):
        # SECURITY>PLAN-HEADLESS-8: node call, own stations (exact SSID), node alias
        cfg = FakeCfg(routing=dict(enabled=True, node_call='MD1NOD', alias='PINODE'))
        cfg.stations['MD1ABC-7'] = {'stat_parm_cli': CLI_TYP_SYSOP}
        for spec in ('MD1NOD,0', 'md1nod-0,0', 'MD1ABC,0', 'MD1ABC-7,1,N,192.0.2.10,10093', 'PINODE,0'):
            with self.subTest(spec=spec):
                self.out.clear()
                self.assertEqual(self.link(cfg, 'add', spec), 2)
                self.assertIn('nothing changed', self.text())
        self.assertEqual((cfg.stored, self.audit), ([], []))
        self.assertEqual(self.link(cfg, 'add', 'MD1ABC-8,0'), 0, self.out)        # other SSID: a neighbour
        self.assertEqual(self.link(cfg, 'add', 'MD1NOD-1,0'), 0, self.out)

    def test_alias_not_a_link_call(self):
        cfg = FakeCfg(routing=dict(links=[dict(call='MD2NOD', port_id=0)]))
        self.assertEqual(self.node(cfg, 'on', alias='MD2NOD'), 2)
        self.assertIn('is the call of a link', self.text())
        self.assertEqual(cfg.stored, [])


class TestAudit(unittest.TestCase):
    def test_audit_missing_gives_a_note(self):
        out = []
        with mock.patch.object(cn, '_audit_fnc', return_value=None):
            self.assertFalse(cn._audit('node_on', 'MD1NOD', out.append))
        self.assertEqual(out, [cn.AUDIT_NOT_WRITTEN])

    def test_audit_error_never_raises(self):
        out = []
        with mock.patch.object(cn, '_audit_fnc', return_value=mock.Mock(side_effect=OSError)):
            self.assertFalse(cn._audit('node_on', 'MD1NOD', out.append))


SHOW = BLOCKER + r'''
import json
from cfg.popt_config import POPT_CFG
r = POPT_CFG.get_routing_cfg()
print('ROUTING', json.dumps(dict(enabled=r.get('enabled'), node_call=r.get('node_call'), alias=r.get('alias'),
                                 links=[[lk['call'], lk['port_id'], lk['typ'], lk['enabled']] for lk in r.get('links', [])])))
'''


class TestEndToEnd(unittest.TestCase):
    """ PoPT.py in a fresh data folder: setup with a NODE station and a port, then the tools """
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def show(self):
        res = _run(SHOW, self.dir)
        line = [ln for ln in res.stdout.splitlines() if ln.startswith('ROUTING ')][0]
        return json.loads(line[8:])

    def run_popt(self, *args):
        return _run(MAIN, self.dir, list(args))

    def test_node_and_link(self):
        res = self.run_popt('--setup', '--call', 'MD1NOD', '--cli', 'NODE', '--name', 'Test', '--locator', 'JO40AA',
                            '--qth', 'Testort', '--lang', 'de', '--add-port', 'AXIP,0.0.0.0,10094')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        res = self.run_popt('--node', 'on', '--node-alias', 'PINODE', '--dry-run')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertFalse(self.show()['enabled'])
        res = self.run_popt('--node', 'on', '--node-alias', 'PINODE')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        res = self.run_popt('--node-link', 'add', 'MD2NOD,0,I,192.0.2.10,10093')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.show(), dict(enabled=True, node_call='MD1NOD', alias='PINODE',
                                           links=[['MD2NOD', 0, 'I', True]]))
        res = self.run_popt('--node-link', 'del', 'MD2NOD,0')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.show()['links'], [])

    def test_options_only_with_their_tool(self):
        for argv in (['--node-call', 'MD1NOD'], ['--node-qual', '100'], ['--node-alias', 'X'],
                     ['--node-link', 'add', 'MD2NOD,0', '--node-call', 'MD1NOD'],
                     ['--node', 'on', '--node-qual', '100'], ['--node', 'on', '--web', 'sys', 'on'],
                     ['--node', 'on', '--node-link', 'add', 'MD2NOD,0']):
            with self.subTest(argv=argv):
                res = self.run_popt(*argv)
                self.assertEqual(res.returncode, 2, res.stdout + res.stderr)


if __name__ == '__main__':
    unittest.main()
