import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
CLI DXMODE (PRIO 53 X-G1) on the real core/dx_mode.DxMode and PIPE (PRIO 60 D2) on PipeManager.status() rows;
sketch DEV-Core/berichte/SKIZZE_R42_DXMODUS_PIPE.md. Both sysop only.
"""
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from cli_fake import make_cli, resolve
from cli.cli_commands import cli_cmd_dxmode as D
from core import dx_mode as dxm
from core.dx_mode import DxMode

RADIO = {'parm_PortTyp': 'KISSSER', 'parm_StationCalls': ['MD1ABC']}
AXIP = {'parm_PortTyp': 'AXIP', 'parm_StationCalls': ['MD1ABC']}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='clidx_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.t = [1000000.0]
        cfg = dict(dxm.DX_DEFAULTS, bbs_fwd_off=False, ft_pause=False, text_variant='', ports=[])
        ports = {1: RADIO, 2: RADIO, 3: AXIP}
        core = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={}), get_MH=SimpleNamespace(),
                               get_bbs=lambda: None)
        self.dx = DxMode(core, clock=lambda: self.t[0], cfg_get=lambda: cfg, port_cfg_get=ports.get,
                         data_dir=self.tmp)
        p = mock.patch.object(DxMode, '_notify', staticmethod(lambda text: None))
        p.start()
        self.addCleanup(p.stop)
        self.rows = []

    def cli(self, sysop=True):
        c, _ = make_cli('NODE', sysop=sysop, call='MD2SYS')
        mod = c._dxpipe_cmds
        mod._popt_handler = SimpleNamespace(get_dx_mode=lambda: self.dx,
                                            pipe_manager=SimpleNamespace(status=lambda: self.rows))
        return c

    def run_cmd(self, c, fnc, args=''):
        c.set_parameter([a.encode() for a in args.split()])
        return getattr(c._dxpipe_cmds, fnc)()


class TestDxMode(Base):
    def test_resolver(self):
        c, _ = make_cli('NODE', sysop=True)
        self.assertEqual(resolve(c, 'DXM'), 'DXMODE')
        self.assertEqual(resolve(c, 'DX'), 'DXLIST')
        self.assertEqual(resolve(c, 'PIP'), 'PIPE')
        self.assertEqual(resolve(c, 'PI'), 'PING')

    def test_status_off(self):
        self.assertIn('DX mode: off.', self.run_cmd(self.cli(), 'cmd_dxmode'))

    def test_on_status_off(self):
        c = self.cli()
        out = self.run_cmd(c, 'cmd_dxmode', 'ON 1 2 30M')
        self.assertIn('DX mode: on, port(s) 1, 2.', out)
        self.assertIn('by cli:MD2SYS', out)
        self.assertIn('30 min left', out)
        self.assertEqual(sorted(self.dx.active_ports()), [1, 2])
        self.assertIn('DX mode: on', self.run_cmd(c, 'cmd_dxmode', 'STATUS'))
        self.assertIn('DX mode switched off.', self.run_cmd(c, 'cmd_dxmode', 'OFF'))
        self.assertEqual(self.dx.active_ports(), frozenset())
        self.assertIn('DX mode: off.', self.run_cmd(c, 'cmd_dxmode', 'OFF'))

    def test_no_radio_port(self):
        self.assertIn('no radio port', self.run_cmd(self.cli(), 'cmd_dxmode', 'ON 3'))
        self.assertEqual(self.dx.active_ports(), frozenset())

    def test_bad_arguments(self):
        c = self.cli()
        for args in ('ON 1 4M', 'ON 1 481M', 'ON X', 'ON 1 30M 40M', 'FOO', 'OFF 1', 'ON ²'):
            self.assertIn('n = 5 to 480 minutes', self.run_cmd(c, 'cmd_dxmode', args), args)
        self.assertEqual(self.dx.active_ports(), frozenset())

    def test_dx_args(self):
        self.assertEqual(D.dx_args([]), (None, None))
        self.assertEqual(D.dx_args(['2', '90m']), ([2], 90))
        self.assertIsNone(D.dx_args(['123']))

    def test_sys_only(self):
        c = self.cli(sysop=False)
        self.assertEqual(self.run_cmd(c, 'cmd_dxmode', 'ON 1'), c._unknown_cmd_text())
        self.assertEqual(self.run_cmd(c, 'cmd_pipe'), c._unknown_cmd_text())
        self.assertEqual(self.dx.active_ports(), frozenset())
        from cli.cli_const import CLI_SYSOP_ONLY_CMDS
        self.assertEqual((CLI_SYSOP_ONLY_CMDS['DXMODE'], CLI_SYSOP_ONLY_CMDS['PIPE']), ('', ''))

    def test_no_dx_mode(self):
        c = self.cli()
        c._dxpipe_cmds._popt_handler = SimpleNamespace(get_dx_mode=lambda: None)
        self.assertIn('not available', self.run_cmd(c, 'cmd_dxmode'))


class TestPipe(Base):
    def test_empty(self):
        self.assertIn('No pipes set up.', self.run_cmd(self.cli(), 'cmd_pipe'))

    def test_rows(self):
        self.rows = [dict(key='1-MD1ABC', port=1, kind='ui', backend='tcp-server', state='up', rx_bytes=2048,
                          tx_bytes=10, dest='MD2XYZ', target='port 10093', last_error=''),
                     dict(key='2-MD1ABC', port=2, kind='conn', backend='file', state='error', rx_bytes=0,
                          tx_bytes=0, dest='', target='tx.txt / rx.txt', last_error='OSError\r\x07\x7f' + 'x' * 200)]
        out = self.run_cmd(self.cli(), 'cmd_pipe')
        self.assertIn('1-MD1ABC', out)
        self.assertIn('tcp-server', out)
        self.assertIn('2K', out)
        self.assertIn('Target: port 10093', out)
        self.assertIn('Error: OSError', out)
        self.assertNotIn('\x07', out)
        self.assertNotIn('\x7f', out)
        self.assertTrue(all(len(line) <= 79 for line in out.split('\r')))

    def test_error_without_paths(self):
        """ SECURITY>CLI-19 NIT 6: a device path in the error only as its base name """
        self.rows = [dict(key='1-MD1ABC', port=1, kind='ui', backend='serial', state='error', rx_bytes=0, tx_bytes=0,
                          dest='', target='ttyUSB0',
                          last_error="SerialException(2, 'could not open port /dev/serial/by-id/usb-X-if00: x')")]
        out = self.run_cmd(self.cli(), 'cmd_pipe')
        self.assertIn('usb-X-if00', out)
        self.assertNotIn('/dev/', out)
        self.assertNotIn('by-id', out)
        self.assertEqual(D._no_paths('C:\\ports\\com3 busy'), 'com3 busy')
        self.assertEqual(D._no_paths('OSError(13)'), 'OSError(13)')

    def test_status_broken(self):
        c = self.cli()

        def broken():
            raise RuntimeError('x')
        c._dxpipe_cmds._popt_handler = SimpleNamespace(pipe_manager=SimpleNamespace(status=broken))
        self.assertIn('can not be read', self.run_cmd(c, 'cmd_pipe'))


class TestTexts(unittest.TestCase):
    def test_every_language(self):
        from cfg.string_tab_stationtext import STR_TABLE_STATIONTEXT as S
        keys = [k for k in S if k.startswith(('cli_dx_', 'cli_pipe_'))]
        self.assertEqual(len(keys), 16)
        for k in keys:
            self.assertEqual(len(S[k]), 11, k)
            for i, text in enumerate(S[k]):
                self.assertEqual(text.count('{'), S[k][1].count('{'), (k, i))
                self.assertLessEqual(len(text), 76, (k, i))



class FakeAutoDx:
    """ the B8 surface of core/dx_mode.DxMode (5acf2401): set_cfg + status()['auto'/'auto_reasons'] """
    def __init__(self):
        self.cfg = {'auto_on_dx_alarm': False, 'auto_reasons': ['dx']}
        self.calls = []

    def status(self):
        return {'ports': [], 'auto': self.cfg['auto_on_dx_alarm'], 'auto_reasons': sorted(self.cfg['auto_reasons'])}

    def set_cfg(self, changes, by='hand', save=True):
        self.calls.append((dict(changes), by))
        self.cfg.update(changes)
        return dict(self.cfg)


class TestDxAuto(Base):
    """ B8 (CORE>CLI-8): DXMODE AUTO ON|OFF|reasons through DxMode.set_cfg, shown with DXMODE """
    def setUp(self):
        super().setUp()
        self.dx = FakeAutoDx()

    def test_on_then_off(self):
        c = self.cli()
        self.assertIn('Auto start on DX alarm: off (dx).', self.run_cmd(c, 'cmd_dxmode'))
        self.assertIn('Auto start on DX alarm: on (dx).', self.run_cmd(c, 'cmd_dxmode', 'AUTO ON'))
        self.assertTrue(self.dx.cfg['auto_on_dx_alarm'])
        self.assertIn('Auto start on DX alarm: off (dx).', self.run_cmd(c, 'cmd_dxmode', 'AUTO OFF'))
        self.assertFalse(self.dx.cfg['auto_on_dx_alarm'])          # counter-check: really off again
        self.assertEqual([by for _ch, by in self.dx.calls], ['cli:MD2SYS', 'cli:MD2SYS'])

    def test_reasons(self):
        c = self.cli()
        out = self.run_cmd(c, 'cmd_dxmode', 'AUTO new,DX rare')
        self.assertIn('(dx, new, rare)', out)
        self.assertEqual(self.dx.calls[-1][0], {'auto_reasons': ['dx', 'new', 'rare']})

    def test_bad_reason_changes_nothing(self):
        c = self.cli()
        for args in ('AUTO more', 'AUTO dx,flood', 'AUTO ON OFF', 'AUTO ,'):
            self.assertIn('DXMODE AUTO [ON | OFF | reasons]', self.run_cmd(c, 'cmd_dxmode', args), args)
        self.assertEqual(self.dx.calls, [])

    def test_sys_only(self):
        c = self.cli(sysop=False)
        out = self.run_cmd(c, 'cmd_dxmode', 'AUTO ON')
        self.assertNotIn('Auto start', out)
        self.assertEqual(self.dx.calls, [])

    def test_remote_lock_refuses_on_off_auto(self):
        """ SECURITY>CLI-23: DXMODE goes through sysop_right - the remote lock refuses it even after SYS """
        c = self.cli()
        with mock.patch('cli.cli_main.cliMain.is_remote_locked', return_value=True), \
                mock.patch('cli.cli_main.cliMain.remote_lock_refused'):
            for args in ('AUTO ON', 'ON 1', 'OFF', ''):
                self.assertNotIn('Auto start', self.run_cmd(c, 'cmd_dxmode', args), args)
            self.assertNotIn('pipe', self.run_cmd(c, 'cmd_pipe').lower())
        self.assertEqual(self.dx.calls, [])
        self.assertIn('Auto start on DX alarm: on', self.run_cmd(c, 'cmd_dxmode', 'AUTO ON'))   # lock off again

    def test_core_without_setter(self):
        """ r42 without 5acf2401: no setter, no 'auto' in status - nothing breaks """
        self.dx = SimpleNamespace(status=lambda: {'ports': []})
        c = self.cli()
        self.assertIn('cannot set the auto start', self.run_cmd(c, 'cmd_dxmode', 'AUTO ON'))
        self.assertIn('cannot set the auto start', self.run_cmd(c, 'cmd_dxmode', 'AUTO'))
        out = self.run_cmd(c, 'cmd_dxmode')
        self.assertIn('DX mode: off.', out)
        self.assertNotIn('Auto', out)

    def test_setter_error_is_caught(self):
        def broken(changes, by='hand', save=True):
            raise OSError('disk')
        self.dx.set_cfg = broken
        self.assertIn('cannot set the auto start', self.run_cmd(self.cli(), 'cmd_dxmode', 'AUTO ON'))


if __name__ == '__main__':
    unittest.main()
