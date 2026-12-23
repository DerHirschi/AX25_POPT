"""
K2 (Pi node audit, R43, sketch approved by KOORDINATION 22.12.): converse host links without GUI:
'--converse-host on|off', '--converse-link add|del SPEC [--converse-via/-fallback/-to-radio]',
'--converse-listen on|off [--converse-bind IP] [--converse-port N]', each with --dry-run.
Example values only (RFC 5737, ports from 10093, calls MD<n>xxx).
"""
import json
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
import core.console_converse as cv
from cfg import converse_cfg as ccfg
from cfg.constant import CLI_TYP_NODE, CLI_TYP_SYSOP
from tests.test_core_console_access import BLOCKER, MAIN, _run


class FakeCfg:
    def __init__(self, converse=None, ports=None, node_call='MD1NOD'):
        self.converse = ccfg.normalize_converse_cfg(converse or {})
        self.stations = {'MD1NOD': {'stat_parm_cli': CLI_TYP_NODE}, 'MD1ABC': {'stat_parm_cli': CLI_TYP_SYSOP}}
        telnet = {'parm_PortTyp': 'TELNET', 'parm_PortParm': ('127.0.0.1', 10095)}
        self.ports = ports if ports is not None else {0: {'parm_PortTyp': 'KISSTCP'}, 1: telnet,
                                                      2: {'parm_PortTyp': 'TNC2-EMU'}, 3: {'parm_PortTyp': 'INTERN'}}
        self.routing = {'node_call': node_call}
        self.web = {'sys': {'port': 10096}, 'bbs': {'port': 10097}}
        self.stored = []

    def get_converse_cfg(self):
        return json.loads(json.dumps(self.converse))

    def set_converse_cfg(self, value):
        self.converse = ccfg.normalize_converse_cfg(json.loads(json.dumps(value)))
        self.stored.append(self.converse)

    def get_stat_CFGs(self):
        return dict(self.stations)

    def get_routing_cfg(self):
        return dict(self.routing)

    def get_port_CFGs(self):
        return dict(self.ports)

    def get_web_cfg(self):
        return dict(self.web)

    def get_CFG_aprs_srv(self):
        return {'port': 10098}

    def save_MAIN_CFG_to_file(self):
        pass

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
        for p in (mock.patch.object(cv, 'FileWatch', watch), mock.patch.object(cv, 'check_writable', return_value=''),
                  mock.patch.object(cv, '_audit_fnc', return_value=spy)):
            p.start()
            self.addCleanup(p.stop)
        self.out = []

    def text(self):
        return '\n'.join(self.out)

    def host(self, cfg, *a, **kw):
        return cv.run_host(cfg, *a, out=self.out.append, **kw)

    def link(self, cfg, *a, **kw):
        return cv.run_link(cfg, *a, out=self.out.append, **kw)

    def listen(self, cfg, *a, **kw):
        return cv.run_listen(cfg, *a, out=self.out.append, **kw)


class Tty:
    def isatty(self):
        return True


class NoTty:
    def isatty(self):
        return False


class TestHost(Base):
    def test_on_off(self):
        cfg = FakeCfg()
        self.assertEqual(self.host(cfg, 'on'), 0, self.out)
        self.assertTrue(cfg.converse['host_enabled'])
        self.assertIn('no host link yet', self.text())
        self.assertEqual(self.audit, [(('converse', 'host_on'), dict(call='', by='console'))])
        self.assertEqual(self.host(cfg, 'on'), 0)
        self.assertIn('already so', self.text())
        self.assertEqual(len(cfg.stored), 1)
        self.assertEqual(self.host(cfg, 'off'), 0)
        self.assertFalse(cfg.converse['host_enabled'])

    def test_on_with_open_server_asks(self):
        # SECURITY-10/-11: the switch also starts a TCP server set up before on an open address
        cfg = FakeCfg(converse={'tcp_listen': True, 'tcp_bind': '0.0.0.0'})
        self.assertEqual(self.host(cfg, 'on', stdin=NoTty()), 2, self.out)          # no terminal, no --yes
        self.assertIn(cv.NO_TERMINAL, self.out)
        self.assertEqual((cfg.stored, self.audit), ([], []))
        self.assertEqual(self.host(cfg, 'on', stdin=Tty(), ask=lambda q: 'n'), 2)
        self.assertIn(cv.NOT_CONFIRMED, self.out)
        self.assertEqual(cfg.stored, [])
        self.assertEqual(self.host(cfg, 'on', stdin=Tty(), ask=lambda q: 'y'), 0, self.out)
        self.assertTrue(cfg.converse['host_enabled'])
        self.out.clear()
        cfg = FakeCfg(converse={'tcp_listen': True, 'tcp_bind': '0.0.0.0'})
        self.assertEqual(self.host(cfg, 'on', yes=True, stdin=NoTty()), 0, self.out)
        self.assertIn(cv.NOTE_OPEN_BIND, self.out)
        self.assertEqual(self.host(cfg, 'off', stdin=NoTty()), 0, self.out)          # switching off never asks

    def test_on_counter_checks_without_question(self):
        for conv in ({'tcp_listen': True}, {'tcp_listen': False, 'tcp_bind': '0.0.0.0'}):    # loopback / no server
            with self.subTest(conv=conv):
                self.out.clear()
                cfg = FakeCfg(converse=conv)
                self.assertEqual(self.host(cfg, 'on', stdin=NoTty()), 0, self.out)
                self.assertNotIn(cv.NOTE_OPEN_BIND, self.out)
        cfg = FakeCfg(converse={'tcp_listen': True, 'tcp_bind': '0.0.0.0'})
        self.assertEqual(self.host(cfg, 'on', dry_run=True, stdin=NoTty()), 0, self.out)   # dry run never asks

    def test_dry_run_and_bad_switch(self):
        cfg = FakeCfg()
        self.assertEqual(self.host(cfg, 'on', dry_run=True), 0)
        self.assertEqual((cfg.stored, self.audit), ([], []))
        self.assertIn('converse.host_enabled', self.text())
        self.assertEqual(self.host(cfg, 'maybe'), 2)


class TestParse(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(cv.parse_link('md2nod,MD2NOD-3,l2,0')['port_id'], 0)
        self.assertEqual(cv.parse_link('md3nod,md3nod,l4')['call'], 'MD3NOD')
        raw = cv.parse_link('md4cvs,,tcp,192.0.2.20,10093', to_radio=True)
        self.assertEqual((raw['addr'], raw['tcp_port'], raw['to_radio'], raw['call']), ('192.0.2.20', 10093, True, ''))
        raw = cv.parse_link('md4cvs,MD4CVS,tcp,192.0.2.20,10093,0', fallback='l2', via='MD5DIG')
        self.assertEqual((raw['fallback'], raw['port_id'], raw['via']), ('l2', 0, ['MD5DIG']))

    def test_refused(self):
        for spec, kw in (('md2nod', {}), ('md2nod,MD2NOD,xx', {}), ('md2nod,MD2NOD,l2', {}),
                         ('md2nod,,l4', {}), ('md2nod,MD2NOD,l2,0,9', {}), ('md4,,tcp,192.0.2.20', {}),
                         ('md4,,tcp,0.0.0.0,10093', {}), ('md4,,tcp,224.0.0.1,10093', {}),
                         ('md4,,tcp,255.255.255.255,10093', {}), ('md4,,tcp,192.0.2.20,0', {}),
                         ('md4,,tcp,a b,10093', {}), ('md4,,tcp,192.0.2.20,10093', dict(fallback='l2')),
                         ('md4,MD4,tcp,192.0.2.20,10093', dict(fallback='l2')),
                         ('md4,MD4,tcp,192.0.2.20,10093', dict(fallback='x')),
                         ('md2nod,MD2NOD,l2,0', dict(fallback='l4')), ('md2nod,MD2NOD,l4', dict(to_radio=True)),
                         ('md3nod,MD3NOD,l4', dict(via='MD5DIG'))):
            with self.subTest(spec=spec, kw=kw):
                with self.assertRaises(cv.ConverseSpecError):
                    cv.parse_link(spec, **kw)


class TestLink(Base):
    def test_add_l2_and_audit_without_address(self):
        cfg = FakeCfg()
        self.assertEqual(self.link(cfg, 'add', 'md2nod,MD2NOD-3,l2,0', via='MD5DIG'), 0, self.out)
        link = cfg.converse['host_links'][0]
        self.assertEqual((link['name'], link['call'], link['mode'], link['port_id'], link['via'], link['enabled']),
                         ('md2nod', 'MD2NOD-3', 'l2', 0, ['MD5DIG'], True))
        self.assertEqual(self.audit, [(('converse', 'link_add'),
                                       dict(call='MD2NOD-3', by='console', name='md2nod', mode='l2', port=0))])
        self.assertIn('--converse-host on', self.text())

    def test_tcp_partner(self):
        cfg = FakeCfg(converse={'host_enabled': True})
        self.assertEqual(self.link(cfg, 'add', 'md4cvs,,tcp,192.0.2.20,10093', to_radio=True), 0, self.out)
        link = cfg.converse['host_links'][0]
        self.assertEqual((link['addr'], link['tcp_port'], link['to_radio']), ('192.0.2.20', 10093, True))
        self.assertNotIn('192.0.2.20', json.dumps(self.audit))
        self.assertIn(cv.NOTE_TO_RADIO, self.out)
        self.assertEqual(self.audit[0][1]['to_radio'], True)

    def test_own_calls_refused(self):
        cfg = FakeCfg(converse={'station_call': 'MD1NOD-10'})
        for spec in ('a,MD1NOD,l4', 'b,md1nod-0,l4', 'c,MD1ABC,l2,0', 'd,MD1NOD-10,l4'):
            with self.subTest(spec=spec):
                self.assertEqual(self.link(cfg, 'add', spec), 2)
        self.assertIn('own call', self.text())
        self.assertEqual((cfg.stored, self.audit), ([], []))
        self.assertEqual(self.link(cfg, 'add', 'e,MD1NOD-3,l4'), 0, self.out)     # another SSID is a partner

    def test_ports(self):
        cfg = FakeCfg()
        self.assertEqual(self.link(cfg, 'add', 'md2nod,MD2NOD,l2,5'), 2)
        self.assertIn('port 5 does not exist', self.text())
        # CONVERSE-1: no virtual port, as the GUI offers it (also as fallback port of a TCP link)
        for spec, typ in (('md2nod,MD2NOD,l2,1', 'TELNET'), ('md2nod,MD2NOD,l2,2', 'TNC2-EMU'),
                          ('md2nod,MD2NOD,l4,3', 'INTERN'), ('md4,MD4CVS,tcp,192.0.2.20,10093,2', 'TNC2-EMU')):
            with self.subTest(spec=spec):
                self.assertEqual(self.link(cfg, 'add', spec, fallback='l2' if 'tcp' in spec else None), 2)
                self.assertIn(f'is a {typ} port', self.out[-1])
        self.assertEqual(cfg.stored, [])
        self.assertEqual(self.link(cfg, 'add', 'md2nod,MD2NOD,l2,0'), 0, self.out)       # counter check: radio

    def test_accept_with_address(self):
        cfg = FakeCfg()
        self.assertEqual(self.link(cfg, 'add', 'md5cvs,MD5CVS,accept,,192.0.2.30', to_radio=True), 0, self.out)
        link = cfg.converse['host_links'][0]
        self.assertEqual((link['mode'], link['addr'], link['to_radio'], link['port_id']),
                         ('accept', '192.0.2.30', True, -1))
        self.assertNotIn('192.0.2.30', json.dumps(self.audit))
        self.assertEqual(self.audit[0][1]['to_radio'], True)
        self.assertEqual(self.link(cfg, 'add', 'md6cvs,,accept,0,192.0.2.31'), 0, self.out)   # call may be empty
        self.assertEqual(cfg.converse['host_links'][1]['port_id'], 0)
        for spec, kw in (('x,MD5CVS,accept,,0.0.0.0', {}), ('x,MD5CVS,accept,,224.0.0.1', {}),
                         ('x,MD5CVS,accept,,192.0.2.30', dict(fallback='l2')),
                         ('x,MD5CVS,accept,3,192.0.2.30', {}), ('x,MD5CVS,accept', dict(to_radio=True))):
            with self.subTest(spec=spec, kw=kw):
                self.assertEqual(self.link(cfg, 'add', spec, **kw), 2)
        self.assertEqual(len(cfg.converse['host_links']), 2)

    def test_bad_name_is_reported_not_dropped(self):
        cfg = FakeCfg()
        self.assertEqual(self.link(cfg, 'add', 'Name With Space,MD2NOD,l4'), 2)
        self.assertIn('not usable', self.text())
        self.assertEqual(cfg.stored, [])

    def test_update_and_limit(self):
        cfg = FakeCfg(converse={'host_links': [dict(name=f'p{i}', call=f'MD{i}XY', mode='l4') for i in range(2, 12)]})
        self.assertEqual(len(cfg.converse['host_links']), ccfg.MAX_HOST_LINKS)
        self.assertEqual(self.link(cfg, 'add', 'new,MD2NEW,l4'), 2)
        self.assertIn('the most', self.text())
        self.assertEqual(self.link(cfg, 'add', 'p2,MD2XY-1,l4'), 0, self.out)      # same name: update
        self.assertEqual(cfg.converse['host_links'][0]['call'], 'MD2XY-1')
        self.assertEqual(self.audit[0][0], ('converse', 'link_update'))

    def test_del(self):
        cfg = FakeCfg(converse={'host_links': [dict(name='md2nod', call='MD2NOD', mode='l4')]})
        self.assertEqual(self.link(cfg, 'del', 'MD2NOD'), 0, self.out)
        self.assertEqual(cfg.converse['host_links'], [])
        self.assertEqual(self.audit[0][0], ('converse', 'link_del'))
        self.assertEqual(self.link(cfg, 'del', 'md2nod'), 2)
        self.assertEqual(self.link(cfg, 'del', 'x', via='MD5DIG'), 2)

    def test_dry_run(self):
        cfg = FakeCfg()
        self.assertEqual(self.link(cfg, 'add', 'md3nod,MD3NOD,l4', dry_run=True), 0, self.out)
        self.assertEqual((cfg.stored, self.audit), ([], []))
        self.assertIn('converse.host_links', self.text())


class TestListen(Base):
    def test_default_loopback(self):
        cfg = FakeCfg(converse={'host_enabled': True})
        self.assertEqual(self.listen(cfg, 'on'), 0, self.out)
        self.assertEqual((cfg.converse['tcp_listen'], cfg.converse['tcp_bind'], cfg.converse['tcp_listen_port']),
                         (True, '127.0.0.1', ccfg.TCP_PORT_DEFAULT))
        self.assertNotIn(cv.NOTE_OPEN_BIND, self.out)
        self.assertIn('no partner may come over TCP', self.text())
        self.assertEqual(self.audit, [(('converse', 'listen_on'), dict(call='', by='console', host='127.0.0.1',
                                                                       port=ccfg.TCP_PORT_DEFAULT))])

    def test_open_bind_needs_yes(self):
        cfg = FakeCfg()
        self.assertEqual(self.listen(cfg, 'on', bind='0.0.0.0', port=10093, stdin=NoTty()), 2, self.out)
        self.assertIn(cv.NO_TERMINAL, self.out)
        self.assertEqual((cfg.stored, self.audit), ([], []))
        self.assertEqual(self.listen(cfg, 'on', bind='0.0.0.0', port=10093, stdin=Tty(), ask=lambda q: ''), 2)
        self.assertEqual(cfg.stored, [])
        self.assertEqual(self.listen(cfg, 'on', bind='0.0.0.0', port=10093, yes=True, stdin=NoTty()), 0, self.out)
        self.assertIn(cv.NOTE_OPEN_BIND, self.out)
        self.assertIn('--converse-host on', self.text())
        self.assertEqual(self.listen(cfg, 'on', port=10094, stdin=NoTty()), 2)          # open: new port asks too
        self.assertEqual(self.listen(cfg, 'on', port=10094, stdin=Tty(), ask=lambda q: 'ja'), 0, self.out)
        self.assertEqual(cfg.converse['tcp_listen_port'], 10094)

    def test_closing_never_asks(self):
        cfg = FakeCfg(converse={'tcp_listen': True, 'tcp_bind': '0.0.0.0'})
        self.assertEqual(self.listen(cfg, 'on', bind='127.0.0.1', stdin=NoTty()), 0, self.out)   # to loopback
        self.assertEqual(cfg.converse['tcp_bind'], '127.0.0.1')
        cfg = FakeCfg(converse={'tcp_listen': True, 'tcp_bind': '0.0.0.0'})
        self.assertEqual(self.listen(cfg, 'off', stdin=NoTty()), 0, self.out)
        self.assertEqual(self.listen(FakeCfg(), 'on', bind='0.0.0.0', dry_run=True, stdin=NoTty()), 0, self.out)

    def test_refused(self):
        cfg = FakeCfg()
        for kw, why in ((dict(bind='host.example'), 'IP address'), (dict(port=0), '1-65535'),
                        (dict(port=10095), 'Telnet'), (dict(port=10096), 'System-Web'),
                        (dict(port=10098), 'APRS server')):
            with self.subTest(kw=kw):
                self.out.clear()
                self.assertEqual(self.listen(cfg, 'on', **kw), 2)
                self.assertIn(why, self.text())
        self.assertEqual(cfg.stored, [])
        self.assertEqual(self.listen(cfg, 'off', port=10095), 0, self.out)       # off: no clash check


SHOW = BLOCKER + r'''
import json
from cfg.popt_config import POPT_CFG
c = POPT_CFG.get_converse_cfg()
print('CONV', json.dumps(dict(host=c['host_enabled'], listen=c['tcp_listen'], bind=c['tcp_bind'],
                              links=[[l['name'], l['mode'], l['call']] for l in c['host_links']])))
'''


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def show(self):
        res = _run(SHOW, self.dir)
        line = [ln for ln in res.stdout.splitlines() if ln.startswith('CONV ')][0]
        return json.loads(line[5:])

    def popt(self, *argv):
        return _run(MAIN, self.dir, list(argv))

    def test_flow(self):
        res = self.popt('--setup', '--call', 'MD1NOD', '--cli', 'NODE', '--name', 'Test', '--locator', 'JO40AA',
                        '--qth', 'Testort', '--lang', 'de', '--add-port', 'AXIP,127.0.0.1,10094')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        for argv in (['--converse-host', 'on'], ['--converse-link', 'add', 'md2nod,MD2NOD,l4'],
                     ['--converse-link', 'add', 'md4cvs,,tcp,192.0.2.20,10093'],
                     ['--converse-listen', 'on', '--converse-port', '10095']):
            res = self.popt(*argv)
            self.assertEqual(res.returncode, 0, f'{argv}\n{res.stdout}{res.stderr}')
        self.assertEqual(self.show(), dict(host=True, listen=True, bind='127.0.0.1',
                                           links=[['md2nod', 'l4', 'MD2NOD'], ['md4cvs', 'tcp', '']]))
        res = self.popt('--converse-link', 'del', 'md2nod', '--dry-run')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(len(self.show()['links']), 2)
        res = self.popt('--converse-link', 'add', 'self,MD1NOD,l4')
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        # open bind: stdin is a pipe here, so only with --yes (SECURITY>PLAN-HEADLESS-11)
        res = self.popt('--converse-listen', 'on', '--converse-bind', '0.0.0.0')
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertEqual(self.show()['bind'], '127.0.0.1')
        res = self.popt('--converse-listen', 'on', '--converse-bind', '0.0.0.0', '--yes')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.show()['bind'], '0.0.0.0')

    def test_options_only_with_their_tool(self):
        for argv in (['--converse-via', 'MD5DIG'], ['--converse-bind', '127.0.0.1'], ['--converse-port', '10093'],
                     ['--converse-to-radio'], ['--converse-host', 'on', '--converse-port', '10093'],
                     ['--converse-listen', 'on', '--converse-via', 'MD5DIG'],
                     ['--converse-host', 'on', '--converse-listen', 'on'],
                     ['--converse-link', 'add', 'md3nod,MD3NOD,l4', '--yes']):
            with self.subTest(argv=argv):
                res = self.popt(*argv)
                self.assertEqual(res.returncode, 2, res.stdout + res.stderr)


if __name__ == '__main__':
    unittest.main()
