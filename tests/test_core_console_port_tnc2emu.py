"""
R43 E5 (gap list of DEV-TNC, KOORDINATION): '--add-port TNC2EMU,RADIO|intern,tcp:PORT|pty:[LINK]|serial:DEV[:BAUD]
[,NAME[,CALL[+CALL]]]' through DEV-TNC's core add_tnc2emu_port; plus the TCP listener checks of DEV-Telnet's nits
(a: port busy now, b: other listeners, c: below 1024). Example values only (ports from 10093, calls MD<n>xxx).
"""
import json
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
import core.console_port as cp
from tests.test_core_console_access import BLOCKER, MAIN, _run


class TestParse(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(cp.parse_tnc2emu(['TNC2EMU', '0', 'tcp:10095', 'Emu', 'md2abc']),
                         dict(radio_port=0, transport='tcp', address='10095', name='Emu', calls=['MD2ABC']))
        self.assertEqual(cp.parse_tnc2emu(['TNC2EMU', '1', '10095'])['transport'], 'tcp')          # bare number
        self.assertEqual(cp.parse_tnc2emu(['TNC2EMU', 'intern', 'pty:'])['radio_port'], 'intern')
        self.assertEqual(cp.parse_tnc2emu(['TNC2EMU', 'INTERN', 'pty:/tmp/tnc'])['address'], '/tmp/tnc')
        raw = cp.parse_tnc2emu(['TNC2EMU', '0', 'serial:/dev/ttyUSB1:9600', '', 'MD2ABC+MD2ABD'])
        self.assertEqual((raw['address'], raw['calls'], raw['name']), ('/dev/ttyUSB1:9600', ['MD2ABC', 'MD2ABD'], ''))

    def test_serial_format_and_rtscts(self):                                        # DEV-TNC R43 G3
        parse = cp.parse_tnc2emu
        self.assertNotIn('ser_format', parse(['TNC2EMU', '0', 'serial:/dev/ttyUSB1:9600']))
        raw = parse(['TNC2EMU', '0', 'serial:/dev/ttyUSB1:9600:7e2:RTSCTS'])
        self.assertEqual((raw['address'], raw['ser_format'], raw['ser_rtscts']), ('/dev/ttyUSB1:9600', '7E2', True))
        raw = parse(['TNC2EMU', '0', 'serial:/dev/ttyUSB1:9600:8N1'])
        self.assertEqual((raw['address'], raw['ser_format'], 'ser_rtscts' in raw), ('/dev/ttyUSB1:9600', '8N1', False))
        raw = parse(['TNC2EMU', '0', 'serial:COM3:19200:rtscts'])
        self.assertEqual((raw['address'], raw['ser_rtscts'], 'ser_format' in raw), ('COM3:19200', True, False))
        by_path = '/dev/serial/by-path/pci-0000:00:14.0-usb-0:2:1.0-port0'      # PC by-path name, no baud
        raw = parse(['TNC2EMU', '0', 'serial:' + by_path])
        self.assertEqual((raw['address'], 'ser_format' in raw), (by_path, False))
        raw = parse(['TNC2EMU', '0', 'serial:' + by_path + ':9600:8n2'])
        self.assertEqual((raw['address'], raw['ser_format']), (by_path + ':9600', '8N2'))
        for conn in ('serial:/dev/ttyUSB1:7E2', 'serial:/dev/ttyUSB1:rtscts', 'serial:rtscts',
                     'serial:/dev/ttyUSB1:9600:9X3', 'serial:/dev/ttyUSB1:9600:8N3', 'serial:COM3:9600:9X3'):
            with self.subTest(conn=conn):
                with self.assertRaises(cp.PortSpecError):
                    parse(['TNC2EMU', '0', conn])
        self.assertNotIn('ser_rtscts', parse(['TNC2EMU', '0', 'tcp:10095']))

    def test_refused(self):
        for parts in (['TNC2EMU'], ['TNC2EMU', '0'], ['TNC2EMU', 'x', 'tcp:10095'], ['TNC2EMU', '0', 'udp:1'],
                      ['TNC2EMU', '0', '/dev/ttyUSB1'], ['TNC2EMU', '0', 'tcp:1', 'n', 'c', 'extra']):
            with self.subTest(parts=parts):
                with self.assertRaises(cp.PortSpecError):
                    cp.parse_tnc2emu(parts)


class FakeCfg:
    def __init__(self, ports=None, converse=None):
        self.ports = ports or {}
        self.converse = converse or {}

    def get_port_CFGs(self):
        return dict(self.ports)

    def get_converse_cfg(self):
        return dict(self.converse)

    def get_web_cfg(self):
        return {'sys': {'port': 10082}}

    def get_CFG_aprs_srv(self):
        return {'port': 14580}


class TestListeners(unittest.TestCase):
    def test_clash_with_every_listener(self):
        cfg = FakeCfg(ports={
            1: {'parm_PortTyp': 'TELNET', 'parm_PortParm': ('127.0.0.1', 10093)},
            2: {'parm_PortTyp': 'TNC2-EMU', 'parm_PortParm': ('', 0),
                'parm_tnc2emu': {'transport': 'tcp', 'tcp_port': 10094}},
            3: {'parm_PortTyp': 'TNC-EMU-TCP-SRV', 'parm_PortParm': ('127.0.0.1', 10095)},
            4: {'parm_PortTyp': 'TNC2-EMU', 'parm_PortParm': ('', 0), 'parm_tnc2emu': {'transport': 'pty'}}},
            converse={'tcp_listen': True, 'tcp_listen_port': 10096})
        for port, what in ((10093, 'Telnet'), (10094, 'TNC2 emulator'), (10095, 'KISS TCP server'),
                           (10096, 'converse'), (10082, 'System-Web'), (14580, 'APRS')):
            with self.subTest(port=port):
                self.assertIn(what, cp.tcp_listener_clash(cfg, port))
        self.assertEqual(cp.tcp_listener_clash(cfg, 10097), '')
        cfg.converse['tcp_listen'] = False                         # converse server off: no clash
        self.assertEqual(cp.tcp_listener_clash(cfg, 10096), '')

    def test_port_notes(self):
        self.assertEqual(cp.tcp_port_notes('127.0.0.1', 10093, probe=lambda h, p: False), [])
        self.assertIn('in use on this computer', cp.tcp_port_notes('127.0.0.1', 10093, probe=lambda h, p: True)[0])
        with mock.patch('os.geteuid', return_value=1000, create=True), mock.patch('os.name', 'posix'):
            self.assertIn('below 1024', cp.tcp_port_notes('127.0.0.1', 23, probe=lambda h, p: True)[0])
        with mock.patch('os.geteuid', return_value=0, create=True), mock.patch('os.name', 'posix'):
            self.assertEqual(cp.tcp_port_notes('127.0.0.1', 23, probe=lambda h, p: False), [])

    def test_real_probe(self):
        import socket
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        sock.listen(1)
        self.addCleanup(sock.close)
        self.assertTrue(cp._tcp_in_use('127.0.0.1', sock.getsockname()[1]))
        self.assertFalse(cp._tcp_in_use('192.0.2.1', 10093))      # not an address of this computer: no answer


class FakeSetup:
    """ stands in for ax25.ax25_ports.tnc_emu.setup """
    def __init__(self, errors=(), notes=(), save_errors=()):
        self.calls = []
        self.errors, self.notes, self.save_errors = list(errors), list(notes), list(save_errors)

    def add_tnc2emu_port(self, store, dry_run=False, **kw):
        from ax25.ax25_ports.tnc_emu.setup import SetupResult
        self.calls.append((dry_run, kw))
        res = SetupResult()
        res.stations = ['MD2ABC']
        res.cfg = {'parm_PortName': 'Emu', 'parm_tnc2emu': {'transport': 'tcp', 'tcp_port': 10095, 'radio_port': 0,
                                                            'mycalls': ['MD2ABC']}}
        res.notes = list(self.notes)
        res.errors = list(self.errors if dry_run else self.save_errors)
        if not dry_run and not res.errors:
            res.port_id = 1
        return res

    @staticmethod
    def error_texts(items, lang=1):
        return [f'{field}: {key}' for field, key, _args in items]


class Store(FakeCfg):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.saved = 0

    def get_stat_CFG_keys(self):
        return ['MD1ABC']

    def get_guiCFG_language(self):
        return 1

    def save_PORT_CFG_to_file(self):
        self.saved += 1

    def flush_saves(self, timeout):
        return True


class TestAddWithFakeCore(unittest.TestCase):
    def setUp(self):
        watch = mock.Mock()
        watch.return_value.not_written.return_value = []
        self.audit = []

        def spy(*a, **kw):
            self.audit.append((a, kw))
            return True
        for p in (mock.patch.object(cp, 'FileWatch', watch), mock.patch.object(cp, 'check_writable', return_value=''),
                  mock.patch.object(cp, 'tcp_port_notes', return_value=[]),
                  mock.patch.object(cp, '_audit_fnc', return_value=spy)):
            p.start()
            self.addCleanup(p.stop)
        self.out = []

    def add(self, store, setup, spec='TNC2EMU,0,tcp:10095,Emu,MD2ABC'):
        return cp.add_tnc2emu(store, spec, out=self.out.append, setup=setup)

    def test_plan_then_store(self):
        setup, store = FakeSetup(notes=[('tcp_port', 't2e_note_tcp_port', (10095,))]), Store()
        self.assertEqual(self.add(store, setup), 0, self.out)
        self.assertEqual([dry for dry, _kw in setup.calls], [True, False])
        self.assertEqual(setup.calls[1][1], dict(radio_port=0, transport='tcp', address='10095', name='Emu',
                                                 calls=['MD2ABC']))
        self.assertEqual(store.saved, 1)
        self.assertIn("Port 1 added: TNC2 emulator 'Emu', tcp 127.0.0.1:10095, radio port 0", self.out[0])
        self.assertIn('  station MD2ABC (CLI TNC) created', self.out)
        self.assertIn('note: tcp_port: t2e_note_tcp_port', self.out)
        self.assertEqual(self.audit, [(('port', 'port_add'), dict(call='MD2ABC', by='console', port=1, typ='TNC2-EMU',
                                                                  transport='tcp', tcp_port=10095, radio=0))])

    def test_core_errors_store_nothing(self):
        setup, store = FakeSetup(errors=[('radio_port', 't2e_err_radio', ())]), Store()
        self.assertEqual(self.add(store, setup), 2)
        self.assertEqual(([dry for dry, _kw in setup.calls], store.saved, self.audit), ([True], 0, []))
        self.assertEqual(self.out, ['Port not added: radio_port: t2e_err_radio'])

    def test_clash_with_other_listener(self):
        setup, store = FakeSetup(), Store(converse={'tcp_listen': True, 'tcp_listen_port': 10095})
        self.assertEqual(self.add(store, setup), 2)
        self.assertIn('converse TCP server', self.out[0])
        self.assertEqual(store.saved, 0)

    def test_bad_spec(self):
        self.assertEqual(self.add(Store(), FakeSetup(), 'TNC2EMU,0'), 2)

    def test_add_port_dispatches(self):
        with mock.patch.object(cp, 'add_tnc2emu', return_value=0) as fnc:
            self.assertEqual(cp.add_port(Store(), 'tnc2-emu,0,10095', out=self.out.append), 0)
        fnc.assert_called_once()


SHOW = BLOCKER + r'''
import json
from cfg.popt_config import POPT_CFG
ports = {str(k): [v.get('parm_PortTyp'), v.get('parm_StationCalls'), v.get('parm_tnc2emu')]
         for k, v in POPT_CFG.get_port_CFGs().items()}
stations = {c: s.get('stat_parm_cli') for c, s in POPT_CFG.get_stat_CFGs().items()}
print('STATE', json.dumps([ports, stations]))
'''


class TestEndToEnd(unittest.TestCase):
    """ PoPT.py with DEV-TNC's real core """
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        res = _run(MAIN, self.dir, ['--setup', '--call', 'MD1NOD', '--cli', 'NODE', '--name', 'Test', '--locator',
                                    'JO40AA', '--qth', 'Testort', '--lang', 'de', '--add-port',
                                    'KISSTCP,127.0.0.1,10093,Funk'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def state(self):
        res = _run(SHOW, self.dir)
        return json.loads([ln for ln in res.stdout.splitlines() if ln.startswith('STATE ')][0][6:])

    def test_tcp_on_radio_port(self):
        res = _run(MAIN, self.dir, ['--add-port', 'TNC2EMU,0,tcp:10095,Emu,MD2ABC'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn('station MD2ABC (CLI TNC) created', res.stdout)
        ports, stations = self.state()
        typ, _calls, emu = ports['1']
        self.assertEqual((typ, emu['transport'], emu['tcp_port'], emu['tcp_bind'], emu['radio_port'], emu['mycalls']),
                         ('TNC2-EMU', 'tcp', 10095, '127.0.0.1', 0, ['MD2ABC']))
        self.assertIn('MD2ABC', ports['0'][1])                    # the client call answers on the radio port
        self.assertEqual(stations['MD2ABC'], 'TNC')
        res = _run(MAIN, self.dir, ['--add-port', 'TNC2EMU,0,tcp:10095,Emu2,MD2ABD'])     # same TCP port again
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        res = _run(MAIN, self.dir, ['--add-port', 'TNC2EMU,0,tcp:10096,Emu3,MD1NOD'])     # a NODE station's call
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertEqual(len(self.state()[0]), 2)

    def test_intern_pair(self):
        res = _run(MAIN, self.dir, ['--add-port', 'TNC2EMU,intern,10095'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        ports, stations = self.state()
        self.assertEqual(sorted(v[0] for v in ports.values()), ['INTERN', 'INTERN', 'KISSTCP', 'TNC2-EMU'])
        self.assertEqual(stations.get('TNC2'), 'TNC')

    def test_serial_format_reaches_the_port(self):
        res = _run(MAIN, self.dir, ['--add-port', 'TNC2EMU,0,serial:/dev/ttyUSB7:19200:7E2:rtscts,Emu,MD2ABC'])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn('serial /dev/ttyUSB7 19200 7E2 RTS/CTS', res.stdout)
        emu = self.state()[0]['1'][2]
        self.assertEqual((emu['ser_dev'], emu['ser_baud'], emu['ser_format'], emu['ser_rtscts']),
                         ('/dev/ttyUSB7', 19200, '7E2', True))
        res = _run(MAIN, self.dir, ['--add-port', 'TNC2EMU,0,serial:/dev/ttyUSB8:9600:9X3,Emu2,MD2ABD'])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertEqual(len(self.state()[0]), 2)

    def test_no_radio_port(self):
        res = _run(MAIN, self.dir, ['--add-port', 'TNC2EMU,7,tcp:10095'])
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self.assertEqual(len(self.state()[0]), 1)


if __name__ == '__main__':
    unittest.main()
